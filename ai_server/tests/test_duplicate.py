"""Tests for DuplicateService."""
from __future__ import annotations

import json
import pytest
from unittest.mock import AsyncMock, MagicMock, patch

from ai_server.models.ai_embeddings import AIEmbedding
from ai_server.services.duplicate_service import DuplicateService
from ai_server.services.embedding_service import EmbeddingService


def _make_embedding(post_id: int, vector: list[float]) -> AIEmbedding:
    emb = AIEmbedding.__new__(AIEmbedding)
    emb.post_id = post_id
    emb.vector = json.dumps(vector)
    emb.model_name = "test"
    emb.content_hash = "testhash"
    return emb


@pytest.fixture
def embedding_svc():
    svc = MagicMock(spec=EmbeddingService)
    svc.encode = MagicMock(return_value=[1.0, 0.0])
    svc.cosine_similarity = MagicMock(return_value=0.9)
    svc.serialize = MagicMock(side_effect=json.dumps)
    svc.deserialize = MagicMock(side_effect=json.loads)
    return svc


@pytest.fixture
def db():
    db = AsyncMock()
    db.flush = AsyncMock()
    db.add = MagicMock()
    return db


@pytest.fixture
def llm():
    return AsyncMock()


@pytest.fixture
def config():
    m = AsyncMock()
    m.get = AsyncMock(return_value=0.8)
    return m


def make_svc(db, llm, embedding_svc, config):
    return DuplicateService(db=db, llm=llm, embedding=embedding_svc, config=config)


@pytest.mark.asyncio
async def test_duplicate_happy_path_no_other_posts(db, llm, embedding_svc, config):
    """When no other embeddings exist, should return is_duplicate=False."""
    target_emb = _make_embedding(1, [1.0, 0.0])

    # execute calls: ensure_embedding (get emb), fetch all embeddings, get target emb
    no_emb = AsyncMock()
    no_emb.scalar_one_or_none = MagicMock(return_value=None)

    all_emb = AsyncMock()
    all_emb.scalars = MagicMock(return_value=MagicMock(all=MagicMock(return_value=[])))

    target_result = AsyncMock()
    target_result.scalar_one_or_none = MagicMock(return_value=target_emb)

    analysis_result = AsyncMock()
    analysis_result.scalar_one_or_none = MagicMock(return_value=None)

    activity_result = AsyncMock()

    db.execute = AsyncMock(side_effect=[no_emb, all_emb, target_result, analysis_result])

    svc = make_svc(db, llm, embedding_svc, config)
    result = await svc.check(post_id=1, content="x" * 200)

    assert result.is_duplicate is False
    assert result.matches == []


@pytest.mark.asyncio
async def test_duplicate_llm_invalid_json(db, llm, embedding_svc, config):
    """LLM returns invalid JSON → match not added, no crash."""
    target_emb = _make_embedding(1, [1.0, 0.0])
    other_emb = _make_embedding(2, [0.9, 0.1])

    no_emb = AsyncMock()
    no_emb.scalar_one_or_none = MagicMock(return_value=None)

    all_emb = AsyncMock()
    all_emb.scalars = MagicMock(return_value=MagicMock(all=MagicMock(return_value=[other_emb])))

    target_result = AsyncMock()
    target_result.scalar_one_or_none = MagicMock(return_value=target_emb)

    # post content for other post
    content_result = AsyncMock()
    content_result.first = MagicMock(return_value=("other content",))

    # post row for handle_duplicate
    post_result = AsyncMock()
    post_result.scalar_one_or_none = MagicMock(return_value=None)

    analysis_result = AsyncMock()
    analysis_result.scalar_one_or_none = MagicMock(return_value=None)

    db.execute = AsyncMock(
        side_effect=[no_emb, all_emb, target_result, content_result, analysis_result]
    )
    llm.complete = AsyncMock(return_value="NOT VALID JSON")

    embedding_svc.cosine_similarity = MagicMock(return_value=0.9)

    svc = make_svc(db, llm, embedding_svc, config)
    result = await svc.check(post_id=1, content="some content here")

    assert result.is_duplicate is False
