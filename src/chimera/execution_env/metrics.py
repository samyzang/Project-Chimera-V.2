"""Output-based productivity metrics per engagement and task type.

* handled: drafts the human reviewed (approved, executed or rejected).
* approved: drafts approved (with or without edits).
* edit_rate: share of approved drafts the human changed materially.
* acceptance_rate: share of handled drafts approved without a material edit.
* median_review_minutes: median human review time over handled drafts.
"""

from __future__ import annotations

import uuid

from pydantic import BaseModel
from sqlalchemy import Float, and_, cast, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from chimera.core.enums import TaskStatus
from chimera.db.models import TaskQueue

_APPROVED = (TaskStatus.APPROVED, TaskStatus.EXECUTED)
_HANDLED = (*_APPROVED, TaskStatus.REJECTED)


class OutputMetric(BaseModel):
    workload_id: uuid.UUID
    task_type: str
    handled: int
    approved: int
    edit_rate: float | None
    acceptance_rate: float | None
    median_review_minutes: float | None


async def output_metrics(
    session: AsyncSession, workload_id: uuid.UUID | None = None
) -> list[OutputMetric]:
    task_type = func.coalesce(TaskQueue.task_type, "default")
    approved = TaskQueue.status.in_(_APPROVED)
    stmt = (
        select(
            TaskQueue.workload_id,
            task_type,
            func.count(),
            func.count().filter(approved),
            func.count().filter(and_(approved, TaskQueue.material_edit.is_(True))),
            func.count().filter(and_(approved, TaskQueue.material_edit.is_not(True))),
            func.percentile_cont(0.5).within_group(cast(TaskQueue.human_minutes_spent, Float)),
        )
        .where(TaskQueue.status.in_(_HANDLED))
        .group_by(TaskQueue.workload_id, task_type)
        .order_by(TaskQueue.workload_id, task_type)
    )
    if workload_id is not None:
        stmt = stmt.where(TaskQueue.workload_id == workload_id)
    out: list[OutputMetric] = []
    for wid, ttype, handled, n_approved, edited, clean, median in (
        await session.execute(stmt)
    ).all():
        out.append(
            OutputMetric(
                workload_id=wid,
                task_type=ttype,
                handled=handled,
                approved=n_approved,
                edit_rate=round(edited / n_approved, 4) if n_approved else None,
                acceptance_rate=round(clean / handled, 4) if handled else None,
                median_review_minutes=round(float(median), 2) if median is not None else None,
            )
        )
    return out
