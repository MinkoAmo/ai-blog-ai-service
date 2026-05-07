"""
Rule-based keyword filter — no LLM dependency.
Runs before any LLM call in the moderation pipeline.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Optional

import structlog
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from ai_server.models.shared import Comment, ForumThread, ModerationLog, Post, ThreadComment
from ai_server.services.config_service import ConfigService

logger = structlog.get_logger(__name__)


@dataclass
class KeywordFilterResult:
    matched: bool
    keyword: Optional[str] = None


class KeywordFilterService:
    def __init__(self, db: AsyncSession, config: ConfigService) -> None:
        self._db = db
        self._config = config

    async def check(self, content: str) -> KeywordFilterResult:
        """Return KeywordFilterResult(matched=True, keyword=<word>) on first match."""
        banned: list[str] = await self._config.get("banned_keywords", default=[])
        if not isinstance(banned, list):
            banned = []
        content_lower = content.lower()
        for word in banned:
            if str(word).lower() in content_lower:
                return KeywordFilterResult(matched=True, keyword=str(word))
        return KeywordFilterResult(matched=False)

    async def apply_to_post(self, post: Post) -> Optional[str]:
        """
        Run keyword filter on a post.
        Returns the matched keyword if banned, else None.
        On match: inserts moderation_log, updates post.status = 'rejected'.
        """
        result = await self.check(post.content or "")
        if not result.matched:
            return None

        reason = f"banned_keyword: {result.keyword}"
        log = ModerationLog(
            id=str(uuid.uuid4()),
            post_id=str(post.id),
            decision="rejected",
            method="ai",
            ai_confidence=1.0,
            reason=reason,
        )
        self._db.add(log)

        await self._db.execute(
            update(Post).where(Post.id == post.id).values(status="rejected")
        )
        await self._db.flush()
        logger.info("keyword_filter_matched_post", post_id=post.id, keyword=result.keyword)
        return result.keyword

    async def apply_to_comment(self, comment: Comment) -> Optional[str]:
        """
        Run keyword filter on a comment.
        Returns the matched keyword if banned, else None.
        On match: inserts moderation_log, updates comment.status = 'rejected'.
        """
        result = await self.check(comment.content or "")
        if not result.matched:
            return None

        reason = f"banned_keyword: {result.keyword}"
        log = ModerationLog(
            id=str(uuid.uuid4()),
            comment_id=str(comment.id),
            decision="rejected",
            method="ai",
            ai_confidence=1.0,
            reason=reason,
        )
        self._db.add(log)

        await self._db.execute(
            update(Comment).where(Comment.id == comment.id).values(status="rejected")
        )
        await self._db.flush()
        logger.info(
            "keyword_filter_matched_comment",
            comment_id=comment.id,
            keyword=result.keyword,
        )
        return result.keyword

    async def apply_to_thread(self, thread: ForumThread) -> Optional[str]:
        """
        Run keyword filter on a forum thread (title + body).
        Returns the matched keyword if banned, else None.
        On match: inserts moderation_log, updates forum_thread.status = 'rejected'.
        """
        combined = (thread.title or "") + " " + (thread.body or "")
        result = await self.check(combined)
        if not result.matched:
            return None

        reason = f"banned_keyword: {result.keyword}"
        log = ModerationLog(
            id=str(uuid.uuid4()),
            thread_id=str(thread.id),
            decision="rejected",
            method="ai",
            ai_confidence=1.0,
            reason=reason,
        )
        self._db.add(log)

        await self._db.execute(
            update(ForumThread).where(ForumThread.id == thread.id).values(status="rejected")
        )
        await self._db.flush()
        logger.info("keyword_filter_matched_thread", thread_id=thread.id, keyword=result.keyword)
        return result.keyword

    async def apply_to_thread_comment(self, thread_comment: ThreadComment) -> Optional[str]:
        """
        Run keyword filter on a thread comment.
        Returns the matched keyword if banned, else None.
        On match: inserts moderation_log, updates thread_comment.status = 'rejected'.
        """
        result = await self.check(thread_comment.body or "")
        if not result.matched:
            return None

        reason = f"banned_keyword: {result.keyword}"
        log = ModerationLog(
            id=str(uuid.uuid4()),
            thread_comment_id=str(thread_comment.id),
            decision="rejected",
            method="ai",
            ai_confidence=1.0,
            reason=reason,
        )
        self._db.add(log)

        await self._db.execute(
            update(ThreadComment).where(ThreadComment.id == thread_comment.id).values(status="rejected")
        )
        await self._db.flush()
        logger.info(
            "keyword_filter_matched_thread_comment",
            thread_comment_id=thread_comment.id,
            keyword=result.keyword,
        )
        return result.keyword
