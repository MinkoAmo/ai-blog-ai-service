from pydantic_settings import BaseSettings, SettingsConfigDict
from functools import lru_cache


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # Database
    database_url: str = "mysql+aiomysql://user:password@localhost:3306/blog_db"

    # Redis / Celery
    redis_url: str = "redis://localhost:6379/0"

    # Anthropic
    anthropic_api_key: str = ""
    anthropic_model: str = "claude-sonnet-4-6"
    ai_mock_enabled: bool = False
    ai_mock_seed: str = "blogai-mock-v1"
    ai_provider: str = "local"  # local | anthropic | glm
    local_moderation_model_name: str = "unitary/multilingual-toxic-xlm-roberta"

    # GLM via Z.AI Anthropic-compatible endpoint (https://docs.z.ai)
    glm_api_key: str = "32f42c7a3fbf4834b00f72a0fdd12ced.TtRb1uUwLzOXjp8G"
    glm_model: str = "glm-5.1"
    glm_base_url: str = "https://api.z.ai/api/anthropic"

    # Embedding
    embedding_model: str = "paraphrase-multilingual-MiniLM-L12-v2"

    # Server
    ai_server_port: int = 8001
    log_level: str = "INFO"
    log_dir: str = "D:/GP/logs/aimoderation"
    ai_server_timeout_seconds: int = 30
    uvicorn_keepalive_timeout_seconds: int = 30

    # Cache
    config_cache_ttl: int = 60  # seconds

    # Polling intervals
    post_poll_interval_seconds: int = 180
    comment_poll_interval_seconds: int = 120
    celery_task_soft_time_limit_seconds: int = 120
    celery_task_time_limit_seconds: int = 180

    # AI defaults (overridden at runtime via ai_config_cache)
    confidence_threshold_auto: float = 0.9
    duplicate_score_threshold: float = 0.8
    sentiment_min_chars: int = 100
    summary_min_chars: int = 300
    suggest_tags_min_chars: int = 100
    max_retries: int = 3


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
