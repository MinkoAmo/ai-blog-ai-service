"""POST /ai/moderate/post  /ai/moderate/comment  /ai/moderate/thread  /ai/moderate/thread-comment"""
from __future__ import annotations

import structlog
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from ai_server.database import get_db
from ai_server.config import get_settings
from ai_server.schemas.moderation import (
    ModerateCommentRequest,
    ModerateCommentResponse,
    ModeratePostRequest,
    ModeratePostResponse,
    ModerateThreadCommentRequest,
    ModerateThreadCommentResponse,
    ModerateThreadRequest,
    ModerateThreadResponse,
)
from ai_server.services.mock_ai_responses import (
    build_moderate_comment_mock,
    build_moderate_post_mock,
    build_moderate_thread_comment_mock,
    build_moderate_thread_mock,
)
from ai_server.services.config_service import ConfigService
from ai_server.services.keyword_filter import KeywordFilterService
from ai_server.services.llm_client import get_llm_client, RateLimitError
from ai_server.services.moderate_comment_service import ModerateCommentService
from ai_server.services.moderate_post_service import ModeratePostService
from ai_server.services.moderate_thread_comment_service import ModerateThreadCommentService
from ai_server.services.moderate_thread_service import ModerateThreadService

router = APIRouter()
logger = structlog.get_logger(__name__)
settings = get_settings()


@router.post("/moderate/post", response_model=ModeratePostResponse)
async def moderate_post(
    body: ModeratePostRequest,
    db: AsyncSession = Depends(get_db),
) -> ModeratePostResponse:
    if settings.ai_mock_enabled:
        return build_moderate_post_mock(body.post_id, body.title, body.content)

    config = ConfigService(db)
    llm = get_llm_client(db)
    kf = KeywordFilterService(db, config)
    svc = ModeratePostService(db, llm, config, kf)
    try:
        return await svc.moderate(body.post_id, body.content, title=body.title)
    except RateLimitError as exc:
        raise HTTPException(status_code=429, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    except Exception as exc:
        logger.error("moderate_post_api_error", error=str(exc))
        raise HTTPException(status_code=500, detail="Internal server error")


@router.post("/moderate/comment", response_model=ModerateCommentResponse)
async def moderate_comment(
    body: ModerateCommentRequest,
    db: AsyncSession = Depends(get_db),
) -> ModerateCommentResponse:
    if settings.ai_mock_enabled:
        return build_moderate_comment_mock(body.comment_id, body.content)

    config = ConfigService(db)
    llm = get_llm_client(db)
    kf = KeywordFilterService(db, config)
    svc = ModerateCommentService(db, llm, config, kf)
    try:
        return await svc.moderate(body.comment_id, body.content)
    except RateLimitError as exc:
        raise HTTPException(status_code=429, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    except Exception as exc:
        logger.error("moderate_comment_api_error", error=str(exc))
        raise HTTPException(status_code=500, detail="Internal server error")


@router.post("/moderate/thread", response_model=ModerateThreadResponse)
async def moderate_thread(
    body: ModerateThreadRequest,
    db: AsyncSession = Depends(get_db),
) -> ModerateThreadResponse:
    if settings.ai_mock_enabled:
        return build_moderate_thread_mock(body.thread_id, body.title, body.body)

    config = ConfigService(db)
    llm = get_llm_client(db)
    kf = KeywordFilterService(db, config)
    svc = ModerateThreadService(db, llm, config, kf)
    try:
        return await svc.moderate(body.thread_id, body.title, body.body)
    except RateLimitError as exc:
        raise HTTPException(status_code=429, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    except Exception as exc:
        logger.error("moderate_thread_api_error", error=str(exc))
        raise HTTPException(status_code=500, detail="Internal server error")


@router.post("/moderate/thread-comment", response_model=ModerateThreadCommentResponse)
async def moderate_thread_comment(
    body: ModerateThreadCommentRequest,
    db: AsyncSession = Depends(get_db),
) -> ModerateThreadCommentResponse:
    if settings.ai_mock_enabled:
        return build_moderate_thread_comment_mock(body.thread_comment_id, body.content)

    config = ConfigService(db)
    llm = get_llm_client(db)
    kf = KeywordFilterService(db, config)
    svc = ModerateThreadCommentService(db, llm, config, kf)
    try:
        return await svc.moderate(body.thread_comment_id, body.content)
    except RateLimitError as exc:
        raise HTTPException(status_code=429, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    except Exception as exc:
        logger.error("moderate_thread_comment_api_error", error=str(exc))
        raise HTTPException(status_code=500, detail="Internal server error")
