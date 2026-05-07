from __future__ import annotations

from datetime import datetime
from typing import Optional

from sqlalchemy import BigInteger, DateTime, ForeignKey, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from ai_server.database import Base


class AIEmbedding(Base):
    __tablename__ = "ai_embeddings"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    post_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("posts.id"), nullable=False, unique=True
    )
    model_name: Mapped[str] = mapped_column(String(100), nullable=False)
    # e.g. 'paraphrase-multilingual-MiniLM-L12-v2'
    vector: Mapped[str] = mapped_column(Text, nullable=False)
    # JSON array of 384 floats. Production: use pgvector VECTOR(384)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    # SHA256 of content — used to detect when recompute is needed
    created_at: Mapped[Optional[datetime]] = mapped_column(DateTime, default=func.now())
    updated_at: Mapped[Optional[datetime]] = mapped_column(DateTime, onupdate=func.now())
