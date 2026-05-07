"""
FastAPI application factory.
"""
from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path

import structlog
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from ai_server.api import (
    analyze_router,
    config_router,
    duplicate_router,
    moderate_router,
    pipeline_router,
    sentiment_router,
    suggest_tags_router,
    summarize_router,
)
from ai_server.config import get_settings

logger = structlog.get_logger(__name__)
settings = get_settings()

def configure_file_logging() -> None:
    log_dir = Path(settings.log_dir)
    log_dir.mkdir(parents=True, exist_ok=True)

    log_level = getattr(logging, settings.log_level.upper(), logging.INFO)
    formatter = logging.Formatter(
        "%(asctime)s [%(levelname)s] %(name)s - %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    root_logger = logging.getLogger()
    root_logger.setLevel(log_level)

    existing_paths = {
        getattr(handler, "baseFilename", "")
        for handler in root_logger.handlers
        if hasattr(handler, "baseFilename")
    }

    app_log_file = str((log_dir / "ai-server.log").resolve())
    err_log_file = str((log_dir / "ai-server-error.log").resolve())

    if app_log_file not in existing_paths:
        app_handler = RotatingFileHandler(
            app_log_file,
            maxBytes=10 * 1024 * 1024,
            backupCount=5,
            encoding="utf-8",
        )
        app_handler.setLevel(log_level)
        app_handler.setFormatter(formatter)
        root_logger.addHandler(app_handler)

    if err_log_file not in existing_paths:
        err_handler = RotatingFileHandler(
            err_log_file,
            maxBytes=10 * 1024 * 1024,
            backupCount=5,
            encoding="utf-8",
        )
        err_handler.setLevel(logging.ERROR)
        err_handler.setFormatter(formatter)
        root_logger.addHandler(err_handler)


def create_app() -> FastAPI:
    configure_file_logging()
    # Configure structlog
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso"),
            structlog.processors.JSONRenderer(),
        ]
    )

    app = FastAPI(
        title="AI Moderation Server",
        version="1.0.0",
        description="AI-powered content moderation and analysis API",
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["*"],
        allow_headers=["*"],
    )

    prefix = "/ai"
    app.include_router(analyze_router, prefix=prefix, tags=["analyze"])
    app.include_router(sentiment_router, prefix=prefix, tags=["sentiment"])
    app.include_router(summarize_router, prefix=prefix, tags=["summarize"])
    app.include_router(suggest_tags_router, prefix=prefix, tags=["suggest_tags"])
    app.include_router(duplicate_router, prefix=prefix, tags=["duplicate"])
    app.include_router(moderate_router, prefix=prefix, tags=["moderation"])
    app.include_router(pipeline_router, prefix=prefix, tags=["pipeline"])
    app.include_router(config_router, prefix=prefix, tags=["config"])

    @app.get("/health")
    async def health() -> dict:
        return {"status": "ok"}

    logger.info("app_created", port=settings.ai_server_port)
    return app


app = create_app()

if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "ai_server.main:app",
        host="0.0.0.0",
        port=settings.ai_server_port,
        reload=False,
        timeout_keep_alive=settings.uvicorn_keepalive_timeout_seconds,
        timeout_graceful_shutdown=settings.ai_server_timeout_seconds,
    )
