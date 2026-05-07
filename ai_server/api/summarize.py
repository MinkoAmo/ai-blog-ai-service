"""POST /ai/summarize"""
from __future__ import annotations

import structlog
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from ai_server.config import get_settings
from ai_server.database import get_db
from ai_server.schemas.summarize import SummarizeRequest, SummarizeResponse
from ai_server.services.config_service import ConfigService
from ai_server.services.llm_client import get_llm_client, RateLimitError
from ai_server.services.mock_ai_responses import build_summarize_mock
from ai_server.services.summarize_service import SummarizeService

router = APIRouter()
logger = structlog.get_logger(__name__)
settings = get_settings()


@router.post("/summarize", response_model=SummarizeResponse)
async def summarize_content(
    body: SummarizeRequest,
    db: AsyncSession = Depends(get_db),
) -> SummarizeResponse:
    if settings.ai_mock_enabled:
        return build_summarize_mock(body.post_id, body.content)

    config = ConfigService(db)
    llm = get_llm_client(db)
    svc = SummarizeService(db, llm, config)
    try:
        return await svc.summarize(body.post_id, body.content)
    except RateLimitError as exc:
        raise HTTPException(status_code=429, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    except Exception as exc:
        logger.error("summarize_api_error", error=str(exc))
        raise HTTPException(status_code=500, detail="Internal server error")
