"""Recording human decisions and clarification answers on approvals, and sweeping stale ones.

The caller commits and then queues ``RESUME_TASK`` for a decision, or ``START_TASK`` for
the re-run an answer creates (see :mod:`chimera.core.hitl`).
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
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

CLARIFICATION = "clarification"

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


@dataclass(frozen=True)
class AnswerRecord:
    """The outcome of answering a swarm's clarification question."""

    approval: Approval
    task: TaskQueue
    rerun: TaskQueue
    answered_at: datetime


async def record_answer(
    session: AsyncSession,
    approval_id: uuid.UUID,
    *,
    answer: str,
    answered_by: str,
    settings: ExecutionSettings,
    minutes_spent: float = 0.0,
    now: datetime | None = None,
) -> AnswerRecord:
    """Answer a pending clarification and create the task that re-runs with the answer.

    The question's approval is closed (APPROVED, with the answer as its note).
    The paused task ends REJECTED, keeping an audit record of the question, the
    answer, who answered and when, and the id of the re-run. The re-run is a new
    PENDING task with the same inbound input (so the same fixed reply target),
    plus every answered question so far under ``clarifications``. It is a fresh
    run: its draft starts NEEDS_HUMAN and goes through the review gate again.
    The caller commits and then queues ``START_TASK`` for ``rerun``.

    Raises:
        ApprovalNotFoundError: no such approval.
        ApprovalConflictError: the approval is no longer pending.
        InvalidDecisionError: not a clarification, an empty answer, or too many rounds.
    """
    now = now or datetime.now(UTC)
    text = answer.strip()
    approval = await session.get(Approval, approval_id, with_for_update=True)
    if approval is None:
        raise ApprovalNotFoundError(f"approval {approval_id} not found")
    if approval.status is not ApprovalStatus.PENDING:
        raise ApprovalConflictError(f"approval is {approval.status.value}")
    if approval.payload.get("purpose") != CLARIFICATION:
        raise InvalidDecisionError(
            "this approval reviews a draft, not a question; decide it with /decision"
        )
    if not text:
        raise InvalidDecisionError("an answer needs text")
    task = await session.get(TaskQueue, approval.task_id, with_for_update=True)
    if task is None:  # pragma: no cover - FK cascade makes this impossible
        raise ApprovalNotFoundError(f"task {approval.task_id} not found")
    inbound = dict(task.input_data or {})
    prior = list(inbound.get("clarifications") or [])
    if len(prior) >= settings.clarification_max_rounds:
        raise InvalidDecisionError(
            f"this item was already re-run after {len(prior)} answered questions "
            f"(limit {settings.clarification_max_rounds}); reject it or handle it yourself"
        )

    record = {
        "approval_id": str(approval.id),
        "task_id": str(task.id),
        "node_id": approval.node_id,
        "question": str(approval.payload.get("draft") or ""),
        "answer": text,
        "answered_by": answered_by,
        "answered_at": now.isoformat(),
    }
    # The re-run is a new task, not a new inbound item: the original keeps the
    # external id (one task per inbound message), the re-run keeps a pointer to it.
    rerun_input = {k: v for k, v in inbound.items() if k != "external_id"}
    if "external_id" in inbound:
        rerun_input["origin_external_id"] = inbound["external_id"]
    rerun_input |= {
        "origin_task_id": str(inbound.get("origin_task_id") or task.id),
        "rerun_of": str(task.id),
        "clarifications": [*prior, record],
    }
    rerun = TaskQueue(
        workload_id=task.workload_id,
        source=task.source,
        task_type=task.task_type,
        status=TaskStatus.PENDING,
        input_data=rerun_input,
    )
    session.add(rerun)
    await session.flush()

    decision = ApprovalDecision(action="approve", note=text, minutes_spent=minutes_spent)
    approval.decision = decision.model_dump(mode="json") | {
        "answered_by": answered_by,
        "rerun_task_id": str(rerun.id),
    }
    approval.status = ApprovalStatus.APPROVED
    approval.decided_at = now
    task.status = TaskStatus.REJECTED
    task.human_approved = False
    task.material_edit = None
    task.human_minutes_spent += minutes_spent
    task.output_data = {
        **(task.output_data or {}),
        "clarification": record | {"rerun_task_id": str(rerun.id)},
    }
    await session.flush()
    return AnswerRecord(approval=approval, task=task, rerun=rerun, answered_at=now)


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
