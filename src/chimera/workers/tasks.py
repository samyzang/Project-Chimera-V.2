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
    """Record approval of a task that no swarm run is waiting on.

    Used by ``POST /approve/{task_id}`` when the task has no pending ``Approval``
    (for example it was never run by a swarm). There is no delivery step to
    resume, so nothing is sent: the task stays APPROVED, not EXECUTED, and the
    user delivers it themselves. Swarm tasks are delivered by the run itself.
    """
    logger.info("task %s approved with no swarm delivery step; nothing sent", task_id)
    return {"task_id": task_id, "status": "approved_not_delivered"}
