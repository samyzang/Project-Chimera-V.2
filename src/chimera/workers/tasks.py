"""Background jobs shared across modules.

Module jobs live next to their modules (``chimera.<module>.jobs``); the API
queues them by Celery task name with ``celery_app.send_task``.
"""

from __future__ import annotations

import logging

from chimera.workers.celery_app import celery_app

logger = logging.getLogger(__name__)

EXECUTE_APPROVED_TASK = "chimera.execution.execute_approved"


@celery_app.task(name=EXECUTE_APPROVED_TASK)  # type: ignore[untyped-decorator]
def execute_approved_task(task_id: str) -> dict[str, str]:
    """Deliver a human-approved task that has no swarm approval to resume.

    Used by the legacy ``POST /approve/{task_id}`` path. Tasks approved through
    an ``Approval`` row are delivered by the swarm run when it resumes.
    """
    logger.info("execution requested for approved task %s", task_id)
    return {"task_id": task_id, "status": "not_implemented"}
