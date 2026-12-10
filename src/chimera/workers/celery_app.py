"""Celery application (Redis broker and result backend)."""

from __future__ import annotations

from celery import Celery
from celery.schedules import crontab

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
        "chimera.entities.jobs",
        "chimera.treasury.jobs",
        "chimera.advisor.jobs",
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
    beat_schedule={
        "sweep-stale-approvals": {
            "task": "chimera.execution.sweep_stale_approvals",
            "schedule": crontab(minute="*/15"),
        },
        "nightly-sourcing": {
            "task": "chimera.acquisition.run_sourcing",
            "schedule": crontab(hour=5, minute=17),
        },
        "poll-interceptors": {
            "task": "chimera.execution.poll_all_interceptors",
            "schedule": 120.0,
        },
        # Module 6: entities and treasury.
        "poll-entity-orders": {
            "task": "chimera.entities.poll_orders",
            "schedule": crontab(minute="7,37"),
        },
        "sweep-entity-deadlines": {
            "task": "chimera.entities.sweep_deadlines",
            "schedule": crontab(hour=6, minute=23),
        },
        "poll-banks": {
            "task": "chimera.treasury.poll_banks",
            "schedule": crontab(minute="*/15"),
        },
        "reconcile-transfers": {
            "task": "chimera.treasury.reconcile",
            "schedule": crontab(hour=6, minute=47),
        },
        # Module 7: the Advisor. Each topic has its own cadence; this queues the due ones
        # (nothing while CHIMERA_ADVISOR_ENABLED is off, and never past the daily caps).
        "schedule-advisor-topics": {
            "task": "chimera.advisor.schedule_due_topics",
            "schedule": crontab(minute=41),
        },
    },
)
