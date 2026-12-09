"""Engagements and the LLC profile: the records everything else hangs off.

A new engagement starts with its AI-use policy UNKNOWN, so no model sees its
data until the user sets the policy (``PATCH /workloads/{id}/policy``).
LLC credentials count only when the user marks them ``verified``; the GovCon
gate ignores anything else.
"""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal
from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from chimera.acquisition.compliance import SAM_STATUS_KEY, CredentialRecord, SamEntityStatus
from chimera.api.deps import Session, constraint_name
from chimera.core.enums import (
    AIUsePolicy,
    DataClass,
    EmploymentType,
    OpportunityStatus,
    PayBasis,
    WorkloadStatus,
)
from chimera.db.models import LLCComplianceProfile, Opportunity, WorkloadProfile
from chimera.entities.hooks import queue_entity_plan

router = APIRouter(tags=["workloads"])
HTTP_422 = status.HTTP_422_UNPROCESSABLE_CONTENT


class WorkloadCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    company: str = Field(min_length=1, max_length=255)
    role: str = Field(min_length=1, max_length=255)
    employment_type: EmploymentType
    status: WorkloadStatus = WorkloadStatus.SOURCED
    opportunity_id: uuid.UUID | None = Field(
        default=None, description="The sourced opportunity this engagement came from."
    )
    llc_profile_id: uuid.UUID | None = None
    compensation_amount: Decimal | None = None
    compensation_unit: str | None = Field(default=None, pattern="^(hour|year|fixed|month)$")
    currency: str = Field(default="USD", min_length=3, max_length=3)
    timezone: str = "UTC"
    language: str = "en"
    core_hours: dict[str, Any] = Field(default_factory=dict)
    expected_weekly_hours: float | None = Field(default=None, ge=0, le=168)
    competitors: list[str] = Field(default_factory=list)
    source_url: str | None = None
    # Policy profile. ai_use_policy defaults to UNKNOWN: nothing reaches a model yet.
    data_class: DataClass | None = None
    pay_basis: PayBasis = PayBasis.SALARIED
    government_funded: bool = False
    exclusivity_clause: bool = False
    disclosure_required: bool = False
    ai_use_policy: AIUsePolicy = AIUsePolicy.UNKNOWN
    approved_ai_tools: list[str] = Field(default_factory=list)
    allow_cloud_llm: bool = False
    jurisdiction: str = Field(default="US", pattern=r"^[A-Z]{2}(-[A-Z0-9]{1,3})?$")


class WorkloadUpdate(BaseModel):
    """Operating details. Policy fields change only through the policy endpoint."""

    model_config = ConfigDict(extra="forbid")

    status: WorkloadStatus | None = None
    timezone: str | None = None
    core_hours: dict[str, Any] | None = None
    expected_weekly_hours: float | None = Field(default=None, ge=0, le=168)
    competitors: list[str] | None = None
    compensation_amount: Decimal | None = None
    retirement_deferral_ytd: Decimal | None = Field(default=None, ge=0)
    retirement_deferral_year: int | None = Field(default=None, ge=2000, le=2100)
    subcontract_paid_total: Decimal | None = Field(default=None, ge=0)
    subcontract_paid_to_others: Decimal | None = Field(default=None, ge=0)


class WorkloadOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    company: str
    role: str
    employment_type: EmploymentType
    status: WorkloadStatus
    timezone: str
    data_class: DataClass
    pay_basis: PayBasis
    ai_use_policy: AIUsePolicy
    allow_cloud_llm: bool
    disclosure_required: bool
    llc_profile_id: uuid.UUID | None
    government_funded: bool
    exclusivity_clause: bool
    approved_ai_tools: list[str]
    jurisdiction: str
    core_hours: dict[str, Any]
    expected_weekly_hours: float | None
    competitors: list[str]
    compensation_amount: Decimal | None
    compensation_unit: str | None
    currency: str
    retirement_deferral_ytd: Decimal
    retirement_deferral_year: int | None
    subcontract_paid_total: Decimal | None
    subcontract_paid_to_others: Decimal | None


class LLCProfileIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    entity_name: str = Field(min_length=1, max_length=255)
    uei: str = Field(pattern=r"^[A-Z0-9]{12}$")
    cage_code: str = Field(pattern=r"^[A-Z0-9]{5}$")
    sam_expiration_date: date
    naics_codes: list[str] = Field(default_factory=list)
    verified_set_asides: list[str] = Field(
        default_factory=list, description="Only certifications you hold and can document."
    )
    credentials: dict[str, CredentialRecord] = Field(
        default_factory=dict,
        description="Clearances and certifications, e.g. FCL_SECRET, SPRS, CMMC_L2_SELF. "
        "Each counts only with verified=true.",
    )
    sam_status: SamEntityStatus | None = Field(
        default=None, description="Result of your latest SAM registration/exclusion check."
    )


class LLCProfileOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    entity_name: str
    uei: str
    cage_code: str
    sam_expiration_date: date
    naics_codes: list[str]
    verified_set_asides: list[str]
    active_clearances: dict[str, Any]


def _integrity(exc: IntegrityError) -> HTTPException:
    return HTTPException(HTTP_422, {"error": "constraint", "constraint": constraint_name(exc)})


@router.get("/workloads", response_model=list[WorkloadOut])
async def list_workloads(
    session: Session,
    status_filter: Annotated[WorkloadStatus | None, Query(alias="status")] = None,
) -> list[WorkloadProfile]:
    query = select(WorkloadProfile).order_by(WorkloadProfile.company)
    if status_filter is not None:
        query = query.where(WorkloadProfile.status == status_filter)
    return list((await session.scalars(query)).all())


@router.get("/workloads/{workload_id}", response_model=WorkloadOut)
async def get_workload(workload_id: uuid.UUID, session: Session) -> WorkloadProfile:
    workload = await session.get(WorkloadProfile, workload_id)
    if workload is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "workload not found")
    return workload


@router.post("/workloads", response_model=WorkloadOut, status_code=status.HTTP_201_CREATED)
async def create_workload(body: WorkloadCreate, session: Session) -> WorkloadProfile:
    """Add an engagement. GovCon engagements need the LLC profile and default to FCI data."""
    fields = body.model_dump(exclude={"opportunity_id", "data_class"})
    fields["approved_ai_tools"] = sorted({t.strip().lower() for t in body.approved_ai_tools})
    data_class = body.data_class or (
        DataClass.FCI if body.employment_type is EmploymentType.GOVCON else DataClass.PUBLIC
    )
    opportunity = None
    if body.opportunity_id is not None:
        opportunity = await session.get(Opportunity, body.opportunity_id, with_for_update=True)
        if opportunity is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "opportunity not found")
        fields["source_url"] = fields["source_url"] or opportunity.url
    workload = WorkloadProfile(**fields, data_class=data_class)
    session.add(workload)
    try:
        await session.flush()
        if opportunity is not None:
            opportunity.workload_id = workload.id
            opportunity.status = OpportunityStatus.CONVERTED
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise _integrity(exc) from exc
    if opportunity is not None:
        queue_entity_plan(opportunity_id=opportunity.id)
    return workload


@router.patch("/workloads/{workload_id}", response_model=WorkloadOut)
async def update_workload(
    workload_id: uuid.UUID, body: WorkloadUpdate, session: Session
) -> WorkloadProfile:
    workload = await session.get(WorkloadProfile, workload_id)
    if workload is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "workload not found")
    for field, value in body.model_dump(exclude_unset=True).items():
        if value is None and field in ("status", "timezone", "core_hours", "competitors"):
            raise HTTPException(HTTP_422, f"{field} cannot be null")
        setattr(workload, field, value)
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise _integrity(exc) from exc
    return workload


def _clearances(body: LLCProfileIn) -> dict[str, Any]:
    stored: dict[str, Any] = {k: v.model_dump(mode="json") for k, v in body.credentials.items()}
    if body.sam_status is not None:
        stored[SAM_STATUS_KEY] = body.sam_status.model_dump(mode="json")
    return stored


@router.get("/llc-profiles", response_model=list[LLCProfileOut])
async def list_llc_profiles(session: Session) -> list[LLCComplianceProfile]:
    return list((await session.scalars(select(LLCComplianceProfile))).all())


@router.post("/llc-profiles", response_model=LLCProfileOut, status_code=status.HTTP_201_CREATED)
async def create_llc_profile(body: LLCProfileIn, session: Session) -> LLCComplianceProfile:
    profile = LLCComplianceProfile(
        **body.model_dump(exclude={"credentials", "sam_status"}),
        active_clearances=_clearances(body),
    )
    session.add(profile)
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise _integrity(exc) from exc
    return profile


@router.put("/llc-profiles/{profile_id}", response_model=LLCProfileOut)
async def replace_llc_profile(
    profile_id: uuid.UUID, body: LLCProfileIn, session: Session
) -> LLCComplianceProfile:
    """Replace the profile, e.g. after renewing SAM or earning a certification."""
    profile = await session.get(LLCComplianceProfile, profile_id)
    if profile is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "LLC profile not found")
    for field, value in body.model_dump(exclude={"credentials", "sam_status"}).items():
        setattr(profile, field, value)
    profile.active_clearances = _clearances(body)
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise _integrity(exc) from exc
    return profile
