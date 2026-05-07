"""
Forum Thread Comment Moderation Service.
Keyword filter runs first; LLM moderation follows.
Same logic as comment moderation but operates on thread_comments table.
"""
from __future__ import annotations

import json
import uuid
from typing import Optional

import structlog
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from ai_server.config import get_settings
from ai_server.models.shared import ActivityLog, ModerationLog, ThreadComment
from ai_server.schemas.moderation import ModerationLLMResponse, ModerateThreadCommentResponse
from ai_server.services.config_service import ConfigService
from ai_server.services.keyword_filter import KeywordFilterService
from ai_server.services.llm_client import LLMClient, GLMLLMClient, GLMLLMClient
from ai_server.services.local_moderation import get_local_moderation_engine
from ai_server.services.prompt_loader import load_prompt, render_prompt

logger = structlog.get_logger(__name__)
settings = get_settings()

# Reuse the comment moderation prompts
_SYSTEM_PROMPT_FILE = "moderate_comment_system.txt"
_USER_PROMPT_FILE = "moderate_comment_user.txt"


class ModerateThreadCommentService:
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

    async def moderate(self, thread_comment_id: str, content: str) -> ModerateThreadCommentResponse:
        result = await self._db.execute(
            select(ThreadComment).where(ThreadComment.id == thread_comment_id)
        )
        thread_comment = result.scalar_one_or_none()
        if thread_comment is None:
            raise ValueError(f"ThreadComment {thread_comment_id} not found")

        # Keyword filter first
        matched_keyword = await self._keyword_filter.apply_to_thread_comment(thread_comment)
        if matched_keyword:
            await self._write_activity(thread_comment_id, success=True)
            return ModerateThreadCommentResponse(
                thread_comment_id=thread_comment_id,
                result="rejected",
                confidence=1.0,
                reason=f"banned_keyword: {matched_keyword}",
                auto_applied=True,
            )

        if str(settings.ai_provider).lower() == "local":
            reject_threshold = float(await self._config.get("local_reject_threshold", default=0.78))
            approve_threshold = float(await self._config.get("local_approve_threshold", default=0.35))
            local_result = get_local_moderation_engine().moderate(
                content=content,
                reject_threshold=reject_threshold,
                approve_threshold=approve_threshold,
            )
            parsed = ModerationLLMResponse(**local_result)
        else:
            system_prompt = load_prompt(_SYSTEM_PROMPT_FILE)
            user_prompt = render_prompt(_USER_PROMPT_FILE, content=content)

            raw = await self._llm.complete(system_prompt, user_prompt)
            parsed = self._parse_response(raw)
            if parsed is None:
                raise ValueError(
                    f"LLM returned invalid JSON for moderate_thread_comment, id={thread_comment_id}"
                )

        confidence_threshold: float = float(
            await self._config.get("confidence_threshold_auto", default=0.9)
        )
        auto_applied = parsed.result == "approved" or parsed.confidence >= confidence_threshold

        mod_log = ModerationLog(
            id=str(uuid.uuid4()),
            thread_comment_id=str(thread_comment_id),
            decision=parsed.result,
            method="ai",
            ai_confidence=parsed.confidence,
            reason=parsed.reason,
        )
        self._db.add(mod_log)

        if auto_applied:
            new_status = parsed.result if parsed.result != "needs_review" else "pending"
            await self._db.execute(
                update(ThreadComment)
                .where(ThreadComment.id == thread_comment_id)
                .values(status=new_status)
            )

        await self._db.flush()
        await self._write_activity(thread_comment_id, success=True)
        logger.info(
            "thread_comment_moderation_completed",
            thread_comment_id=thread_comment_id,
            result=parsed.result,
            confidence=parsed.confidence,
            auto_applied=auto_applied,
        )
        return ModerateThreadCommentResponse(
            thread_comment_id=thread_comment_id,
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
            logger.error("moderate_thread_comment_invalid_json", error=str(exc), raw=raw[:500])
            return None

    async def _write_activity(self, thread_comment_id: str, success: bool) -> None:
        action = "ai_thread_comment_moderation" if success else "ai_thread_comment_moderation_failed"
        self._db.add(ActivityLog(
            id=str(uuid.uuid4()),
            action=action,
            target_type="thread_comment",
            target_id=str(thread_comment_id),
        ))
        await self._db.flush()
