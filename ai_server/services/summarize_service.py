"""
UC18 — Summarization Service.
Skips if content is shorter than summary_min_chars.
"""
from __future__ import annotations

import json
import uuid
from typing import Optional

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ai_server.models.shared import AIAnalysis, ActivityLog, Post
from ai_server.schemas.summarize import SummarizeLLMResponse, SummarizeResponse
from ai_server.services.config_service import ConfigService
from ai_server.services.llm_client import LLMClient, GLMLLMClient, GLMLLMClient
from ai_server.services.prompt_loader import load_prompt, render_prompt

logger = structlog.get_logger(__name__)


class SummarizeService:
    def __init__(self, db: AsyncSession, llm: LLMClient | GLMLLMClient | GLMLLMClient, config: ConfigService) -> None:
        self._db = db
        self._llm = llm
        self._config = config

    async def summarize(self, post_id: int, content: str) -> SummarizeResponse:
        # Guard: skip if summarization is disabled in config
        enabled = await self._config.get("enable_summary_generation", default="true")
        if str(enabled).lower() not in ("true", "1", "yes"):
            logger.info("summarize_skipped_disabled", post_id=post_id)
            return SummarizeResponse(
                post_id=post_id, summary=None, skipped=True, reason="feature_disabled",
            )

        min_chars: int = int(await self._config.get("summary_min_chars", default=300))

        if len(content) < min_chars:
            logger.info("summarize_skipped_too_short", post_id=post_id, length=len(content))
            await self._upsert_analysis(post_id, auto_summary=None)
            return SummarizeResponse(
                post_id=post_id,
                summary=None,
                skipped=True,
                reason="content_too_short",
            )

        system_prompt = load_prompt("summarize_system.txt")
        user_prompt = render_prompt("summarize_user.txt", content=content)

        raw = await self._llm.complete(system_prompt, user_prompt, max_tokens=512)
        parsed = self._parse_response(raw)
        if parsed is None:
            raise ValueError(f"LLM returned invalid JSON for summarize, post_id={post_id}")

        await self._upsert_analysis(post_id, auto_summary=parsed.summary)
        await self._update_post_summary(post_id, parsed.summary)
        await self._write_activity(post_id)
        logger.info("summarize_completed", post_id=post_id)
        return SummarizeResponse(post_id=post_id, summary=parsed.summary)

    def _parse_response(self, raw: str) -> Optional[SummarizeLLMResponse]:
        try:
            data = json.loads(raw.strip())
            return SummarizeLLMResponse(**data)
        except Exception as exc:
            logger.error("summarize_invalid_json", error=str(exc), raw=raw[:500])
            return None

    async def _upsert_analysis(self, post_id: str, auto_summary: Optional[str]) -> None:
        result = await self._db.execute(
            select(AIAnalysis).where(AIAnalysis.post_id == post_id)
        )
        row = result.scalar_one_or_none()
        if row is None:
            row = AIAnalysis(
                id=str(uuid.uuid4()),
                post_id=post_id,
                auto_summary=auto_summary,
            )
            self._db.add(row)
        else:
            row.auto_summary = auto_summary
        await self._db.flush()

    async def _update_post_summary(self, post_id: int, summary: str) -> None:
        from sqlalchemy import update
        await self._db.execute(
            update(Post).where(Post.id == post_id).values(summary=summary)
        )
        await self._db.flush()

    async def _write_activity(self, post_id: str) -> None:
        log = ActivityLog(
            id=str(uuid.uuid4()),
            action="ai_summarize",
            target_type="post",
            target_id=post_id,
        )
        self._db.add(log)
        await self._db.flush()
