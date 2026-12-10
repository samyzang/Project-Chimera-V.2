"""Module 2 endpoints. Drafting is queued; submission is only ever recorded, never performed."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select

from chimera.api.deps import Session, send_task
from chimera.application.drafter import mark_submitted_by_user
from chimera.application.errors import SubmissionNotConfirmedError
from chimera.core.enums import ApplicationStatus
from chimera.db.models import ApplicationLog, Opportunity, WorkloadProfile

DRAFT_TASK = "chimera.application.draft_application"

router = APIRouter(prefix="/applications", tags=["applications"])


class DraftRequest(BaseModel):
    workload_id: uuid.UUID
    opportunity_id: uuid.UUID


class DraftQueued(BaseModel):
    workload_id: uuid.UUID
    opportunity_id: uuid.UUID
    queued: bool = True


class SubmissionConfirmation(BaseModel):
    confirmed: bool


class SubmissionRecorded(BaseModel):
    application_id: uuid.UUID
    status: ApplicationStatus


class ApplicationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    workload_id: uuid.UUID
    status: ApplicationStatus
    ats_portal_url: str | None
    regional_format: str | None
    user_verified_submission: bool
    submitted_at: datetime | None
    notes: str | None
    created_at: datetime
    has_draft: bool


class ApplicationDetail(ApplicationOut):
    draft_content: dict[str, Any] | None


def _out(log: ApplicationLog) -> dict[str, Any]:
    return {
        **{name: getattr(log, name) for name in ApplicationOut.model_fields if name != "has_draft"},
        "has_draft": log.draft_content is not None,
    }


@router.get("", response_model=list[ApplicationOut])
async def list_applications(
    session: Session,
    workload_id: uuid.UUID | None = None,
    status_: Annotated[ApplicationStatus | None, Query(alias="status")] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> list[ApplicationOut]:
    """Applications, newest first. Drafts are read with GET /applications/{id}."""
    stmt = select(ApplicationLog).order_by(ApplicationLog.created_at.desc()).limit(limit)
    if workload_id is not None:
        stmt = stmt.where(ApplicationLog.workload_id == workload_id)
    if status_ is not None:
        stmt = stmt.where(ApplicationLog.status == status_)
    return [ApplicationOut(**_out(log)) for log in (await session.scalars(stmt)).all()]


@router.get("/{application_id}", response_model=ApplicationDetail)
async def get_application(application_id: uuid.UUID, session: Session) -> ApplicationDetail:
    """One application with its draft, for the user to review before submitting it themselves."""
    log = await session.get(ApplicationLog, application_id)
    if log is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "application not found")
    return ApplicationDetail(**_out(log), draft_content=log.draft_content)


@router.post("/draft", status_code=status.HTTP_202_ACCEPTED, response_model=DraftQueued)
async def queue_draft(body: DraftRequest, session: Session) -> DraftQueued:
    """Queue a vault-grounded resume and cover letter draft for the user to review."""
    if await session.get(WorkloadProfile, body.workload_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "workload not found")
    if await session.get(Opportunity, body.opportunity_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "opportunity not found")
    send_task(DRAFT_TASK, [str(body.workload_id), str(body.opportunity_id)])
    return DraftQueued(workload_id=body.workload_id, opportunity_id=body.opportunity_id)


@router.post("/{application_id}/submitted", response_model=SubmissionRecorded)
async def record_user_submission(
    application_id: uuid.UUID, body: SubmissionConfirmation, session: Session
) -> SubmissionRecorded:
    """Record that the user submitted the application themselves on the employer's site."""
    try:
        log = await mark_submitted_by_user(session, application_id, confirmed=body.confirmed)
    except SubmissionNotConfirmedError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    await session.commit()
    return SubmissionRecorded(application_id=log.id, status=log.status)
