"""
UC15 — Sentiment Analysis Service.
Skips analysis if content is shorter than sentiment_min_chars.
"""
from __future__ import annotations

import json
import uuid
from typing import Optional

import structlog
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from ai_server.models.shared import AIAnalysis, ActivityLog, Post
from ai_server.schemas.sentiment import SentimentLLMResponse, SentimentResponse
from ai_server.services.config_service import ConfigService
from ai_server.services.llm_client import LLMClient, GLMLLMClient, GLMLLMClient
from ai_server.services.prompt_loader import load_prompt, render_prompt

logger = structlog.get_logger(__name__)


class SentimentService:
    def __init__(self, db: AsyncSession, llm: LLMClient | GLMLLMClient | GLMLLMClient, config: ConfigService) -> None:
        self._db = db
        self._llm = llm
        self._config = config

    async def analyze(self, post_id: int, content: str) -> SentimentResponse:
        # Guard: skip if sentiment analysis is disabled in config
        enabled = await self._config.get("enable_sentiment_analysis", default="true")
        if str(enabled).lower() not in ("true", "1", "yes"):
            logger.info("sentiment_skipped_disabled", post_id=post_id)
            return SentimentResponse(
                post_id=post_id, tone=None, score=None, keywords=[],
                skipped=True, reason="feature_disabled",
            )

        min_chars: int = int(await self._config.get("sentiment_min_chars", default=100))

        if len(content) < min_chars:
            logger.info("sentiment_skipped_too_short", post_id=post_id, length=len(content))
            await self._upsert_analysis(post_id, sentiment_result=None)
            return SentimentResponse(
                post_id=post_id,
                tone=None,
                score=None,
                keywords=[],
                skipped=True,
                reason="content_too_short",
            )

        system_prompt = load_prompt("sentiment_system.txt")
        user_prompt = render_prompt("sentiment_user.txt", content=content)

        raw = await self._llm.complete(system_prompt, user_prompt)
        parsed = self._parse_response(raw)
        if parsed is None:
            raise ValueError(f"LLM returned invalid JSON for sentiment, post_id={post_id}")

        sentiment_json = {"tone": parsed.tone, "score": parsed.score, "keywords": parsed.keywords}
        await self._upsert_analysis(post_id, sentiment_result=sentiment_json, tone=parsed.tone, score=parsed.score)
        await self._update_post_score(post_id, parsed.score)
        await self._write_activity(post_id)
        logger.info(
            "sentiment_completed",
            post_id=post_id,
            tone=parsed.tone,
            score=parsed.score,
        )
        return SentimentResponse(
            post_id=post_id,
            tone=parsed.tone,
            score=parsed.score,
            keywords=parsed.keywords,
        )

    def _parse_response(self, raw: str) -> Optional[SentimentLLMResponse]:
        try:
            data = json.loads(raw.strip())
            return SentimentLLMResponse(**data)
        except Exception as exc:
            logger.error("sentiment_invalid_json", error=str(exc), raw=raw[:500])
            return None

    async def _upsert_analysis(
        self,
        post_id: str,
        sentiment_result: Optional[dict],
        tone: Optional[str] = None,
        score: Optional[float] = None,
    ) -> None:
        result = await self._db.execute(
            select(AIAnalysis).where(AIAnalysis.post_id == post_id)
        )
        row = result.scalar_one_or_none()
        if row is None:
            row = AIAnalysis(
                id=str(uuid.uuid4()),
                post_id=post_id,
                sentiment_result=json.dumps(sentiment_result) if sentiment_result else None,
                sentiment=tone,
                sentiment_score=score,
            )
            self._db.add(row)
        else:
            row.sentiment_result = json.dumps(sentiment_result) if sentiment_result else None
            row.sentiment = tone
            row.sentiment_score = score
        await self._db.flush()

    async def _update_post_score(self, post_id: int, score: Optional[float]) -> None:
        if score is None:
            return
        await self._db.execute(
            update(Post).where(Post.id == post_id).values(sentiment_score=score)
        )
        await self._db.flush()

    async def _write_activity(self, post_id: str) -> None:
        log = ActivityLog(
            id=str(uuid.uuid4()),
            action="ai_sentiment",
            target_type="post",
            target_id=post_id,
        )
        self._db.add(log)
        await self._db.flush()
