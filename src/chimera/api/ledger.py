"""System-of-record endpoints: time ledger, compliance panel, disclosures, policy profile."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, status
from sqlalchemy import and_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import aliased

from chimera.api.compliance import build_panel
from chimera.api.deps import ExecSettings, Session, constraint_name
from chimera.api.schemas import (
    CompliancePanel,
    DisclosureCreate,
    DisclosureList,
    DisclosureOut,
    TimeEntryCreate,
    TimeEntryList,
    TimeEntryOut,
    Timesheet,
    WorkloadPolicyOut,
    WorkloadPolicyUpdate,
)
from chimera.core.policy import EngagementPolicy
from chimera.db.models import DisclosureRecord, TimeEntry, WorkloadProfile

router = APIRouter()

OVERLAP_CONSTRAINT = "no_overlapping_billable_time"
HTTP_422 = 422  # Unprocessable Content
FromParam = Annotated[datetime | None, Query(alias="from")]
ToParam = Annotated[datetime | None, Query(alias="to")]


def _hours(entry: TimeEntry) -> float:
    return round((entry.ended_at - entry.started_at).total_seconds() / 3600, 4)


def _entry_out(entry: TimeEntry) -> TimeEntryOut:
    return TimeEntryOut(
        id=entry.id,
        workload_id=entry.workload_id,
        started_at=entry.started_at,
        ended_at=entry.ended_at,
        billable=entry.billable,
        certified=entry.certified,
        description=entry.description,
        hours=_hours(entry),
    )


async def _workload(session: Session, workload_id: uuid.UUID) -> WorkloadProfile:
    workload = await session.get(WorkloadProfile, workload_id)
    if workload is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "workload not found")
    return workload


# --- time ledger --------------------------------------------------------------


@router.post(
    "/time-entries",
    response_model=TimeEntryOut,
    status_code=status.HTTP_201_CREATED,
    tags=["ledger"],
)
async def create_time_entry(body: TimeEntryCreate, session: Session) -> TimeEntryOut:
    """Record time worked. Billable hours can never overlap across engagements."""
    workload = await _workload(session, body.workload_id)
    policy = EngagementPolicy.from_workload(workload)
    if body.billable is False and policy.hours_are_billable:
        raise HTTPException(
            HTTP_422,
            "hours on this engagement are certified to the payer (hourly, T&M or "
            "government-funded) and must be recorded as billable",
        )
    billable = policy.hours_are_billable if body.billable is None else body.billable
    entry = TimeEntry(
        workload_id=workload.id,
        started_at=body.started_at,
        ended_at=body.ended_at,
        billable=billable,
        certified=body.certified,
        description=body.description,
    )
    session.add(entry)
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        name = constraint_name(exc) or ""
        if OVERLAP_CONSTRAINT in name or OVERLAP_CONSTRAINT in str(exc.orig):
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                "this time overlaps billable time already recorded (on this or another "
                "engagement); an hour can be billed to only one payer",
            ) from exc
        raise
    return _entry_out(entry)


@router.get("/time-entries", response_model=TimeEntryList, tags=["ledger"])
async def list_time_entries(
    session: Session,
    from_: FromParam = None,
    to: ToParam = None,
    workload_id: uuid.UUID | None = None,
) -> TimeEntryList:
    """Time entries overlapping ``[from, to)``, across every engagement by default."""
    stmt = select(TimeEntry).order_by(TimeEntry.started_at)
    if from_ is not None:
        stmt = stmt.where(TimeEntry.ended_at > from_)
    if to is not None:
        stmt = stmt.where(TimeEntry.started_at < to)
    if workload_id is not None:
        stmt = stmt.where(TimeEntry.workload_id == workload_id)
    items = [_entry_out(e) for e in await session.scalars(stmt)]
    return TimeEntryList(items=items, total_hours=round(sum(i.hours for i in items), 2))


@router.get("/workloads/{workload_id}/timesheet", response_model=Timesheet, tags=["ledger"])
async def export_timesheet(
    workload_id: uuid.UUID,
    session: Session,
    from_: Annotated[datetime, Query(alias="from")],
    to: Annotated[datetime, Query(alias="to")],
) -> Timesheet:
    """Certified hours for one engagement.

    Refuses (409) when any certified hour overlaps billable time on another engagement.
    """
    if to <= from_:
        raise HTTPException(HTTP_422, "'to' must be after 'from'")
    workload = await _workload(session, workload_id)
    mine = (TimeEntry.workload_id == workload_id, TimeEntry.certified.is_(True))
    in_range = (TimeEntry.ended_at > from_, TimeEntry.started_at < to)
    other = aliased(TimeEntry)
    conflicts = (
        await session.execute(
            select(TimeEntry.id, other.id, other.workload_id)
            .join(
                other,
                and_(
                    other.workload_id != TimeEntry.workload_id,
                    other.billable.is_(True),
                    other.started_at < TimeEntry.ended_at,
                    TimeEntry.started_at < other.ended_at,
                ),
            )
            .where(*mine, *in_range)
        )
    ).all()
    if conflicts:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            {
                "error": "overlapping_certified_hours",
                "detail": "certified hours overlap billable time on another engagement; "
                "fix the ledger before exporting",
                "conflicts": [
                    {"entry_id": str(a), "other_entry_id": str(b), "other_workload_id": str(w)}
                    for a, b, w in conflicts
                ],
            },
        )
    entries = [
        _entry_out(e)
        for e in await session.scalars(
            select(TimeEntry).where(*mine, *in_range).order_by(TimeEntry.started_at)
        )
    ]
    return Timesheet(
        workload_id=workload.id,
        company=workload.company,
        period_from=from_,
        period_to=to,
        entries=entries,
        total_hours=round(sum(e.hours for e in entries), 2),
    )


# --- compliance panel ---------------------------------------------------------


@router.get("/compliance", response_model=CompliancePanel, tags=["compliance"])
async def compliance_panel(session: Session, settings: ExecSettings) -> CompliancePanel:
    """SAM expiry, subcontracting share, 402(g) total, EU working time, unknown AI policies."""
    return await build_panel(session, settings)


# --- disclosures --------------------------------------------------------------


@router.get("/disclosures", response_model=DisclosureList, tags=["compliance"])
async def list_disclosures(
    session: Session, workload_id: uuid.UUID | None = None
) -> DisclosureList:
    stmt = select(DisclosureRecord).order_by(DisclosureRecord.disclosed_at.desc())
    if workload_id is not None:
        stmt = stmt.where(DisclosureRecord.workload_id == workload_id)
    return DisclosureList(
        items=[DisclosureOut.model_validate(d) for d in await session.scalars(stmt)]
    )


@router.post(
    "/disclosures",
    response_model=DisclosureOut,
    status_code=status.HTTP_201_CREATED,
    tags=["compliance"],
)
async def create_disclosure(body: DisclosureCreate, session: Session) -> DisclosureOut:
    await _workload(session, body.workload_id)
    record = DisclosureRecord(**body.model_dump())
    session.add(record)
    await session.commit()
    return DisclosureOut.model_validate(record)


# --- policy profile -----------------------------------------------------------


@router.patch(
    "/workloads/{workload_id}/policy", response_model=WorkloadPolicyOut, tags=["compliance"]
)
async def update_policy(
    workload_id: uuid.UUID, body: WorkloadPolicyUpdate, session: Session
) -> WorkloadPolicyOut:
    """Set the engagement's policy fields. Database constraints still enforce CUI/GovCon rules."""
    workload = await _workload(session, workload_id)
    changes = body.model_dump(exclude_unset=True)
    for field, value in changes.items():
        if value is None:
            raise HTTPException(HTTP_422, f"{field} cannot be null")
        if field == "approved_ai_tools":
            value = sorted({t.strip().lower() for t in value if t.strip()})
        setattr(workload, field, value)
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise HTTPException(
            HTTP_422,
            {
                "error": "policy_constraint",
                "constraint": constraint_name(exc),
                "detail": "the policy violates an engagement rule (e.g. CUI never on a cloud "
                "LLM; GovCon data is FCI or CUI)",
            },
        ) from exc
    return WorkloadPolicyOut.model_validate(workload)
