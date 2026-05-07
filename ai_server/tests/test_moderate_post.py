"""Tests for ModeratePostService."""
from __future__ import annotations

import json
import pytest
from unittest.mock import AsyncMock, MagicMock

from ai_server.models.shared import Post
from ai_server.services.keyword_filter import KeywordFilterService
from ai_server.services.moderate_post_service import ModeratePostService


def _make_post(post_id: int, content: str, status: str = "pending") -> Post:
    post = Post.__new__(Post)
    post.id = post_id
    post.content = content
    post.title = "Test title"
    post.status = status
    return post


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
def keyword_filter(db, config):
    kf = AsyncMock(spec=KeywordFilterService)
    kf.apply_to_post = AsyncMock(return_value=None)
    return kf


def make_svc(db, llm, config, keyword_filter):
    return ModeratePostService(db=db, llm=llm, config=config, keyword_filter=keyword_filter)


@pytest.mark.asyncio
async def test_moderate_post_approved_auto(db, llm, config, keyword_filter):
    post = _make_post(1, "x" * 200)

    post_result = AsyncMock()
    post_result.scalar_one_or_none = MagicMock(return_value=post)

    editors_result = AsyncMock()
    editors_result.scalars = MagicMock(return_value=MagicMock(all=MagicMock(return_value=[])))

    activity_result = AsyncMock()
    db.execute = AsyncMock(side_effect=[post_result, editors_result, activity_result])

    llm.complete = AsyncMock(
        return_value=json.dumps({"result": "approved", "confidence": 0.95, "reason": "OK"})
    )
    config.get = AsyncMock(return_value=0.9)

    svc = make_svc(db, llm, config, keyword_filter)
    result = await svc.moderate(post_id=1, content="x" * 200)

    assert result.result == "approved"
    assert result.auto_applied is True


@pytest.mark.asyncio
async def test_moderate_post_confidence_below_threshold(db, llm, config, keyword_filter):
    """When confidence < threshold, status stays pending and editors are notified."""
    post = _make_post(1, "x" * 200)

    post_result = AsyncMock()
    post_result.scalar_one_or_none = MagicMock(return_value=post)

    editors_result = AsyncMock()
    editors_result.scalars = MagicMock(return_value=MagicMock(all=MagicMock(return_value=[])))

    activity_result = AsyncMock()
    db.execute = AsyncMock(side_effect=[post_result, editors_result, activity_result])

    llm.complete = AsyncMock(
        return_value=json.dumps({"result": "approved", "confidence": 0.7, "reason": "Uncertain"})
    )
    config.get = AsyncMock(return_value=0.9)

    svc = make_svc(db, llm, config, keyword_filter)
    result = await svc.moderate(post_id=1, content="x" * 200)

    assert result.auto_applied is False


@pytest.mark.asyncio
async def test_moderate_post_banned_keyword(db, llm, config, keyword_filter):
    """Keyword hit → stop, no LLM call."""
    post = _make_post(1, "some banned word content")
    keyword_filter.apply_to_post = AsyncMock(return_value="banned")

    post_result = AsyncMock()
    post_result.scalar_one_or_none = MagicMock(return_value=post)

    activity_result = AsyncMock()
    db.execute = AsyncMock(side_effect=[post_result, activity_result])

    svc = make_svc(db, llm, config, keyword_filter)
    result = await svc.moderate(post_id=1, content="some banned word content")

    assert result.result == "rejected"
    assert result.confidence == 1.0
    llm.complete.assert_not_called()


@pytest.mark.asyncio
async def test_moderate_post_invalid_json_raises(db, llm, config, keyword_filter):
    post = _make_post(1, "x" * 200)
    post_result = AsyncMock()
    post_result.scalar_one_or_none = MagicMock(return_value=post)
    db.execute = AsyncMock(return_value=post_result)

    llm.complete = AsyncMock(return_value="not json {{")
    svc = make_svc(db, llm, config, keyword_filter)
    with pytest.raises(ValueError, match="invalid JSON"):
        await svc.moderate(post_id=1, content="x" * 200)
