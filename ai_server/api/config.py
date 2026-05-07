"""GET/POST /ai/config, /ai/config/validate, /ai/config/reload"""
from __future__ import annotations

import json

import structlog
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ai_server.database import get_db
from ai_server.models.shared import AIConfig
from ai_server.schemas.config import (
    ConfigGetResponse,
    ConfigSetRequest,
    ConfigValidateLLMResponse,
    ConfigValidateRequest,
    ConfigValidateResponse,
)
from ai_server.services.config_service import ConfigService
from ai_server.services.llm_client import get_llm_client, RateLimitError
from ai_server.services.prompt_loader import load_prompt

router = APIRouter()
logger = structlog.get_logger(__name__)


@router.get("/config/{key}", response_model=ConfigGetResponse)
async def get_config(
    key: str,
    db: AsyncSession = Depends(get_db),
) -> ConfigGetResponse:
    config = ConfigService(db)
    value = await config.get(key)
    if value is None:
        raise HTTPException(status_code=404, detail=f"Config key '{key}' not found")
    return ConfigGetResponse(key=key, value=value)


@router.post("/config", response_model=ConfigGetResponse)
async def set_config(
    body: ConfigSetRequest,
    db: AsyncSession = Depends(get_db),
) -> ConfigGetResponse:
    result = await db.execute(select(AIConfig).where(AIConfig.config_key == body.key))
    row = result.scalar_one_or_none()
    value_str = json.dumps(body.value) if not isinstance(body.value, str) else body.value
    if row is None:
        row = AIConfig(config_key=body.key, config_value=value_str)
        db.add(row)
    else:
        row.config_value = value_str
    await db.flush()

    # Invalidate cache for this key
    config = ConfigService(db)
    await config._refresh_key(body.key)
    return ConfigGetResponse(key=body.key, value=body.value)


@router.post("/config/reload")
async def reload_config(
    db: AsyncSession = Depends(get_db),
) -> dict:
    config = ConfigService(db)
    await config.reload_all()
    return {"status": "ok", "message": "Config cache reloaded"}


@router.post("/config/validate", response_model=ConfigValidateResponse)
async def validate_config(
    body: ConfigValidateRequest,
    db: AsyncSession = Depends(get_db),
) -> ConfigValidateResponse:
    llm = get_llm_client(db)
    system_prompt = load_prompt("config_validate_system.txt")
    try:
        raw = await llm.complete(system_prompt, body.config_json)
        data = json.loads(raw.strip())
        parsed = ConfigValidateLLMResponse(**data)
        return ConfigValidateResponse(
            valid=parsed.valid,
            issues=parsed.issues,
            suggestions=parsed.suggestions,
        )
    except RateLimitError as exc:
        raise HTTPException(status_code=429, detail=str(exc))
    except (json.JSONDecodeError, Exception) as exc:
        logger.error("config_validate_error", error=str(exc))
        raise HTTPException(status_code=422, detail="Failed to validate config via LLM")
