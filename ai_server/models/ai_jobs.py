from __future__ import annotations

from datetime import datetime
from typing import Optional

from sqlalchemy import BigInteger, DateTime, ForeignKey, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from ai_server.database import Base


class AIJob(Base):
    __tablename__ = "ai_jobs"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    job_type: Mapped[str] = mapped_column(String(50), nullable=False)
    # job_type: 'sentiment' | 'summarize' | 'suggest_tags' | 'duplicate_check'
    #           'moderate_post' | 'moderate_comment' | 'post_pipeline'

    target_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    target_type: Mapped[str] = mapped_column(String(20), nullable=False)  # 'post' | 'comment'

    status: Mapped[str] = mapped_column(String(20), nullable=False, default="queued")
    # status: 'queued' → 'running' → 'done' | 'failed' | 'skipped'

    retry_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    max_retries: Mapped[int] = mapped_column(Integer, nullable=False, default=3)
    error_message: Mapped[Optional[str]] = mapped_column(Text)

    scheduled_at: Mapped[Optional[datetime]] = mapped_column(DateTime, default=func.now())
    started_at: Mapped[Optional[datetime]] = mapped_column(DateTime)
    finished_at: Mapped[Optional[datetime]] = mapped_column(DateTime)
    created_at: Mapped[Optional[datetime]] = mapped_column(DateTime, default=func.now())

    celery_task_id: Mapped[Optional[str]] = mapped_column(String(50))


class AIJobLog(Base):
    __tablename__ = "ai_job_logs"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    job_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("ai_jobs.id"), nullable=False)
    level: Mapped[str] = mapped_column(String(10), nullable=False, default="info")
    # level: 'debug' | 'info' | 'warn' | 'error'
    message: Mapped[str] = mapped_column(Text, nullable=False)
    metadata_json: Mapped[Optional[str]] = mapped_column("metadata", Text)  # JSON: {tokens_used, model, latency_ms}
    created_at: Mapped[Optional[datetime]] = mapped_column(DateTime, default=func.now())
