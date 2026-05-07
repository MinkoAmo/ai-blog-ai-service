"""
Celery polling task: poll pending comments for moderation (UC20).
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta

import structlog
from sqlalchemy import select, update

from ai_server.celery_app import celery_app
from ai_server.database import AsyncSessionLocal
from ai_server.models.shared import Comment
from ai_server.models.ai_jobs import AIJob
from ai_server.services.config_service import ConfigService
from ai_server.services.keyword_filter import KeywordFilterService
from ai_server.services.llm_client import get_llm_client, RateLimitError
from ai_server.services.moderate_comment_service import ModerateCommentService

logger = structlog.get_logger(__name__)


@celery_app.task(name="ai_server.tasks.moderate_comments.poll_pending_comments")
def poll_pending_comments() -> dict:
    return asyncio.run(_poll_async())


async def _poll_async() -> dict:
    async with AsyncSessionLocal() as db:
        config = ConfigService(db)
        max_retries = int(await config.get("max_retries", default=3))
        retry_window = datetime.utcnow() - timedelta(minutes=5)

        result = await db.execute(
            select(Comment).where(
                Comment.status == "pending",
                Comment.ai_attempted_at == None,  # noqa: E711
            ).limit(50)
        )
        pending_comments = result.scalars().all()

        result = await db.execute(
            select(AIJob).where(
                AIJob.status == "failed",
                AIJob.job_type == "comment_moderation",
                AIJob.retry_count < max_retries,
                AIJob.scheduled_at < retry_window,
            ).limit(20)
        )
        retry_jobs = result.scalars().all()

        processed = 0
        for comment in pending_comments:
            await db.execute(
                update(Comment)
                .where(Comment.id == comment.id)
                .values(ai_attempted_at=datetime.utcnow())
            )
            await db.flush()

            job = AIJob(
                job_type="comment_moderation",
                target_type="comment",
                target_id=comment.id,
                status="queued",
                scheduled_at=datetime.utcnow(),
            )
            db.add(job)
            await db.flush()

            llm = get_llm_client(db)
            kf = KeywordFilterService(db, config)
            svc = ModerateCommentService(db, llm, config, kf)
            try:
                await svc.moderate(comment.id, comment.content or "")
                job.status = "done"
                job.finished_at = datetime.utcnow()
                processed += 1
            except RateLimitError:
                job.status = "failed"
                logger.warning("rate_limit_poll_comment", comment_id=comment.id)
                break
            except Exception as exc:
                job.status = "failed"
                job.error_message = str(exc)
                job.retry_count = (job.retry_count or 0) + 1
                logger.error("poll_comment_error", comment_id=comment.id, error=str(exc))
            await db.flush()

        for job in retry_jobs:
            result = await db.execute(select(Comment).where(Comment.id == job.target_id))
            comment = result.scalar_one_or_none()
            if comment is None:
                continue

            job.status = "running"
            job.retry_count = (job.retry_count or 0) + 1
            retry_delay = timedelta(minutes=5 * (2 ** job.retry_count))
            job.scheduled_at = datetime.utcnow() + retry_delay
            await db.flush()

            llm = get_llm_client(db)
            kf = KeywordFilterService(db, config)
            svc = ModerateCommentService(db, llm, config, kf)
            try:
                await svc.moderate(comment.id, comment.content or "")
                job.status = "done"
                job.finished_at = datetime.utcnow()
                processed += 1
            except Exception as exc:
                job.status = "failed"
                job.error_message = str(exc)
                logger.error("retry_comment_error", comment_id=comment.id, error=str(exc))
            await db.flush()

        await db.commit()
        logger.info("poll_pending_comments_done", processed=processed)
        return {"processed": processed}
