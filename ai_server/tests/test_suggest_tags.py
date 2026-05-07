"""Tests for SuggestTagsService."""
from __future__ import annotations

import json
import pytest
from unittest.mock import AsyncMock, MagicMock

from ai_server.services.suggest_tags_service import SuggestTagsService


@pytest.fixture
def db():
    db = AsyncMock()
    db.flush = AsyncMock()
    db.add = MagicMock()

    # simulate two execute calls: tags query + upsert analysis
    tags_result = AsyncMock()
    tags_result.all = MagicMock(return_value=[("python",), ("fastapi",)])

    analysis_result = AsyncMock()
    analysis_result.scalar_one_or_none = MagicMock(return_value=None)

    db.execute = AsyncMock(side_effect=[tags_result, analysis_result])
    return db


@pytest.fixture
def llm():
    return AsyncMock()


@pytest.fixture
def config():
    m = AsyncMock()
    m.get = AsyncMock(return_value=100)
    return m


def make_svc(db, llm, config):
    return SuggestTagsService(db=db, llm=llm, config=config)


@pytest.mark.asyncio
async def test_suggest_tags_happy_path(db, llm, config):
    llm.complete = AsyncMock(return_value=json.dumps({"tags": ["python", "api", "web"]}))
    content = "x" * 150
    svc = make_svc(db, llm, config)
    result = await svc.suggest(post_id=1, content=content, title="Test post")

    assert result.tags == ["python", "api", "web"]
    assert result.skipped is False


@pytest.mark.asyncio
async def test_suggest_tags_too_short(db, llm, config):
    svc = make_svc(db, llm, config)
    result = await svc.suggest(post_id=1, content="hi")

    assert result.skipped is True
    assert result.tags is None
    llm.complete.assert_not_called()


@pytest.mark.asyncio
async def test_suggest_tags_invalid_json_raises(db, llm, config):
    llm.complete = AsyncMock(return_value="bad response")
    svc = make_svc(db, llm, config)
    with pytest.raises(ValueError, match="invalid JSON"):
        await svc.suggest(post_id=1, content="x" * 200)
