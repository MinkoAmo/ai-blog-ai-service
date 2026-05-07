from __future__ import annotations

from typing import Optional
from pydantic import BaseModel, Field


class SentimentRequest(BaseModel):
    post_id: str
    content: str


class SentimentLLMResponse(BaseModel):
    tone: str = Field(..., pattern="^(positive|negative|neutral)$")
    score: float = Field(..., ge=-1.0, le=1.0)
    keywords: list[str] = Field(default_factory=list)


class SentimentResponse(BaseModel):
    post_id: str
    tone: Optional[str]
    score: Optional[float]
    keywords: list[str] = Field(default_factory=list)
    skipped: bool = False
    reason: Optional[str] = None
