"""HITL Command Center endpoints (Module 5)."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Query, status
from sqlalchemy import case, func, select

from chimera.api import (
    advisor,
    applications,
    approvals,
    entities,
    ledger,
    opportunities,
    presence,
    swarm,
    treasury,
    workloads,
)
from chimera.api.deps import ExecSettings, Session, send_task
from chimera.api.schemas import (
    ApprovalRequest,
    ApprovalResponse,
    InboxItem,
    OutputMetrics,
    Portfolio,
    PortfolioItem,
    RecompileResponse,
    SwarmHealth,
    UnifiedInbox,
)
from chimera.core.enums import TaskStatus, WorkloadStatus
from chimera.core.hitl import ApprovalDecision
from chimera.db.models import DisclosureRecord, SwarmConfig, TaskQueue, WorkloadProfile
from chimera.execution_env.approvals import latest_pending_approval
from chimera.execution_env.metrics import output_metrics
from chimera.workers.tasks import EXECUTE_APPROVED_TASK

RECOMPILE_TASK = "chimera.swarm.recompile"

router = APIRouter()
router.include_router(approvals.router)
router.include_router(ledger.router)
router.include_router(applications.router)
router.include_router(opportunities.router)
router.include_router(presence.router)
router.include_router(swarm.router)
router.include_router(workloads.router)
router.include_router(entities.router)
router.include_router(treasury.router)
router.include_router(advisor.router)

_HANDLED = (TaskStatus.APPROVED, TaskStatus.EXECUTED)
_INBOX_SOURCES = ("slack", "email", "teams", "jira")
_DEGRADED_FAILURE_RATIO = 0.2


def _swarm_health(has_swarm: bool, failed: int, total: int) -> SwarmHealth:
    if not has_swarm:
        return "missing"
    if total and failed / total > _DEGRADED_FAILURE_RATIO:
        return "degraded"
    return "healthy"


@router.get("/dashboard/portfolio", response_model=Portfolio, tags=["dashboard"])
async def get_portfolio(session: Session) -> Portfolio:
    """All workloads that are not closed, with Automation ROI and swarm health."""
    task_stats = (
        select(
            TaskQueue.workload_id,
            func.count().label("total"),
            func.count().filter(TaskQueue.status.in_(_HANDLED)).label("handled"),
            func.count().filter(TaskQueue.status == TaskStatus.FAILED).label("failed"),
            func.coalesce(
                func.sum(case((TaskQueue.status.in_(_HANDLED), TaskQueue.human_minutes_spent))),
                0.0,
            ).label("minutes"),
        )
        .group_by(TaskQueue.workload_id)
        .subquery()
    )
    active_swarm = (
        select(SwarmConfig.workload_id).where(SwarmConfig.is_active.is_(True)).distinct().subquery()
    )
    disclosed = select(DisclosureRecord.workload_id).distinct().subquery()
    rows = await session.execute(
        select(
            WorkloadProfile,
            func.coalesce(task_stats.c.total, 0),
            func.coalesce(task_stats.c.handled, 0),
            func.coalesce(task_stats.c.failed, 0),
            func.coalesce(task_stats.c.minutes, 0.0),
            active_swarm.c.workload_id.is_not(None),
            disclosed.c.workload_id.is_not(None),
        )
        .outerjoin(task_stats, task_stats.c.workload_id == WorkloadProfile.id)
        .outerjoin(active_swarm, active_swarm.c.workload_id == WorkloadProfile.id)
        .outerjoin(disclosed, disclosed.c.workload_id == WorkloadProfile.id)
        .where(WorkloadProfile.status.not_in([WorkloadStatus.ENDED, WorkloadStatus.REJECTED]))
        .order_by(WorkloadProfile.employment_type, WorkloadProfile.company)
    )
    items = []
    for workload, total, handled, failed, minutes, has_swarm, has_disclosure in rows.all():
        hours = float(minutes) / 60
        items.append(
            PortfolioItem(
                workload_id=workload.id,
                company=workload.company,
                role=workload.role,
                employment_type=workload.employment_type,
                status=workload.status,
                timezone=workload.timezone,
                automatability_score=workload.automatability_score,
                tasks_handled=handled,
                human_hours=round(hours, 2),
                automation_roi=round(handled / hours, 2) if hours > 0 else None,
                swarm_health=_swarm_health(bool(has_swarm), failed, total),
                disclosure_required=workload.disclosure_required,
                disclosure_missing=workload.disclosure_required and not has_disclosure,
            )
        )
    return Portfolio(workloads=items)


@router.get("/inbox/unified", response_model=UnifiedInbox, tags=["inbox"])
async def get_unified_inbox(
    session: Session,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> UnifiedInbox:
    """Incoming messages from every workload, newest first, tagged by workload."""
    rows = await session.execute(
        select(TaskQueue, WorkloadProfile)
        .join(WorkloadProfile, WorkloadProfile.id == TaskQueue.workload_id)
        .where(TaskQueue.source.in_(_INBOX_SOURCES))
        .order_by(TaskQueue.created_at.desc())
        .limit(limit)
    )
    return UnifiedInbox(
        items=[
            InboxItem(
                task_id=task.id,
                workload_id=workload.id,
                employment_type=workload.employment_type,
                company=workload.company,
                source=task.source or "unknown",
                status=task.status,
                received_at=task.created_at,
                payload=task.input_data,
                confidence_score=task.confidence_score,
            )
            for task, workload in rows.all()
        ]
    )


@router.get("/dashboard/metrics", response_model=OutputMetrics, tags=["dashboard"])
async def get_output_metrics(
    session: Session, workload_id: uuid.UUID | None = None
) -> OutputMetrics:
    """Per engagement and task type: handled, approved, edit and acceptance rates."""
    return OutputMetrics(items=await output_metrics(session, workload_id))


def _edited_text(edited: dict[str, Any]) -> str:
    for key in ("draft", "output", "text"):
        if isinstance(edited.get(key), str):
            return str(edited[key])
    return json.dumps(edited, sort_keys=True)


@router.post("/approve/{task_id}", response_model=ApprovalResponse, tags=["hitl"])
async def approve_task(
    task_id: uuid.UUID, body: ApprovalRequest, session: Session, settings: ExecSettings
) -> ApprovalResponse:
    """Approve a task (backward-compatible).

    When the task has a pending swarm ``Approval``, this goes through the same
    path as ``POST /approvals/{id}/decision`` and resumes the run. Otherwise it
    records the approval and queues delivery in a worker.
    """
    task = await session.get(TaskQueue, task_id, with_for_update=True)
    if task is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "task not found")
    pending = await latest_pending_approval(session, task_id)
    if pending is not None:
        decision = ApprovalDecision(
            action="edit" if body.edited_output is not None else "approve",
            edited_output=_edited_text(body.edited_output) if body.edited_output else None,
            note=body.note,
            minutes_spent=body.review_minutes,
        )
        result = await approvals.decide_and_resume(session, pending.id, decision, settings)
        return ApprovalResponse(
            task_id=task_id, status=result.task_status, approved_at=result.decided_at
        )
    if task.status not in (TaskStatus.AWAITING_APPROVAL, TaskStatus.NEEDS_HUMAN):
        raise HTTPException(status.HTTP_409_CONFLICT, f"task is {task.status.value}")

    if body.edited_output is not None:
        task.output_data = {**(task.output_data or {}), "human_edit": body.edited_output}
    if body.note:
        task.output_data = {**(task.output_data or {}), "review_note": body.note}
    task.human_approved = True
    task.approved_at = datetime.now(UTC)
    task.human_minutes_spent += body.review_minutes
    task.status = TaskStatus.APPROVED
    await session.commit()

    send_task(EXECUTE_APPROVED_TASK, [str(task.id)])
    return ApprovalResponse(task_id=task.id, status=task.status, approved_at=task.approved_at)


@router.post(
    "/swarm/{workload_id}/recompile",
    response_model=RecompileResponse,
    status_code=status.HTTP_202_ACCEPTED,
    tags=["swarm"],
)
async def recompile_swarm(workload_id: uuid.UUID, session: Session) -> RecompileResponse:
    """Ask the Meta-Agent to rebuild this workload's swarm (runs in a worker)."""
    if await session.get(WorkloadProfile, workload_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "workload not found")

    job = send_task(RECOMPILE_TASK, [str(workload_id)])
    return RecompileResponse(workload_id=workload_id, job_id=str(job.id))
