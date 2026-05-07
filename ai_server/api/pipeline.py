"""POST /ai/pipeline/post"""
from __future__ import annotations

import structlog
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from ai_server.database import get_db
from ai_server.tasks.post_pipeline import run_post_pipeline

router = APIRouter()
logger = structlog.get_logger(__name__)


class PipelinePostRequest(BaseModel):
    post_id: str


class PipelinePostResponse(BaseModel):
    task_id: str
    post_id: str
    status: str


@router.post("/pipeline/post", response_model=PipelinePostResponse)
async def trigger_post_pipeline(
    body: PipelinePostRequest,
    db: AsyncSession = Depends(get_db),
) -> PipelinePostResponse:
    try:
        task = run_post_pipeline.delay(body.post_id)
        return PipelinePostResponse(
            task_id=task.id,
            post_id=body.post_id,
            status="queued",
        )
    except Exception as exc:
        logger.error("pipeline_trigger_error", post_id=body.post_id, error=str(exc))
        raise HTTPException(status_code=500, detail="Failed to queue pipeline task")
