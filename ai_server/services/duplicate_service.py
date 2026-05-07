"""
UC17 — Duplicate Detection Service.
Two-step: embedding cosine similarity → optional LLM confirmation.
"""
from __future__ import annotations

import hashlib
import json
import uuid
from typing import Optional

import structlog
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from ai_server.models.shared import AIAnalysis, ActivityLog, Notification, Post, User
from ai_server.models.ai_embeddings import AIEmbedding
from ai_server.schemas.duplicate import (
    DuplicateCheckResponse,
    DuplicateConfirmLLMResponse,
    DuplicateMatch,
)
from ai_server.services.config_service import ConfigService
from ai_server.services.embedding_service import EmbeddingService
from ai_server.services.llm_client import LLMClient, GLMLLMClient, GLMLLMClient
from ai_server.services.prompt_loader import load_prompt, render_prompt

logger = structlog.get_logger(__name__)


class DuplicateService:
    def __init__(
        self,
        db: AsyncSession,
        llm: LLMClient | GLMLLMClient | GLMLLMClient,
        embedding: EmbeddingService,
        config: ConfigService,
    ) -> None:
        self._db = db
        self._llm = llm
        self._embedding = embedding
        self._config = config

    async def check(self, post_id: str, content: str) -> DuplicateCheckResponse:
        # Guard: skip if duplicate check is disabled in config
        enabled = await self._config.get("enable_duplicate_check", default="true")
        if str(enabled).lower() not in ("true", "1", "yes"):
            logger.info("duplicate_check_skipped_disabled", post_id=post_id)
            return DuplicateCheckResponse(post_id=post_id, is_duplicate=False, matches=[])

        # Ensure this post has an embedding
        await self._ensure_embedding(post_id, content)

        # Fetch all other embeddings (non-deleted posts)
        result = await self._db.execute(
            select(AIEmbedding).join(
                Post, Post.id == AIEmbedding.post_id
            ).where(
                Post.status != "deleted",
                AIEmbedding.post_id != post_id,
            )
        )
        all_embeddings = result.scalars().all()

        target_embedding = await self._get_embedding(post_id)
        if target_embedding is None:
            logger.error("duplicate_missing_embedding", post_id=post_id)
            return DuplicateCheckResponse(post_id=post_id, is_duplicate=False, matches=[])

        target_vec = self._embedding.deserialize(target_embedding.vector)
        matches: list[DuplicateMatch] = []

        for emb in all_embeddings:
            other_vec = self._embedding.deserialize(emb.vector)
            score = self._embedding.cosine_similarity(target_vec, other_vec)

            if score > 0.5:
                # Step 2: LLM confirmation
                other_content = await self._get_post_content(emb.post_id)
                if other_content is None:
                    continue

                llm_result = await self._confirm_with_llm(content, other_content)
                if llm_result is None:
                    continue

                match = DuplicateMatch(
                    post_id=emb.post_id,
                    cosine_score=score,
                    similarity_type=llm_result.similarity_type,
                    llm_confirmed=llm_result.is_duplicate,
                )
                matches.append(match)

                if llm_result.is_duplicate and llm_result.similarity_type in (
                    "identical",
                    "paraphrase",
                ):
                    await self._handle_duplicate(post_id, score, emb.post_id)

        is_duplicate = any(m.llm_confirmed for m in matches)
        await self._store_matches(post_id, matches)
        await self._write_activity(post_id)
        return DuplicateCheckResponse(post_id=post_id, is_duplicate=is_duplicate, matches=matches)

    async def _ensure_embedding(self, post_id: int, content: str) -> None:
        existing = await self._get_embedding(post_id)
        content_hash = hashlib.sha256(content.encode()).hexdigest()
        if existing is not None:
            # Update hash if content changed
            if existing.content_hash != content_hash:
                existing.content_hash = content_hash
                existing.vector = self._embedding.serialize(self._embedding.encode(content))
                await self._db.flush()
            return
        vector = self._embedding.encode(content)
        row = AIEmbedding(
            post_id=post_id,
            model_name=self._embedding.model_name,
            vector=self._embedding.serialize(vector),
            content_hash=content_hash,
        )
        self._db.add(row)
        await self._db.flush()

    async def _get_embedding(self, post_id: int) -> Optional[AIEmbedding]:
        result = await self._db.execute(
            select(AIEmbedding).where(AIEmbedding.post_id == post_id)
        )
        return result.scalar_one_or_none()

    async def _get_post_content(self, post_id: int) -> Optional[str]:
        result = await self._db.execute(
            select(Post.content).where(Post.id == post_id)
        )
        row = result.first()
        return row[0] if row else None

    async def _confirm_with_llm(
        self, content_a: str, content_b: str
    ) -> Optional[DuplicateConfirmLLMResponse]:
        system_prompt = load_prompt("duplicate_confirm_system.txt")
        user_prompt = render_prompt(
            "duplicate_confirm_user.txt",
            content_a=content_a,
            content_b=content_b,
        )
        raw = await self._llm.complete(system_prompt, user_prompt)
        try:
            data = json.loads(raw.strip())
            return DuplicateConfirmLLMResponse(**data)
        except Exception as exc:
            logger.error("duplicate_invalid_json", error=str(exc), raw=raw[:500])
            return None

    async def _handle_duplicate(
        self, post_id: int, cosine_score: float, duplicate_of_id: int
    ) -> None:
        duplicate_score_threshold: float = float(
            await self._config.get("duplicate_score_threshold", default=0.8)
        )
        await self._db.execute(
            update(Post)
            .where(Post.id == post_id)
            .values(duplicate_score=cosine_score)
        )

        if cosine_score > duplicate_score_threshold:
            result = await self._db.execute(
                select(Post).where(Post.id == post_id)
            )
            post = result.scalar_one_or_none()
            if post and post.status == "approved":
                await self._db.execute(
                    update(Post).where(Post.id == post_id).values(status="pending")
                )
            # Notify editors
            await self._notify_editors(post_id, cosine_score, duplicate_of_id)

        await self._db.flush()

    async def _notify_editors(
        self, post_id: int, score: float, duplicate_of_id: int
    ) -> None:
        result = await self._db.execute(
            select(User).where(User.role == "editor")
        )
        editors = result.scalars().all()
        for editor in editors:
            notification = Notification(
                id=str(uuid.uuid4()),
                user_id=editor.id,
                type="duplicate_detected",
                payload=json.dumps({
                    "post_id": str(post_id),
                    "duplicate_of_id": str(duplicate_of_id),
                    "score": round(score, 4),
                }),
            )
            self._db.add(notification)
        await self._db.flush()

    async def _store_matches(self, post_id: str, matches: list[DuplicateMatch]) -> None:
        result = await self._db.execute(
            select(AIAnalysis).where(AIAnalysis.post_id == post_id)
        )
        row = result.scalar_one_or_none()
        matches_json = json.dumps([m.model_dump() for m in matches])
        if row is None:
            row = AIAnalysis(
                id=str(uuid.uuid4()),
                post_id=post_id,
                duplicate_matches=matches_json,
            )
            self._db.add(row)
        else:
            row.duplicate_matches = matches_json
        await self._db.flush()

    async def _write_activity(self, post_id: str) -> None:
        log = ActivityLog(
            id=str(uuid.uuid4()),
            action="ai_duplicate_check",
            target_type="post",
            target_id=post_id,
        )
        self._db.add(log)
        await self._db.flush()
