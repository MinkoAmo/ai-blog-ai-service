"""
UC11 — Post Moderation Service.
Keyword filter runs first; LLM moderation follows.
"""
from __future__ import annotations

import json
import uuid
from typing import Optional

import structlog
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from ai_server.config import get_settings
from ai_server.models.shared import ActivityLog, ModerationLog, Notification, Post, User
from ai_server.schemas.moderation import ModerationLLMResponse, ModeratePostResponse
from ai_server.services.config_service import ConfigService
from ai_server.services.keyword_filter import KeywordFilterService
from ai_server.services.llm_client import LLMClient, GLMLLMClient, GLMLLMClient
from ai_server.services.local_moderation import get_local_moderation_engine
from ai_server.services.prompt_loader import load_prompt, render_prompt

logger = structlog.get_logger(__name__)
settings = get_settings()


class ModeratePostService:
    def __init__(
        self,
        db: AsyncSession,
        llm: LLMClient | GLMLLMClient | GLMLLMClient,
        config: ConfigService,
        keyword_filter: KeywordFilterService,
    ) -> None:
        self._db = db
        self._llm = llm
        self._config = config
        self._keyword_filter = keyword_filter

    async def moderate(self, post_id: int, content: str, title: Optional[str] = None) -> ModeratePostResponse:
        result = await self._db.execute(select(Post).where(Post.id == post_id))
        post = result.scalar_one_or_none()

        if post is None:
            raise ValueError(f"Post {post_id} not found")

        # Keyword filter first
        matched_keyword = await self._keyword_filter.apply_to_post(post)
        if matched_keyword:
            await self._write_activity(post_id, success=True)
            return ModeratePostResponse(
                post_id=post_id,
                result="rejected",
                confidence=1.0,
                reason=f"banned_keyword: {matched_keyword}",
                auto_applied=True,
            )

        if str(settings.ai_provider).lower() == "local":
            reject_threshold = float(await self._config.get("local_reject_threshold", default=0.78))
            approve_threshold = float(await self._config.get("local_approve_threshold", default=0.35))
            local_result = get_local_moderation_engine().moderate(
                title=title or "",
                content=content,
                reject_threshold=reject_threshold,
                approve_threshold=approve_threshold,
            )
            parsed = ModerationLLMResponse(**local_result)
        else:
            system_prompt = load_prompt("moderate_post_system.txt")
            user_prompt = render_prompt(
                "moderate_post_user.txt",
                title=title or "",
                content=content,
            )

            raw = await self._llm.complete(system_prompt, user_prompt)
            parsed = self._parse_response(raw)
            if parsed is None:
                raise ValueError(f"LLM returned invalid JSON for moderate_post, post_id={post_id}")

        confidence_threshold: float = float(
            await self._config.get("confidence_threshold_auto", default=0.9)
        )
        auto_apply_enabled = str(
            await self._config.get("enable_auto_moderation", default="true")
        ).lower() in ("true", "1", "yes")
        auto_applied = auto_apply_enabled and (
            parsed.result == "approved" or parsed.confidence >= confidence_threshold
        )

        mod_log = ModerationLog(
            id=str(uuid.uuid4()),
            post_id=str(post_id),
            decision=parsed.result,
            method="ai",
            ai_confidence=parsed.confidence,
            reason=parsed.reason,
        )
        self._db.add(mod_log)

        if auto_applied:
            await self._db.execute(
                update(Post).where(Post.id == post_id).values(status=parsed.result)
            )
        else:
            # Keep status='under_review', notify editors
            await self._notify_editors(post_id, parsed.confidence, parsed.reason)

        await self._db.flush()
        await self._write_activity(post_id, success=True)
        logger.info(
            "post_moderation_completed",
            post_id=post_id,
            result=parsed.result,
            confidence=parsed.confidence,
            auto_applied=auto_applied,
        )
        return ModeratePostResponse(
            post_id=post_id,
            result=parsed.result,
            confidence=parsed.confidence,
            reason=parsed.reason,
            auto_applied=auto_applied,
        )

    def _parse_response(self, raw: str) -> Optional[ModerationLLMResponse]:
        try:
            data = json.loads(raw.strip())
            return ModerationLLMResponse(**data)
        except Exception as exc:
            logger.error("moderate_post_invalid_json", error=str(exc), raw=raw[:500])
            return None

    async def _notify_editors(
        self, post_id: int, confidence: float, reason: str
    ) -> None:
        result = await self._db.execute(
            select(User).where(User.role == "editor")
        )
        editors = result.scalars().all()
        for editor in editors:
            self._db.add(
                Notification(
                    id=str(uuid.uuid4()),
                    user_id=editor.id,
                    type="moderation_review_needed",
                    payload=json.dumps({
                        "post_id": str(post_id),
                        "confidence": confidence,
                        "reason": reason,
                    }),
                )
            )
        await self._db.flush()

    async def _write_activity(self, post_id: int, success: bool) -> None:
        action = "ai_moderation" if success else "ai_moderation_failed"
        self._db.add(
            ActivityLog(
                id=str(uuid.uuid4()),
                action=action,
                target_type="post",
                target_id=str(post_id),
            )
        )
        await self._db.flush()
