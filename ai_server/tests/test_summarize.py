"""Tests for SummarizeService."""
from __future__ import annotations

import json
import pytest
from unittest.mock import AsyncMock, MagicMock

from ai_server.services.summarize_service import SummarizeService


@pytest.fixture
def db():
    db = AsyncMock()
    db.flush = AsyncMock()
    db.add = MagicMock()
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
    m.get = AsyncMock(return_value=300)
    return m


def make_svc(db, llm, config):
    return SummarizeService(db=db, llm=llm, config=config)


@pytest.mark.asyncio
async def test_summarize_happy_path(db, llm, config):
    llm.complete = AsyncMock(return_value=json.dumps({"summary": "This is a summary."}))
    content = "x" * 350
    svc = make_svc(db, llm, config)
    result = await svc.summarize(post_id=1, content=content)

    assert result.summary == "This is a summary."
    assert result.skipped is False
    llm.complete.assert_awaited_once()


@pytest.mark.asyncio
async def test_summarize_too_short(db, llm, config):
    svc = make_svc(db, llm, config)
    result = await svc.summarize(post_id=1, content="short text")

    assert result.skipped is True
    assert result.summary is None
    llm.complete.assert_not_called()


@pytest.mark.asyncio
async def test_summarize_invalid_json_raises(db, llm, config):
    llm.complete = AsyncMock(return_value="{invalid}")
    svc = make_svc(db, llm, config)
    with pytest.raises(ValueError, match="invalid JSON"):
        await svc.summarize(post_id=1, content="x" * 400)
