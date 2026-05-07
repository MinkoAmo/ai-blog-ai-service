"""POST /ai/duplicate-check"""
from __future__ import annotations

import structlog
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from ai_server.config import get_settings
from ai_server.database import get_db
from ai_server.schemas.duplicate import DuplicateCheckRequest, DuplicateCheckResponse
from ai_server.services.config_service import ConfigService
from ai_server.services.duplicate_service import DuplicateService
from ai_server.services.embedding_service import EmbeddingService
from ai_server.services.llm_client import get_llm_client, RateLimitError
from ai_server.services.mock_ai_responses import build_duplicate_mock

router = APIRouter()
logger = structlog.get_logger(__name__)
settings = get_settings()


@router.post("/duplicate-check", response_model=DuplicateCheckResponse)
async def duplicate_check(
    body: DuplicateCheckRequest,
    db: AsyncSession = Depends(get_db),
) -> DuplicateCheckResponse:
    if settings.ai_mock_enabled:
        return build_duplicate_mock(body.post_id, body.content, settings.ai_mock_seed)

    config = ConfigService(db)
    llm = get_llm_client(db)
    embedding = EmbeddingService()
    svc = DuplicateService(db, llm, embedding, config)
    try:
        return await svc.check(body.post_id, body.content)
    except RateLimitError as exc:
        raise HTTPException(status_code=429, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    except Exception as exc:
        logger.error("duplicate_check_api_error", error=str(exc))
        raise HTTPException(status_code=500, detail="Internal server error")
