"""
AI Config Cache Service.
Caches ai_config rows in ai_config_cache table with a 60-second TTL.
All services must call config_service.get(key) — never query ai_config directly.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta
from typing import Any, Optional

import structlog
from sqlalchemy import select, delete
from sqlalchemy.ext.asyncio import AsyncSession

from ai_server.config import get_settings
from ai_server.models.ai_config_cache import AIConfigCache
from ai_server.models.shared import AIConfig

logger = structlog.get_logger(__name__)
settings = get_settings()


class ConfigService:
    def __init__(self, db: AsyncSession) -> None:
        self._db = db

    async def get(self, key: str, default: Any = None) -> Any:
        """Return config value from cache; refresh from DB on miss/expiry."""
        now = datetime.utcnow()

        result = await self._db.execute(
            select(AIConfigCache).where(AIConfigCache.config_key == key)
        )
        cached = result.scalar_one_or_none()

        if cached is not None and cached.expires_at and cached.expires_at > now:
            return self._parse(cached.config_value)

        # Cache miss or expired — reload from ai_config
        await self._refresh_key(key)
        result = await self._db.execute(
            select(AIConfigCache).where(AIConfigCache.config_key == key)
        )
        cached = result.scalar_one_or_none()
        if cached is not None:
            return self._parse(cached.config_value)
        return default

    async def _refresh_key(self, key: str) -> None:
        """Load a single key from ai_config into ai_config_cache."""
        result = await self._db.execute(
            select(AIConfig).where(AIConfig.config_key == key)
        )
        config_row = result.scalar_one_or_none()
        if config_row is None:
            return

        expires_at = datetime.utcnow() + timedelta(seconds=settings.config_cache_ttl)

        existing = await self._db.execute(
            select(AIConfigCache).where(AIConfigCache.config_key == key)
        )
        cache_row = existing.scalar_one_or_none()
        if cache_row is None:
            cache_row = AIConfigCache(
                config_key=key,
                config_value=config_row.config_value,
                expires_at=expires_at,
            )
            self._db.add(cache_row)
        else:
            cache_row.config_value = config_row.config_value
            cache_row.expires_at = expires_at

        await self._db.flush()
        logger.info("config_cache_refreshed", key=key)

    async def reload_all(self) -> None:
        """Invalidate entire cache — re-load all keys from ai_config."""
        await self._db.execute(delete(AIConfigCache))
        result = await self._db.execute(select(AIConfig))
        configs = result.scalars().all()
        expires_at = datetime.utcnow() + timedelta(seconds=settings.config_cache_ttl)
        for row in configs:
            self._db.add(
                AIConfigCache(
                    config_key=row.config_key,
                    config_value=row.config_value,
                    expires_at=expires_at,
                )
            )
        await self._db.flush()
        logger.info("config_cache_reloaded_all", count=len(configs))

    @staticmethod
    def _parse(value: Optional[str]) -> Any:
        if value is None:
            return None
        try:
            return json.loads(value)
        except (json.JSONDecodeError, ValueError):
            return value
