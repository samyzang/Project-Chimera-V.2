"""Module 2 endpoints. Drafting is queued; submission is only ever recorded, never performed."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel

from chimera.api.deps import Session, send_task
from chimera.application.drafter import mark_submitted_by_user
from chimera.application.errors import SubmissionNotConfirmedError
from chimera.core.enums import ApplicationStatus
from chimera.db.models import Opportunity, WorkloadProfile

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
