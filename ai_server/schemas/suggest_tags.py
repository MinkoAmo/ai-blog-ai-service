from __future__ import annotations

from typing import Optional
from pydantic import BaseModel


class SuggestTagsRequest(BaseModel):
    post_id: Optional[str] = None
    content: str
    title: Optional[str] = None
    existing_tags: Optional[list[str]] = None


class SuggestTagsPreviewResponse(BaseModel):
    tags: Optional[list[str]]
    skipped: bool = False
    reason: Optional[str] = None


class SuggestTagsLLMResponse(BaseModel):
    tags: list[str]


class SuggestTagsResponse(BaseModel):
    post_id: Optional[str] = None
    tags: Optional[list[str]]
    skipped: bool = False
    reason: Optional[str] = None
