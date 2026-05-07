"""
Periodic cleanup tasks:
- expire_old_jobs: delete completed/failed ai_jobs older than 30 days
- refresh_stale_embeddings: recompute embeddings for posts that changed recently
"""
from __future__ import annotations

import asyncio
import hashlib
from datetime import datetime, timedelta

import structlog
from sqlalchemy import delete, select

from ai_server.celery_app import celery_app
from ai_server.database import AsyncSessionLocal
from ai_server.models.ai_jobs import AIJob
from ai_server.models.ai_embeddings import AIEmbedding
from ai_server.models.shared import Post
from ai_server.services.embedding_service import EmbeddingService

logger = structlog.get_logger(__name__)


@celery_app.task(name="ai_server.tasks.cleanup.expire_old_jobs")
def expire_old_jobs() -> dict:
    return asyncio.run(_expire_jobs_async())


async def _expire_jobs_async() -> dict:
    cutoff = datetime.utcnow() - timedelta(days=30)
    async with AsyncSessionLocal() as db:
        result = await db.execute(
            delete(AIJob).where(
                AIJob.status.in_(["done", "failed"]),
                AIJob.created_at < cutoff,
            )
        )
        await db.commit()
        deleted = result.rowcount
        logger.info("expired_old_jobs", deleted=deleted)
        return {"deleted": deleted}


@celery_app.task(name="ai_server.tasks.cleanup.refresh_stale_embeddings")
def refresh_stale_embeddings() -> dict:
    return asyncio.run(_refresh_embeddings_async())


async def _refresh_embeddings_async() -> dict:
    embedding_svc = EmbeddingService()
    stale_since = datetime.utcnow() - timedelta(days=7)
    refreshed = 0

    async with AsyncSessionLocal() as db:
        result = await db.execute(
            select(Post).where(
                Post.status != "deleted",
                Post.updated_at > stale_since,
            ).limit(200)
        )
        posts = result.scalars().all()

        for post in posts:
            if not post.content:
                continue
            vector = embedding_svc.encode(post.content)
            content_hash = hashlib.sha256(post.content.encode()).hexdigest()
            emb_result = await db.execute(
                select(AIEmbedding).where(AIEmbedding.post_id == post.id)
            )
            emb = emb_result.scalar_one_or_none()
            if emb is None:
                db.add(
                    AIEmbedding(
                        post_id=post.id,
                        model_name=embedding_svc.model_name,
                        vector=embedding_svc.serialize(vector),
                        content_hash=content_hash,
                    )
                )
            else:
                emb.vector = embedding_svc.serialize(vector)
                emb.model_name = embedding_svc.model_name
                emb.content_hash = content_hash
            refreshed += 1

        await db.commit()
        logger.info("refreshed_embeddings", refreshed=refreshed)
        return {"refreshed": refreshed}
