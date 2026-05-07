"""
UC16 — Suggest Tags Service.
Skips if content shorter than suggest_tags_min_chars.
"""
from __future__ import annotations

import json
import uuid
from typing import Optional

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ai_server.models.shared import AIAnalysis, Tag
from ai_server.schemas.suggest_tags import SuggestTagsLLMResponse, SuggestTagsResponse
from ai_server.services.config_service import ConfigService
from ai_server.services.llm_client import LLMClient, GLMLLMClient
from ai_server.services.prompt_loader import load_prompt, render_prompt

logger = structlog.get_logger(__name__)


class SuggestTagsService:
    def __init__(self, db: AsyncSession, llm: LLMClient | GLMLLMClient, config: ConfigService) -> None:
        self._db = db
        self._llm = llm
        self._config = config

    async def suggest(
        self,
        post_id: str,
        content: str,
        title: Optional[str] = None,
    ) -> SuggestTagsResponse:
        # Guard: skip if suggest tags is disabled in config
        enabled = await self._config.get("enable_tag_suggestion", default="true")
        if str(enabled).lower() not in ("true", "1", "yes"):
            logger.info("suggest_tags_skipped_disabled", post_id=post_id)
            return SuggestTagsResponse(
                post_id=post_id, tags=None, skipped=True, reason="feature_disabled",
            )

        min_chars: int = int(await self._config.get("suggest_tags_min_chars", default=100))

        if len(content) < min_chars:
            logger.info("suggest_tags_skipped_too_short", post_id=post_id, length=len(content))
            return SuggestTagsResponse(
                post_id=post_id,
                tags=None,
                skipped=True,
                reason="content_too_short",
            )

        existing_tags = await self._fetch_existing_tags()
        system_prompt = load_prompt("suggest_tags_system.txt")
        user_prompt = render_prompt(
            "suggest_tags_user.txt",
            title=title or "",
            content=content,
            existing_tags=", ".join(existing_tags) if existing_tags else "",
        )

        raw = await self._llm.complete(system_prompt, user_prompt)
        parsed = self._parse_response(raw)
        if parsed is None:
            raise ValueError(f"LLM returned invalid JSON for suggest_tags, post_id={post_id}")

        # Only persist when a real post_id is provided (skip for preview/stateless calls)
        if post_id:
            await self._upsert_analysis(post_id, tags=parsed.tags)
        logger.info("suggest_tags_completed", post_id=post_id, tags=parsed.tags)
        return SuggestTagsResponse(post_id=post_id, tags=parsed.tags)

    def _parse_response(self, raw: str) -> Optional[SuggestTagsLLMResponse]:
        try:
            data = json.loads(raw.strip())
            return SuggestTagsLLMResponse(**data)
        except Exception as exc:
            logger.error("suggest_tags_invalid_json", error=str(exc), raw=raw[:500])
            return None

    async def _fetch_existing_tags(self) -> list[dict]:
        """Return list of {id, name} dicts for all existing tags."""
        result = await self._db.execute(select(Tag.id, Tag.name))
        return [{"id": row[0], "name": row[1]} for row in result.all()]

    async def _upsert_analysis(self, post_id: int, tags: list[str]) -> None:
        """Enrich LLM tag names with DB IDs and store as [{tag_id, tag_name, confidence_score}]."""
        existing = await self._fetch_existing_tags()
        name_to_id = {t["name"].lower(): t["id"] for t in existing}

        enriched: list[dict] = []
        for tag_entry in tags:
            if isinstance(tag_entry, dict):
                tag_name = tag_entry.get("tag_name") or tag_entry.get("name", "")
                confidence = float(tag_entry.get("confidence_score", 1.0))
            else:
                tag_name = str(tag_entry)
                confidence = 1.0
            tag_id = name_to_id.get(tag_name.lower())
            enriched.append({"tag_id": tag_id, "tag_name": tag_name, "confidence_score": confidence})

        result = await self._db.execute(
            select(AIAnalysis).where(AIAnalysis.post_id == post_id)
        )
        row = result.scalar_one_or_none()
        if row is None:
            row = AIAnalysis(
                id=str(uuid.uuid4()),
                post_id=post_id,
                suggested_tags=json.dumps(enriched),
            )
            self._db.add(row)
        else:
            row.suggested_tags = json.dumps(enriched)
        await self._db.flush()
