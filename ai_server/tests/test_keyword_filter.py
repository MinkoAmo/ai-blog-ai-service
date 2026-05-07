"""Tests for KeywordFilterService."""
from __future__ import annotations

import pytest
from unittest.mock import AsyncMock, MagicMock

from ai_server.models.shared import Comment, Post
from ai_server.services.keyword_filter import KeywordFilterService


def _make_post(post_id: int, content: str) -> Post:
    post = Post.__new__(Post)
    post.id = post_id
    post.content = content
    post.title = "Title"
    post.status = "pending"
    return post


def _make_comment(comment_id: int, content: str) -> Comment:
    comment = Comment.__new__(Comment)
    comment.id = comment_id
    comment.content = content
    comment.status = "pending"
    return comment


@pytest.fixture
def db():
    db = AsyncMock()
    db.flush = AsyncMock()
    db.add = MagicMock()
    db.execute = AsyncMock()
    return db


@pytest.fixture
def config_with_keywords():
    m = AsyncMock()
    m.get = AsyncMock(return_value=["spam", "offensive", "badword"])
    return m


@pytest.fixture
def config_empty():
    m = AsyncMock()
    m.get = AsyncMock(return_value=[])
    return m


@pytest.mark.asyncio
async def test_keyword_match(db, config_with_keywords):
    svc = KeywordFilterService(db=db, config=config_with_keywords)
    result = await svc.check("This contains spam content")
    assert result.matched is True
    assert result.keyword == "spam"


@pytest.mark.asyncio
async def test_keyword_case_insensitive(db, config_with_keywords):
    svc = KeywordFilterService(db=db, config=config_with_keywords)
    result = await svc.check("This is OFFENSIVE text")
    assert result.matched is True
    assert result.keyword == "offensive"


@pytest.mark.asyncio
async def test_no_keyword_match(db, config_with_keywords):
    svc = KeywordFilterService(db=db, config=config_with_keywords)
    result = await svc.check("This is perfectly fine content")
    assert result.matched is False
    assert result.keyword is None


@pytest.mark.asyncio
async def test_empty_banned_list(db, config_empty):
    svc = KeywordFilterService(db=db, config=config_empty)
    result = await svc.check("spam offensive badword nothing happens")
    assert result.matched is False


@pytest.mark.asyncio
async def test_apply_to_post_match(db, config_with_keywords):
    post = _make_post(1, "This has badword in it")
    svc = KeywordFilterService(db=db, config=config_with_keywords)
    matched = await svc.apply_to_post(post)
    assert matched == "badword"
    db.add.assert_called_once()
    db.flush.assert_awaited()


@pytest.mark.asyncio
async def test_apply_to_post_no_match(db, config_with_keywords):
    post = _make_post(1, "This is fine content")
    svc = KeywordFilterService(db=db, config=config_with_keywords)
    matched = await svc.apply_to_post(post)
    assert matched is None
    db.add.assert_not_called()


@pytest.mark.asyncio
async def test_apply_to_comment_match(db, config_with_keywords):
    comment = _make_comment(1, "spam everywhere")
    svc = KeywordFilterService(db=db, config=config_with_keywords)
    matched = await svc.apply_to_comment(comment)
    assert matched == "spam"
    db.add.assert_called_once()
