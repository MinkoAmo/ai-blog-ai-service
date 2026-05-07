"""POST /ai/suggest-tags"""
from __future__ import annotations

import structlog
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from ai_server.config import get_settings
from ai_server.database import get_db
from ai_server.schemas.suggest_tags import SuggestTagsRequest, SuggestTagsResponse
from ai_server.services.config_service import ConfigService
from ai_server.services.llm_client import get_llm_client, RateLimitError
from ai_server.services.mock_ai_responses import build_suggest_tags_mock
from ai_server.services.suggest_tags_service import SuggestTagsService

router = APIRouter()
logger = structlog.get_logger(__name__)
settings = get_settings()


@router.post("/suggest-tags", response_model=SuggestTagsResponse)
async def suggest_tags(
    body: SuggestTagsRequest,
    db: AsyncSession = Depends(get_db),
) -> SuggestTagsResponse:
    if settings.ai_mock_enabled:
        return build_suggest_tags_mock(body.post_id, body.content, body.title)

    config = ConfigService(db)
    llm = get_llm_client(db)
    svc = SuggestTagsService(db, llm, config)
    try:
        return await svc.suggest(body.post_id, body.content, title=body.title)
    except RateLimitError as exc:
        raise HTTPException(status_code=429, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    except Exception as exc:
        logger.error("suggest_tags_api_error", error=str(exc))
        raise HTTPException(status_code=500, detail="Internal server error")
