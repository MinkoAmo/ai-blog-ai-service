"""
LLM client — supports Anthropic Claude and GLM via Z.AI (OpenAI-compatible).

Select provider via AI_PROVIDER env var:
  anthropic  — Anthropic Claude
  glm        — GLM-5.1 via Z.AI (https://api.z.ai/api/paas/v4)
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta
from typing import Any, Union

import anthropic
import structlog
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from ai_server.config import get_settings
from ai_server.models.ai_rate_limits import AIRateLimit

logger = structlog.get_logger(__name__)
settings = get_settings()

PROVIDER_ANTHROPIC = "anthropic"
PROVIDER_GLM = "glm"


class RateLimitError(Exception):
    """Raised when the current request would exceed the rate limit window."""

    def __init__(self, reset_at: datetime) -> None:
        self.reset_at = reset_at
        super().__init__(f"Rate limit exceeded. Resets at {reset_at.isoformat()}")


# ---------------------------------------------------------------------------
# Anthropic client (unchanged behaviour)
# ---------------------------------------------------------------------------

class LLMClient:
    def __init__(self, db: AsyncSession) -> None:
        self._db = db
        self._client = anthropic.AsyncAnthropic(api_key=settings.anthropic_api_key)

    async def complete(
        self,
        system_prompt: str,
        user_prompt: str,
        max_tokens: int = 1024,
    ) -> str:
        """
        Call Anthropic Claude and return the text response.
        Raises RateLimitError if over limit.
        Updates ai_rate_limits after each successful call.
        """
        await self._check_rate_limit()

        try:
            message = await self._client.messages.create(
                model=settings.anthropic_model,
                max_tokens=max_tokens,
                system=system_prompt,
                messages=[{"role": "user", "content": user_prompt}],
            )
        except anthropic.RateLimitError as exc:
            logger.warning("anthropic_rate_limit_hit", error=str(exc))
            raise RateLimitError(reset_at=datetime.utcnow() + timedelta(minutes=1)) from exc
        except anthropic.APIError as exc:
            logger.error("anthropic_api_error", error=str(exc))
            raise

        text = message.content[0].text if message.content else ""
        input_tokens = message.usage.input_tokens if message.usage else 0
        output_tokens = message.usage.output_tokens if message.usage else 0
        total_tokens = input_tokens + output_tokens

        await self._update_rate_limit(tokens_used=total_tokens)
        logger.info(
            "llm_call_completed",
            model=settings.anthropic_model,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
        )
        return text

    async def _ensure_rate_limit_row(self) -> AIRateLimit:
        model = settings.anthropic_model
        result = await self._db.execute(
            select(AIRateLimit).where(
                AIRateLimit.provider == PROVIDER_ANTHROPIC, AIRateLimit.model == model
            )
        )
        row = result.scalar_one_or_none()
        if row is None:
            row = AIRateLimit(
                provider=PROVIDER_ANTHROPIC,
                model=model,
                window_start=datetime.utcnow(),
                current_requests=0,
                current_tokens=0,
            )
            self._db.add(row)
            await self._db.flush()
        return row

    async def _check_rate_limit(self) -> None:
        row = await self._ensure_rate_limit_row()
        now = datetime.utcnow()
        window_end = (row.window_start or now) + timedelta(seconds=60)

        # Reset window if expired
        if now >= window_end:
            await self._db.execute(
                update(AIRateLimit)
                .where(
                    AIRateLimit.provider == PROVIDER_ANTHROPIC,
                    AIRateLimit.model == settings.anthropic_model,
                )
                .values(
                    current_requests=0,
                    current_tokens=0,
                    window_start=now,
                )
            )
            await self._db.flush()
            return

        if row.current_requests >= row.requests_per_minute:
            raise RateLimitError(reset_at=window_end)

    async def _update_rate_limit(self, tokens_used: int) -> None:
        model = settings.anthropic_model
        result = await self._db.execute(
            select(AIRateLimit).where(
                AIRateLimit.provider == PROVIDER_ANTHROPIC, AIRateLimit.model == model
            )
        )
        row = result.scalar_one_or_none()
        if row is None:
            return
        now = datetime.utcnow()
        window_end = (row.window_start or now) + timedelta(seconds=60)
        if now >= window_end:
            await self._db.execute(
                update(AIRateLimit)
                .where(
                    AIRateLimit.provider == PROVIDER_ANTHROPIC,
                    AIRateLimit.model == model,
                )
                .values(
                    current_requests=1,
                    current_tokens=tokens_used,
                    window_start=now,
                )
            )
        else:
            await self._db.execute(
                update(AIRateLimit)
                .where(
                    AIRateLimit.provider == PROVIDER_ANTHROPIC,
                    AIRateLimit.model == model,
                )
                .values(
                    current_requests=AIRateLimit.current_requests + 1,
                    current_tokens=AIRateLimit.current_tokens + tokens_used,
                )
            )
        await self._db.flush()


# ---------------------------------------------------------------------------
# GLM client — Z.AI Anthropic-compatible endpoint
# ---------------------------------------------------------------------------

class GLMLLMClient:
    """
    LLM client for GLM-5.1 via Z.AI Anthropic-compatible API.

    Uses the Anthropic SDK pointed at Z.AI's Anthropic-compatible base URL:
      https://api.z.ai/api/anthropic
    Docs: https://docs.z.ai
    """

    def __init__(self, db: AsyncSession) -> None:
        self._db = db
        self._model = settings.glm_model
        self._client = anthropic.AsyncAnthropic(
            api_key=settings.glm_api_key,
            base_url=settings.glm_base_url,
        )

    async def complete(
        self,
        system_prompt: str,
        user_prompt: str,
        max_tokens: int = 1024,
    ) -> str:
        """Call Z.AI GLM via Anthropic-compatible SDK. Updates rate-limit table."""
        await self._check_rate_limit()

        try:
            message = await self._client.messages.create(
                model=self._model,
                max_tokens=max_tokens,
                system=system_prompt,
                messages=[{"role": "user", "content": user_prompt}],
            )
        except anthropic.RateLimitError as exc:
            logger.warning("glm_rate_limit_hit", error=str(exc))
            raise RateLimitError(reset_at=datetime.utcnow() + timedelta(minutes=1)) from exc
        except anthropic.APIError as exc:
            logger.error("glm_api_error", error=str(exc))
            raise

        text = message.content[0].text if message.content else ""
        input_tokens = message.usage.input_tokens if message.usage else 0
        output_tokens = message.usage.output_tokens if message.usage else 0
        total_tokens = input_tokens + output_tokens

        await self._update_rate_limit(tokens_used=total_tokens)
        logger.info(
            "llm_call_completed",
            provider="glm",
            model=self._model,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
        )
        return text

    async def _ensure_rate_limit_row(self) -> AIRateLimit:
        result = await self._db.execute(
            select(AIRateLimit).where(
                AIRateLimit.provider == PROVIDER_GLM,
                AIRateLimit.model == self._model,
            )
        )
        row = result.scalar_one_or_none()
        if row is None:
            row = AIRateLimit(
                provider=PROVIDER_GLM,
                model=self._model,
                window_start=datetime.utcnow(),
                current_requests=0,
                current_tokens=0,
            )
            self._db.add(row)
            await self._db.flush()
        return row

    async def _check_rate_limit(self) -> None:
        row = await self._ensure_rate_limit_row()
        now = datetime.utcnow()
        window_end = (row.window_start or now) + timedelta(seconds=60)

        if now >= window_end:
            await self._db.execute(
                update(AIRateLimit)
                .where(
                    AIRateLimit.provider == PROVIDER_GLM,
                    AIRateLimit.model == self._model,
                )
                .values(current_requests=0, current_tokens=0, window_start=now)
            )
            await self._db.flush()
            return

        if row.current_requests >= row.requests_per_minute:
            raise RateLimitError(reset_at=window_end)

    async def _update_rate_limit(self, tokens_used: int) -> None:
        result = await self._db.execute(
            select(AIRateLimit).where(
                AIRateLimit.provider == PROVIDER_GLM,
                AIRateLimit.model == self._model,
            )
        )
        row = result.scalar_one_or_none()
        if row is None:
            return
        now = datetime.utcnow()
        window_end = (row.window_start or now) + timedelta(seconds=60)
        if now >= window_end:
            await self._db.execute(
                update(AIRateLimit)
                .where(
                    AIRateLimit.provider == PROVIDER_GLM,
                    AIRateLimit.model == self._model,
                )
                .values(current_requests=1, current_tokens=tokens_used, window_start=now)
            )
        else:
            await self._db.execute(
                update(AIRateLimit)
                .where(
                    AIRateLimit.provider == PROVIDER_GLM,
                    AIRateLimit.model == self._model,
                )
                .values(
                    current_requests=AIRateLimit.current_requests + 1,
                    current_tokens=AIRateLimit.current_tokens + tokens_used,
                )
            )
        await self._db.flush()


# ---------------------------------------------------------------------------
# Factory — pick client based on AI_PROVIDER setting
# ---------------------------------------------------------------------------

def get_llm_client(db: AsyncSession) -> "Union[LLMClient, GLMLLMClient]":
    """Return the appropriate LLM client based on AI_PROVIDER env var."""
    provider = str(settings.ai_provider).lower()
    if provider == PROVIDER_GLM:
        return GLMLLMClient(db)
    return LLMClient(db)


# Convenience type alias
AnyLLMClient = Union[LLMClient, GLMLLMClient]

