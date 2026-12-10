"""Module 1 endpoints: browse sourced opportunities and trigger a sourcing run."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select

from chimera.api.deps import Session, send_task
from chimera.core.enums import EmploymentType, OpportunityStatus
from chimera.db.models import Opportunity

RUN_SOURCING_TASK = "chimera.acquisition.run_sourcing"

router = APIRouter(tags=["opportunities"])


class OpportunityOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    source: str
    url: str | None
    title: str
    organization: str | None
    employment_type: EmploymentType
    status: OpportunityStatus
    language: str
    location: str | None
    response_deadline: datetime | None
    fit_score: float | None
    score_breakdown: dict[str, Any] | None
    compliance_decision: dict[str, Any] | None
    discard_reason: str | None
    manual_review: bool


class OpportunityStatusUpdate(BaseModel):
    status: OpportunityStatus


class SourcingQueued(BaseModel):
    queued: bool = True


@router.get("/opportunities", response_model=list[OpportunityOut])
async def list_opportunities(
    session: Session,
    status_filter: Annotated[OpportunityStatus | None, Query(alias="status")] = None,
    employment_type: EmploymentType | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> list[Opportunity]:
    """Sourced opportunities, best fit first. Discarded items keep their reason."""
    query = select(Opportunity)
    if status_filter is not None:
        query = query.where(Opportunity.status == status_filter)
    if employment_type is not None:
        query = query.where(Opportunity.employment_type == employment_type)
    query = query.order_by(Opportunity.fit_score.desc().nulls_last()).limit(limit)
    return list((await session.scalars(query)).all())


@router.patch("/opportunities/{opportunity_id}", response_model=OpportunityOut)
async def update_opportunity_status(
    opportunity_id: uuid.UUID, body: OpportunityStatusUpdate, session: Session
) -> Opportunity:
    """Let the user shortlist, discard or mark an opportunity as being applied to."""
    opportunity = await session.get(Opportunity, opportunity_id)
    if opportunity is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "opportunity not found")
    opportunity.status = body.status
    await session.commit()
    return opportunity


@router.post("/sourcing/run", status_code=status.HTTP_202_ACCEPTED, response_model=SourcingQueued)
async def run_sourcing() -> SourcingQueued:
    """Queue a pull from every configured, permitted source."""
    send_task(RUN_SOURCING_TASK, [])
    return SourcingQueued()
