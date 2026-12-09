"""Recording human decisions on approvals, and sweeping stale ones.

The caller commits and then queues ``RESUME_TASK`` (see :mod:`chimera.core.hitl`).
"""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from chimera.core.enums import ApprovalStatus, TaskStatus
from chimera.core.errors import ChimeraError
from chimera.core.hitl import ApprovalDecision
from chimera.core.policy import EngagementPolicy
from chimera.db.models import Approval, TaskQueue, WorkloadProfile
from chimera.execution_env.presence import apply_disclosure_label
from chimera.execution_env.review_gate import is_material_edit
from chimera.execution_env.settings import ExecutionSettings

logger = logging.getLogger(__name__)

_STATUS_FOR_ACTION = {
    "approve": ApprovalStatus.APPROVED,
    "edit": ApprovalStatus.EDITED,
    "reject": ApprovalStatus.REJECTED,
}
_OPEN_TASK = (
    TaskStatus.PENDING,
    TaskStatus.RUNNING,
    TaskStatus.AWAITING_APPROVAL,
    TaskStatus.NEEDS_HUMAN,
)


class ApprovalNotFoundError(ChimeraError):
    """No approval with that id."""


class ApprovalConflictError(ChimeraError):
    """The approval is no longer pending."""


class InvalidDecisionError(ChimeraError):
    """The decision is not usable (e.g. an edit without text)."""


async def record_decision(
    session: AsyncSession,
    approval_id: uuid.UUID,
    decision: ApprovalDecision,
    settings: ExecutionSettings,
    *,
    now: datetime | None = None,
) -> tuple[Approval, TaskQueue]:
    """Lock the approval and its task, and store the human's decision.

    When the approved text is an outbound message (the payload names a
    recipient) and the engagement requires AI disclosure, the stored decision
    carries the labelled text as its ``edited_output``, so the resumed graph
    sends exactly that. ``Approval.status`` keeps the human's own action.
    """
    now = now or datetime.now(UTC)
    approval = await session.get(Approval, approval_id, with_for_update=True)
    if approval is None:
        raise ApprovalNotFoundError(f"approval {approval_id} not found")
    if approval.status is not ApprovalStatus.PENDING:
        raise ApprovalConflictError(f"approval is {approval.status.value}")
    if decision.action == "edit" and not (decision.edited_output or "").strip():
        raise InvalidDecisionError("an edit needs edited_output")
    task = await session.get(TaskQueue, approval.task_id, with_for_update=True)
    if task is None:  # pragma: no cover - FK cascade makes this impossible
        raise ApprovalNotFoundError(f"task {approval.task_id} not found")
    workload = await session.get(WorkloadProfile, task.workload_id)
    if workload is None:  # pragma: no cover - FK cascade makes this impossible
        raise ApprovalNotFoundError(f"workload {task.workload_id} not found")

    draft = str(approval.payload.get("draft") or "")
    stored = decision
    output = dict(task.output_data or {})
    if decision.action == "reject":
        task.human_approved = False
        task.material_edit = None
        task.status = TaskStatus.REJECTED
    else:
        final = decision.edited_output if decision.action == "edit" else draft
        assert final is not None
        if approval.payload.get("recipient"):
            policy = EngagementPolicy.from_workload(workload)
            labelled = apply_disclosure_label(final, policy, settings)
            if labelled != final:
                stored = decision.model_copy(update={"action": "edit", "edited_output": labelled})
        task.human_approved = True
        task.approved_at = now
        task.status = TaskStatus.APPROVED
        task.material_edit = decision.action == "edit" and is_material_edit(
            draft, final, settings.material_edit_min_similarity
        )
        if decision.action == "edit":
            output["human_edit"] = decision.edited_output
    if decision.note:
        output["review_note"] = decision.note
    task.output_data = output
    task.human_minutes_spent += decision.minutes_spent

    approval.decision = stored.model_dump(mode="json")
    approval.status = _STATUS_FOR_ACTION[decision.action]
    approval.decided_at = now
    await session.flush()
    return approval, task


async def latest_pending_approval(session: AsyncSession, task_id: uuid.UUID) -> Approval | None:
    return await session.scalar(
        select(Approval)
        .where(Approval.task_id == task_id, Approval.status == ApprovalStatus.PENDING)
        .order_by(Approval.created_at.desc())
        .limit(1)
    )


async def sweep_stale_approvals(
    session: AsyncSession, settings: ExecutionSettings, *, now: datetime | None = None
) -> list[uuid.UUID]:
    """Expire PENDING approvals past ``expires_at`` (or past the TTL when unset) and escalate.

    Escalation flags the task NEEDS_HUMAN with an ``escalation`` note so it is
    at the top of the reviewer's queue, and logs a warning. Expired approvals
    are never resumed. The caller commits.
    """
    now = now or datetime.now(UTC)
    ttl = timedelta(hours=settings.approval_ttl_hours)
    deadline = func.coalesce(Approval.expires_at, Approval.created_at + ttl)
    stale = (
        await session.scalars(
            select(Approval)
            .where(Approval.status == ApprovalStatus.PENDING, deadline < now)
            .with_for_update(skip_locked=True)
        )
    ).all()
    expired: list[uuid.UUID] = []
    for approval in stale:
        approval.status = ApprovalStatus.EXPIRED
        task = await session.get(TaskQueue, approval.task_id, with_for_update=True)
        if task is not None and task.status in _OPEN_TASK:
            task.status = TaskStatus.NEEDS_HUMAN
            task.output_data = {
                **(task.output_data or {}),
                "escalation": {
                    "reason": "approval expired without a decision",
                    "approval_id": str(approval.id),
                    "at": now.isoformat(),
                },
            }
        logger.warning("approval %s expired; task %s escalated", approval.id, approval.task_id)
        expired.append(approval.id)
    await session.flush()
    return expired
