from ai_server.api.analyze import router as analyze_router
from ai_server.api.sentiment import router as sentiment_router
from ai_server.api.summarize import router as summarize_router
from ai_server.api.suggest_tags import router as suggest_tags_router
from ai_server.api.duplicate import router as duplicate_router
from ai_server.api.moderate import router as moderate_router
from ai_server.api.pipeline import router as pipeline_router
from ai_server.api.config import router as config_router

__all__ = [
    "analyze_router",
    "sentiment_router",
    "summarize_router",
    "suggest_tags_router",
    "duplicate_router",
    "moderate_router",
    "pipeline_router",
    "config_router",
]
