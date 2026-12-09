"""Celery application (Redis broker and result backend)."""

from __future__ import annotations

from celery import Celery

from chimera.core.config import get_settings

_settings = get_settings()

celery_app = Celery(
    "chimera",
    broker=_settings.redis_url,
    backend=_settings.redis_url,
    include=[
        "chimera.workers.tasks",
        "chimera.acquisition.jobs",
        "chimera.application.jobs",
        "chimera.swarm_architect.jobs",
        "chimera.execution_env.jobs",
    ],
)
celery_app.conf.update(
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    timezone="UTC",
    task_routes={
        "chimera.swarm.*": {"queue": "swarm"},
        "chimera.execution.*": {"queue": "execution"},
        "chimera.acquisition.*": {"queue": "acquisition"},
        "chimera.application.*": {"queue": "acquisition"},
    },
)
