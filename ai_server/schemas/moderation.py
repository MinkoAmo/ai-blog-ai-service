from __future__ import annotations

from typing import Optional
from pydantic import BaseModel, Field


class ModeratePostRequest(BaseModel):
    post_id: str
    content: str
    title: Optional[str] = None


class ModerateCommentRequest(BaseModel):
    comment_id: str
    content: str


class ModerateThreadRequest(BaseModel):
    thread_id: str
    title: str
    body: str


class ModerateThreadCommentRequest(BaseModel):
    thread_comment_id: str
    content: str


class ModerationLLMResponse(BaseModel):
    result: str = Field(..., pattern="^(approved|rejected|needs_review)$")
    confidence: float = Field(..., ge=0.0, le=1.0)
    reason: str


class ModeratePostResponse(BaseModel):
    post_id: str
    result: str
    confidence: float
    reason: str
    auto_applied: bool


class ModerateCommentResponse(BaseModel):
    comment_id: str
    result: str
    confidence: float
    reason: str
    auto_applied: bool


class ModerateThreadResponse(BaseModel):
    thread_id: str
    result: str
    confidence: float
    reason: str
    auto_applied: bool


class ModerateThreadCommentResponse(BaseModel):
    thread_comment_id: str
    result: str
    confidence: float
    reason: str
    auto_applied: bool
