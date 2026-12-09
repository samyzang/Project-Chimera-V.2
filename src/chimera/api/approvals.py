"""Approval endpoints: the reviewer's queue and the decision that resumes a swarm run."""

from __future__ import annotations

import logging
import uuid
from typing import Annotated

from fastapi import APIRouter, Query
from sqlalchemy import select

from chimera.api.deps import ExecSettings, Session, send_task
from chimera.api.schemas import (
    AnswerRequest,
    AnswerResponse,
    ApprovalItem,
    ApprovalList,
    DecisionResponse,
)
from chimera.core.enums import ApprovalStatus
from chimera.core.hitl import RESUME_TASK, START_TASK, ApprovalDecision
from chimera.db.models import Approval, TaskQueue, WorkloadProfile
from chimera.execution_env.approvals import CLARIFICATION, record_answer, record_decision

logger = logging.getLogger(__name__)
router = APIRouter(tags=["hitl"])


def _opt_str(value: object) -> str | None:
    return None if value is None else str(value)


@router.get("/approvals", response_model=ApprovalList)
async def list_approvals(
    session: Session,
    status_: Annotated[ApprovalStatus, Query(alias="status")] = ApprovalStatus.PENDING,
    workload_id: uuid.UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> ApprovalList:
    """Approvals in one state (PENDING by default), flagged ones first, oldest first."""
    stmt = (
        select(Approval, TaskQueue.workload_id, WorkloadProfile.company)
        .join(TaskQueue, TaskQueue.id == Approval.task_id)
        .join(WorkloadProfile, WorkloadProfile.id == TaskQueue.workload_id)
        .where(Approval.status == status_)
        .order_by(Approval.created_at)
        .limit(limit)
    )
    if workload_id is not None:
        stmt = stmt.where(TaskQueue.workload_id == workload_id)
    items: list[ApprovalItem] = []
    for approval, wid, company in (await session.execute(stmt)).all():
        p = approval.payload
        confidence = p.get("confidence")
        swarm_flagged = bool(p.get("graph_needs_human", False))
        items.append(
            ApprovalItem(
                approval_id=approval.id,
                task_id=approval.task_id,
                workload_id=wid,
                company=company,
                node_id=approval.node_id,
                status=approval.status,
                draft=_opt_str(p.get("draft")),
                recipient=_opt_str(p.get("recipient")),
                action=_opt_str(p.get("action")),
                confidence=float(confidence) if confidence is not None else None,
                needs_human=bool(p.get("needs_human", True)),
                reason=_opt_str(p.get("reason")),
                swarm_flagged=swarm_flagged,
                swarm_reason=_opt_str(p.get("graph_reason")) if swarm_flagged else None,
                created_at=approval.created_at,
                expires_at=approval.expires_at,
                purpose="clarification" if p.get("purpose") == CLARIFICATION else "review",
            )
        )
    items.sort(key=lambda i: not i.needs_human)
    return ApprovalList(items=items)


async def decide_and_resume(
    session: Session, approval_id: uuid.UUID, decision: ApprovalDecision, settings: ExecSettings
) -> DecisionResponse:
    """Record a decision, commit, then queue the swarm resume."""
    approval, task = await record_decision(session, approval_id, decision, settings)
    await session.commit()
    queued = True
    try:
        send_task(RESUME_TASK, [str(approval.id)])
    except Exception:
        logger.exception("could not queue resume for approval %s", approval.id)
        queued = False
    assert approval.decided_at is not None
    return DecisionResponse(
        approval_id=approval.id,
        task_id=task.id,
        status=approval.status,
        task_status=task.status,
        decided_at=approval.decided_at,
        material_edit=task.material_edit,
        resume_queued=queued,
    )


@router.post("/approvals/{approval_id}/decision", response_model=DecisionResponse)
async def decide(
    approval_id: uuid.UUID, body: ApprovalDecision, session: Session, settings: ExecSettings
) -> DecisionResponse:
    """Approve, edit or reject a pending approval; the swarm run resumes in a worker."""
    return await decide_and_resume(session, approval_id, body, settings)


@router.post("/approvals/{approval_id}/answer", response_model=AnswerResponse)
async def answer(
    approval_id: uuid.UUID, body: AnswerRequest, session: Session, settings: ExecSettings
) -> AnswerResponse:
    """Answer the swarm's clarification question; the task re-runs with the answer.

    The re-run is a new task whose draft starts NEEDS_HUMAN and goes through the
    review gate again. The question, the answer, who answered and when are kept
    on the original task and in the re-run's input.
    """
    result = await record_answer(
        session,
        approval_id,
        answer=body.answer,
        answered_by=body.answered_by,
        settings=settings,
        minutes_spent=body.minutes_spent,
    )
    await session.commit()
    queued = True
    try:
        send_task(START_TASK, [str(result.rerun.id)])
    except Exception:
        logger.exception("could not queue the re-run %s", result.rerun.id)
        queued = False
    return AnswerResponse(
        approval_id=result.approval.id,
        task_id=result.task.id,
        status=result.approval.status,
        task_status=result.task.status,
        rerun_task_id=result.rerun.id,
        answered_at=result.answered_at,
        rerun_queued=queued,
    )
