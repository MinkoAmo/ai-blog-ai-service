from __future__ import annotations

from typing import Optional
from pydantic import BaseModel


class SummarizeRequest(BaseModel):
    post_id: str
    content: str


class SummarizeLLMResponse(BaseModel):
    summary: str


class SummarizeResponse(BaseModel):
    post_id: str
    summary: Optional[str]
    skipped: bool = False
    reason: Optional[str] = None
