from __future__ import annotations

from typing import Optional
from pydantic import BaseModel, Field


class DuplicateCheckRequest(BaseModel):
    post_id: str
    content: str


class DuplicateMatch(BaseModel):
    post_id: str
    cosine_score: float
    similarity_type: Optional[str] = None
    llm_confirmed: bool = False


class DuplicateConfirmLLMResponse(BaseModel):
    is_duplicate: bool
    similarity_type: str = Field(..., description="identical | paraphrase | related | different")
    explanation: str


class DuplicateCheckResponse(BaseModel):
    post_id: str
    is_duplicate: bool
    matches: list[DuplicateMatch]
