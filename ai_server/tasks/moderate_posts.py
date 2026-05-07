"""
Celery polling task: poll pending posts for moderation (UC11).
Respects retry logic with exponential backoff.
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta

import structlog
from sqlalchemy import select, update

from ai_server.celery_app import celery_app
from ai_server.database import AsyncSessionLocal
from ai_server.models.shared import Post
from ai_server.models.ai_jobs import AIJob
from ai_server.services.config_service import ConfigService
from ai_server.services.embedding_service import EmbeddingService
from ai_server.services.keyword_filter import KeywordFilterService
from ai_server.services.llm_client import get_llm_client, RateLimitError
from ai_server.services.moderate_post_service import ModeratePostService

logger = structlog.get_logger(__name__)


@celery_app.task(name="ai_server.tasks.moderate_posts.poll_pending_posts")
def poll_pending_posts() -> dict:
    return asyncio.run(_poll_async())


async def _poll_async() -> dict:
    async with AsyncSessionLocal() as db:
        config = ConfigService(db)
        max_retries = int(await config.get("max_retries", default=3))
        retry_window = datetime.utcnow() - timedelta(minutes=5)

        # Select pending or retryable-failed posts
        result = await db.execute(
            select(Post).where(
                Post.status == "pending",
                Post.ai_attempted_at == None,  # noqa: E711
            ).limit(50)
        )
        pending_posts = result.scalars().all()

        # Also fetch failed jobs eligible for retry
        result = await db.execute(
            select(AIJob).where(
                AIJob.status == "failed",
                AIJob.job_type == "post_moderation",
                AIJob.retry_count < max_retries,
                AIJob.scheduled_at < retry_window,
            ).limit(20)
        )
        retry_jobs = result.scalars().all()

        processed = 0
        for post in pending_posts:
            # Mark attempted_at BEFORE dispatch to prevent double-processing
            await db.execute(
                update(Post)
                .where(Post.id == post.id)
                .values(ai_attempted_at=datetime.utcnow())
            )
            await db.flush()

            job = AIJob(
                job_type="post_moderation",
                target_type="post",
                target_id=post.id,
                status="queued",
                scheduled_at=datetime.utcnow(),
            )
            db.add(job)
            await db.flush()

            llm = get_llm_client(db)
            kf = KeywordFilterService(db, config)
            svc = ModeratePostService(db, llm, config, kf)
            try:
                await svc.moderate(post.id, post.content or "", title=post.title)
                job.status = "done"
                job.finished_at = datetime.utcnow()
                processed += 1
            except RateLimitError:
                job.status = "failed"
                logger.warning("rate_limit_poll_post", post_id=post.id)
                break
            except Exception as exc:
                job.status = "failed"
                job.error_message = str(exc)
                job.retry_count = (job.retry_count or 0) + 1
                logger.error("poll_post_error", post_id=post.id, error=str(exc))
            await db.flush()

        for job in retry_jobs:
            result = await db.execute(select(Post).where(Post.id == job.target_id))
            post = result.scalar_one_or_none()
            if post is None:
                continue

            job.status = "running"
            job.retry_count = (job.retry_count or 0) + 1
            retry_delay = timedelta(minutes=5 * (2 ** job.retry_count))
            job.scheduled_at = datetime.utcnow() + retry_delay
            await db.flush()

            llm = get_llm_client(db)
            kf = KeywordFilterService(db, config)
            svc = ModeratePostService(db, llm, config, kf)
            try:
                await svc.moderate(post.id, post.content or "", title=post.title)
                job.status = "done"
                job.finished_at = datetime.utcnow()
                processed += 1
            except Exception as exc:
                job.status = "failed"
                job.error_message = str(exc)
                logger.error("retry_post_error", post_id=post.id, error=str(exc))
            await db.flush()

        await db.commit()
        logger.info("poll_pending_posts_done", processed=processed)
        return {"processed": processed}
