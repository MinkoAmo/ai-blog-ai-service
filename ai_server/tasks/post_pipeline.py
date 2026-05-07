"""
Post Pipeline Task (UC5/UC6).
Steps:
  1. keyword_filter → stop if match
  2. asyncio.gather(sentiment, summarize, suggest_tags, duplicate)
  3. moderate_post
"""
from __future__ import annotations

import asyncio
from datetime import datetime

import structlog

from ai_server.celery_app import celery_app
from ai_server.database import AsyncSessionLocal
from ai_server.models.shared import ActivityLog, Post
from ai_server.models.ai_jobs import AIJob, AIJobLog
from ai_server.services.config_service import ConfigService
from ai_server.services.embedding_service import EmbeddingService
from ai_server.services.keyword_filter import KeywordFilterService
from ai_server.services.llm_client import get_llm_client, RateLimitError
from ai_server.services.sentiment_service import SentimentService
from ai_server.services.summarize_service import SummarizeService
from ai_server.services.suggest_tags_service import SuggestTagsService
from ai_server.services.duplicate_service import DuplicateService
from ai_server.services.moderate_post_service import ModeratePostService
from sqlalchemy import select, update

logger = structlog.get_logger(__name__)


@celery_app.task(bind=True, name="ai_server.tasks.post_pipeline.run_post_pipeline", max_retries=3)
def run_post_pipeline(self, post_id: int, job_id: int | None = None) -> dict:
    return asyncio.run(
        _run_post_pipeline_async(self, post_id, job_id)
    )


async def _run_post_pipeline_async(task, post_id: int, job_id: int | None) -> dict:
    async with AsyncSessionLocal() as db:
        config = ConfigService(db)
        llm = get_llm_client(db)
        embedding = EmbeddingService()
        keyword_filter = KeywordFilterService(db, config)

        # Track job
        job = await _get_or_create_job(db, job_id, post_id, "post_pipeline")

        # Load post
        result = await db.execute(select(Post).where(Post.id == post_id))
        post = result.scalar_one_or_none()
        if post is None:
            await _log_job(db, job.id, "error", f"Post {post_id} not found")
            return {"status": "failed", "reason": "post_not_found"}

        content = post.content or ""

        try:
            # Step 1: keyword filter
            matched = await keyword_filter.apply_to_post(post)
            if matched:
                await _complete_job(db, job)
                return {"status": "completed", "skipped": True, "reason": "keyword_filter"}

            # Step 2: parallel AI analysis
            sentiment_svc = SentimentService(db, llm, config)
            summarize_svc = SummarizeService(db, llm, config)
            tags_svc = SuggestTagsService(db, llm, config)
            dup_svc = DuplicateService(db, llm, embedding, config)

            await asyncio.gather(
                sentiment_svc.analyze(post_id, content),
                summarize_svc.summarize(post_id, content),
                tags_svc.suggest(post_id, content, title=post.title),
                dup_svc.check(post_id, content),
                return_exceptions=True,
            )

            # Step 3: moderation
            moderate_svc = ModeratePostService(db, llm, config, keyword_filter)
            await moderate_svc.moderate(post_id, content, title=post.title)

            await _complete_job(db, job)
            await db.commit()
            return {"status": "completed", "post_id": post_id}

        except RateLimitError as exc:
            await db.rollback()
            retry_delay = 5 * (2 ** task.request.retries) * 60
            await _log_job_new_session(job_id, "warning", f"Rate limit hit: {exc}. Retrying.")
            raise task.retry(exc=exc, countdown=retry_delay)

        except Exception as exc:
            retry_count = task.request.retries
            max_retries = task.max_retries
            await _log_job_new_session(job_id, "error", str(exc))

            if retry_count >= max_retries:
                await _fail_pipeline(post_id, job_id)
                return {"status": "failed", "reason": str(exc)}

            await db.rollback()
            retry_delay = 5 * (2 ** retry_count) * 60
            raise task.retry(exc=exc, countdown=retry_delay)


async def _get_or_create_job(db, job_id, post_id, job_type) -> AIJob:
    if job_id:
        result = await db.execute(select(AIJob).where(AIJob.id == job_id))
        job = result.scalar_one_or_none()
        if job:
            job.status = "running"
            job.started_at = datetime.utcnow()
            await db.flush()
            return job
    job = AIJob(
        job_type=job_type,
        target_type="post",
        target_id=post_id,
        status="running",
        started_at=datetime.utcnow(),
    )
    db.add(job)
    await db.flush()
    return job


async def _log_job(db, job_id, level, message) -> None:
    db.add(AIJobLog(job_id=job_id, level=level, message=message))
    await db.flush()


async def _complete_job(db, job: AIJob) -> None:
    job.status = "done"
    job.finished_at = datetime.utcnow()
    await db.flush()


async def _log_job_new_session(job_id, level, message) -> None:
    if not job_id:
        return
    async with AsyncSessionLocal() as db:
        db.add(AIJobLog(job_id=job_id, level=level, message=message))
        await db.commit()


async def _fail_pipeline(post_id: int, job_id: int | None) -> None:
    async with AsyncSessionLocal() as db:
        if job_id:
            result = await db.execute(select(AIJob).where(AIJob.id == job_id))
            job = result.scalar_one_or_none()
            if job:
                job.status = "failed"
                job.finished_at = datetime.utcnow()
                job.error_message = "pipeline_failed"
        db.add(
            ActivityLog(
                action="ai_pipeline_failed",
                target_id=post_id,
            )
        )
        await db.commit()
