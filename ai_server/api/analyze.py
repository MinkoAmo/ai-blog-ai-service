"""
POST /ai/analyze — Stateless combined analysis endpoint for the main backend.

Used by Spring Boot's SimpleAiPostAnalyzerService when creating/updating posts.
Runs sentiment + summarize without storing to DB (no post_id required).
After the post is saved, the backend should trigger POST /ai/pipeline/post
for full persistence (duplicate check, tag suggestions, etc.).
"""
from __future__ import annotations

import json
from typing import Optional

import structlog
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from ai_server.config import get_settings
from ai_server.database import get_db
from ai_server.services.mock_ai_responses import build_sentiment_mock
from ai_server.services.mock_ai_responses import build_summarize_mock
from ai_server.services.config_service import ConfigService
from ai_server.services.llm_client import get_llm_client, RateLimitError
from ai_server.services.prompt_loader import load_prompt, render_prompt

router = APIRouter()
logger = structlog.get_logger(__name__)
settings = get_settings()


class AnalyzeRequest(BaseModel):
    title: Optional[str] = None
    content: str


class AnalyzeResponse(BaseModel):
    sentiment: str
    sentimentScore: float
    summary: Optional[str] = None
    duplicateScore: float = 0.0


@router.post("/analyze", response_model=AnalyzeResponse)
async def analyze_post(
    body: AnalyzeRequest,
    db: AsyncSession = Depends(get_db),
) -> AnalyzeResponse:
    """
    Lightweight synchronous analysis: sentiment + optional summary.
    Does NOT require a post_id and does NOT write to the database.
    Returns values compatible with AiPostAnalysisResult on the Spring Boot side.
    """
    if settings.ai_mock_enabled:
        sentiment_mock = build_sentiment_mock("analyze", body.content)
        summary_mock = build_summarize_mock("analyze", body.content)
        return AnalyzeResponse(
            sentiment=sentiment_mock.tone or "neutral",
            sentimentScore=sentiment_mock.score or 0.0,
            summary=summary_mock.summary,
            duplicateScore=0.0,
        )

    config = ConfigService(db)
    llm = get_llm_client(db)

    content = body.content or ""
    sentiment = "neutral"
    sentiment_score = 0.0
    summary: Optional[str] = None

    try:
        # --- Sentiment ---
        min_chars_sentiment: int = int(
            await config.get("sentiment_min_chars", default=100)
        )
        if len(content) >= min_chars_sentiment:
            system_prompt = load_prompt("sentiment_system.txt")
            user_prompt = render_prompt("sentiment_user.txt", content=content)
            raw = await llm.complete(system_prompt, user_prompt)
            try:
                data = json.loads(raw.strip())
                sentiment = data.get("tone", "neutral")
                sentiment_score = float(data.get("score", 0.0))
            except Exception:
                logger.warning("analyze_sentiment_parse_error", raw=raw[:200])

        # --- Summary ---
        min_chars_summary: int = int(
            await config.get("summary_min_chars", default=300)
        )
        if len(content) >= min_chars_summary:
            system_prompt = load_prompt("summarize_system.txt")
            user_prompt = render_prompt("summarize_user.txt", content=content)
            raw = await llm.complete(system_prompt, user_prompt, max_tokens=512)
            try:
                data = json.loads(raw.strip())
                summary = data.get("summary")
            except Exception:
                logger.warning("analyze_summary_parse_error", raw=raw[:200])

    except RateLimitError as exc:
        raise HTTPException(status_code=429, detail=str(exc))
    except Exception as exc:
        logger.error("analyze_error", error=str(exc))
        raise HTTPException(status_code=500, detail="AI analysis failed")

    return AnalyzeResponse(
        sentiment=sentiment,
        sentimentScore=sentiment_score,
        summary=summary,
        duplicateScore=0.0,
    )
