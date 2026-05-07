"""POST /ai/sentiment"""
from __future__ import annotations

import structlog
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from ai_server.config import get_settings
from ai_server.database import get_db
from ai_server.schemas.sentiment import SentimentRequest, SentimentResponse
from ai_server.services.config_service import ConfigService
from ai_server.services.llm_client import get_llm_client, RateLimitError
from ai_server.services.mock_ai_responses import build_sentiment_mock
from ai_server.services.sentiment_service import SentimentService

router = APIRouter()
logger = structlog.get_logger(__name__)
settings = get_settings()


@router.post("/sentiment", response_model=SentimentResponse)
async def analyze_sentiment(
    body: SentimentRequest,
    db: AsyncSession = Depends(get_db),
) -> SentimentResponse:
    if settings.ai_mock_enabled:
        return build_sentiment_mock(body.post_id, body.content)

    config = ConfigService(db)
    llm = get_llm_client(db)
    svc = SentimentService(db, llm, config)
    try:
        return await svc.analyze(body.post_id, body.content)
    except RateLimitError as exc:
        raise HTTPException(status_code=429, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    except Exception as exc:
        logger.error("sentiment_api_error", error=str(exc))
        raise HTTPException(status_code=500, detail="Internal server error")
