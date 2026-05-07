"""
Celery application init + Beat schedule.
"""
from celery import Celery
from celery.schedules import crontab

from ai_server.config import get_settings

settings = get_settings()

celery_app = Celery(
    "ai_server",
    broker=settings.redis_url,
    backend=settings.redis_url,
    include=[
        "ai_server.tasks.post_pipeline",
        "ai_server.tasks.moderate_posts",
        "ai_server.tasks.moderate_comments",
        "ai_server.tasks.cleanup",
    ],
)

celery_app.conf.update(
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    timezone="UTC",
    enable_utc=True,
    task_acks_late=True,
    worker_prefetch_multiplier=1,
    task_track_started=True,
    task_soft_time_limit=settings.celery_task_soft_time_limit_seconds,
    task_time_limit=settings.celery_task_time_limit_seconds,
)

celery_app.conf.beat_schedule = {
    "poll-pending-posts": {
        "task": "ai_server.tasks.moderate_posts.poll_pending_posts",
        "schedule": settings.post_poll_interval_seconds,
    },
    "poll-pending-comments": {
        "task": "ai_server.tasks.moderate_comments.poll_pending_comments",
        "schedule": settings.comment_poll_interval_seconds,
    },
    "cleanup-expired-jobs": {
        "task": "ai_server.tasks.cleanup.expire_old_jobs",
        "schedule": crontab(minute=0, hour="*/6"),  # every 6 hours
    },
    "refresh-embeddings": {
        "task": "ai_server.tasks.cleanup.refresh_stale_embeddings",
        "schedule": crontab(minute=0, hour=2),  # daily at 02:00 UTC
    },
}
