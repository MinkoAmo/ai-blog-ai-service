"""Tests for SentimentService."""
from __future__ import annotations

import json
import pytest
from unittest.mock import AsyncMock, MagicMock, patch

from ai_server.services.sentiment_service import SentimentService


def make_svc(db, llm, config):
    return SentimentService(db=db, llm=llm, config=config)


@pytest.fixture
def db():
    db = AsyncMock()
    db.flush = AsyncMock()
    db.add = MagicMock()
    # Simulate execute returning a scalar result (no existing row)
    execute_result = AsyncMock()
    execute_result.scalar_one_or_none = MagicMock(return_value=None)
    db.execute = AsyncMock(return_value=execute_result)
    return db


@pytest.fixture
def llm():
    return AsyncMock()


@pytest.fixture
def config():
    m = AsyncMock()
    m.get = AsyncMock(return_value=100)  # min_chars default
    return m


@pytest.mark.asyncio
async def test_sentiment_happy_path(db, llm, config):
    llm.complete = AsyncMock(
        return_value=json.dumps({"tone": "positive", "score": 0.95, "keywords": ["good"]})
    )
    content = "x" * 150
    svc = make_svc(db, llm, config)
    result = await svc.analyze(post_id=1, content=content)

    assert result.tone == "positive"
    assert result.score == 0.95
    assert result.skipped is False
    llm.complete.assert_awaited_once()


@pytest.mark.asyncio
async def test_sentiment_content_too_short(db, llm, config):
    config.get = AsyncMock(return_value=100)
    svc = make_svc(db, llm, config)
    result = await svc.analyze(post_id=1, content="short")

    assert result.skipped is True
    assert result.reason == "content_too_short"
    assert result.tone is None
    llm.complete.assert_not_called()


@pytest.mark.asyncio
async def test_sentiment_invalid_json_raises(db, llm, config):
    llm.complete = AsyncMock(return_value="NOT JSON {{{}}")
    svc = make_svc(db, llm, config)
    with pytest.raises(ValueError, match="invalid JSON"):
        await svc.analyze(post_id=1, content="x" * 150)


@pytest.mark.asyncio
async def test_sentiment_confidence_value(db, llm, config):
    llm.complete = AsyncMock(
        return_value=json.dumps({"tone": "neutral", "score": 0.55, "keywords": []})
    )
    content = "x" * 200
    svc = make_svc(db, llm, config)
    result = await svc.analyze(post_id=2, content=content)
    assert result.score == 0.55
