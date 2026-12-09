"""The one call other modules make into Module 6: queue entity planning by task name.

Used when an opportunity is shortlisted (scored above the fit threshold) and
when one is converted to a workload. It never raises: a broker outage must not
stop sourcing or the API; the plan can also be viewed on demand
(``GET /entities/plan/{opportunity_id}``).
"""

from __future__ import annotations

import logging
import uuid

from chimera.workers.celery_app import celery_app

logger = logging.getLogger(__name__)

PLAN_TASK = "chimera.entities.plan_for_opportunity"


def queue_entity_plan(
    source: str | None = None,
    external_id: str | None = None,
    *,
    opportunity_id: uuid.UUID | None = None,
) -> None:
    """Queue ``chimera.entities.plan_for_opportunity`` for one opportunity."""
    kwargs: dict[str, str] = {}
    if opportunity_id is not None:
        kwargs["opportunity_id"] = str(opportunity_id)
    elif source and external_id:
        kwargs = {"source": source, "external_id": external_id}
    else:
        return
    try:
        celery_app.send_task(PLAN_TASK, kwargs=kwargs)
    except Exception as exc:  # the broker is optional here; log and carry on
        logger.warning("could not queue %s for %s: %s", PLAN_TASK, kwargs, exc)
