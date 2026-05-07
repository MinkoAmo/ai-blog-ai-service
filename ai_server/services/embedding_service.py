"""
sentence-transformers wrapper + cosine similarity utilities.
Model is loaded once (singleton) to avoid repeated disk I/O.
"""
from __future__ import annotations

import json
from typing import Optional

import numpy as np
import structlog
from sentence_transformers import SentenceTransformer

from ai_server.config import get_settings

logger = structlog.get_logger(__name__)
settings = get_settings()

_model: Optional[SentenceTransformer] = None


def _get_model() -> SentenceTransformer:
    global _model
    if _model is None:
        logger.info("loading_embedding_model", model=settings.embedding_model)
        _model = SentenceTransformer(settings.embedding_model)
    return _model


class EmbeddingService:
    @property
    def model_name(self) -> str:
        return settings.embedding_model

    def encode(self, text: str) -> list[float]:
        """Return a list[float] embedding for the given text."""
        model = _get_model()
        vector = model.encode(text, normalize_embeddings=True)
        return vector.tolist()

    def cosine_similarity(self, a: list[float], b: list[float]) -> float:
        """Return cosine similarity between two normalised embedding vectors."""
        va = np.array(a, dtype=np.float32)
        vb = np.array(b, dtype=np.float32)
        norm_a = np.linalg.norm(va)
        norm_b = np.linalg.norm(vb)
        if norm_a == 0 or norm_b == 0:
            return 0.0
        return float(np.dot(va, vb) / (norm_a * norm_b))

    @staticmethod
    def serialize(vector: list[float]) -> str:
        return json.dumps(vector)

    @staticmethod
    def deserialize(value: str) -> list[float]:
        return json.loads(value)
