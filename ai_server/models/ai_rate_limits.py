from __future__ import annotations

from datetime import datetime
from typing import Optional

from sqlalchemy import DateTime, Integer, String, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from ai_server.database import Base


class AIRateLimit(Base):
    __tablename__ = "ai_rate_limits"
    __table_args__ = (UniqueConstraint("provider", "model", name="uk_ratelimit_provider_model"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    provider: Mapped[str] = mapped_column(String(50), nullable=False)  # 'anthropic' | 'openai'
    model: Mapped[str] = mapped_column(String(100), nullable=False)
    requests_per_minute: Mapped[int] = mapped_column(Integer, nullable=False, default=60)
    tokens_per_minute: Mapped[int] = mapped_column(Integer, nullable=False, default=100000)
    current_requests: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    current_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    window_start: Mapped[Optional[datetime]] = mapped_column(DateTime, default=func.now())
