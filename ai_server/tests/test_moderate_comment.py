"""Tests for ModerateCommentService."""
from __future__ import annotations

import json
import pytest
from unittest.mock import AsyncMock, MagicMock

from ai_server.models.shared import Comment
from ai_server.services.keyword_filter import KeywordFilterService
from ai_server.services.moderate_comment_service import ModerateCommentService


def _make_comment(comment_id: int, content: str, status: str = "pending") -> Comment:
    comment = Comment.__new__(Comment)
    comment.id = comment_id
    comment.content = content
    comment.status = status
    comment.post_id = 1
    comment.user_id = 1
    return comment


@pytest.fixture
def db():
    db = AsyncMock()
    db.flush = AsyncMock()
    db.add = MagicMock()
    db.execute = AsyncMock()
    return db


@pytest.fixture
def llm():
    return AsyncMock()


@pytest.fixture
def config():
    m = AsyncMock()
    m.get = AsyncMock(return_value=0.9)
    return m


@pytest.fixture
def keyword_filter():
    kf = AsyncMock(spec=KeywordFilterService)
    kf.apply_to_comment = AsyncMock(return_value=None)
    return kf


def make_svc(db, llm, config, keyword_filter):
    return ModerateCommentService(db=db, llm=llm, config=config, keyword_filter=keyword_filter)


@pytest.mark.asyncio
async def test_moderate_comment_approved_auto(db, llm, config, keyword_filter):
    comment = _make_comment(1, "Great post!")

    comment_result = AsyncMock()
    comment_result.scalar_one_or_none = MagicMock(return_value=comment)

    editors_result = AsyncMock()
    editors_result.scalars = MagicMock(return_value=MagicMock(all=MagicMock(return_value=[])))

    activity_result = AsyncMock()
    db.execute = AsyncMock(side_effect=[comment_result, editors_result, activity_result])

    llm.complete = AsyncMock(
        return_value=json.dumps({"result": "approved", "confidence": 0.97, "reason": "OK"})
    )
    svc = make_svc(db, llm, config, keyword_filter)
    result = await svc.moderate(comment_id=1, content="Great post!")

    assert result.result == "approved"
    assert result.auto_applied is True


@pytest.mark.asyncio
async def test_moderate_comment_banned_keyword(db, llm, config, keyword_filter):
    comment = _make_comment(1, "offensive content here")
    keyword_filter.apply_to_comment = AsyncMock(return_value="offensive")

    comment_result = AsyncMock()
    comment_result.scalar_one_or_none = MagicMock(return_value=comment)

    activity_result = AsyncMock()
    db.execute = AsyncMock(side_effect=[comment_result, activity_result])

    svc = make_svc(db, llm, config, keyword_filter)
    result = await svc.moderate(comment_id=1, content="offensive content here")

    assert result.result == "rejected"
    assert result.confidence == 1.0
    llm.complete.assert_not_called()


@pytest.mark.asyncio
async def test_moderate_comment_low_confidence(db, llm, config, keyword_filter):
    comment = _make_comment(1, "Borderline content for review")

    comment_result = AsyncMock()
    comment_result.scalar_one_or_none = MagicMock(return_value=comment)

    editors_result = AsyncMock()
    editors_result.scalars = MagicMock(return_value=MagicMock(all=MagicMock(return_value=[])))

    activity_result = AsyncMock()
    db.execute = AsyncMock(side_effect=[comment_result, editors_result, activity_result])

    llm.complete = AsyncMock(
        return_value=json.dumps({"result": "pending", "confidence": 0.55, "reason": "Unclear"})
    )
    svc = make_svc(db, llm, config, keyword_filter)
    result = await svc.moderate(comment_id=1, content="Borderline content for review")

    assert result.auto_applied is False


@pytest.mark.asyncio
async def test_moderate_comment_invalid_json_raises(db, llm, config, keyword_filter):
    comment = _make_comment(1, "some content to moderate")
    comment_result = AsyncMock()
    comment_result.scalar_one_or_none = MagicMock(return_value=comment)
    db.execute = AsyncMock(return_value=comment_result)

    llm.complete = AsyncMock(return_value="INVALID{}")
    svc = make_svc(db, llm, config, keyword_filter)
    with pytest.raises(ValueError, match="invalid JSON"):
        await svc.moderate(comment_id=1, content="some content to moderate")
