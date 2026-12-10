"""Response and request models for the HITL Command Center API."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

from chimera.core.enums import (
    AIUsePolicy,
    ApprovalStatus,
    DataClass,
    DisclosureKind,
    EmploymentType,
    PayBasis,
    TaskStatus,
    WorkloadStatus,
)
from chimera.execution_env.metrics import OutputMetric

SwarmHealth = Literal["healthy", "degraded", "missing"]


class PortfolioItem(BaseModel):
    workload_id: uuid.UUID
    company: str
    role: str
    employment_type: EmploymentType
    status: WorkloadStatus
    timezone: str
    automatability_score: float | None
    tasks_handled: int = Field(description="Tasks approved or executed.")
    human_hours: float = Field(description="Human review time spent on those tasks.")
    automation_roi: float | None = Field(
        description="Tasks handled per human hour; null until review time is recorded."
    )
    swarm_health: SwarmHealth
    disclosure_required: bool = False
    disclosure_missing: bool = Field(
        default=False, description="Disclosure is required and none is on record."
    )


class Portfolio(BaseModel):
    workloads: list[PortfolioItem]


class InboxItem(BaseModel):
    task_id: uuid.UUID
    workload_id: uuid.UUID
    employment_type: EmploymentType
    company: str
    source: str
    status: TaskStatus
    received_at: datetime
    payload: dict[str, Any]
    confidence_score: float | None


class UnifiedInbox(BaseModel):
    items: list[InboxItem]


class ApprovalRequest(BaseModel):
    edited_output: dict[str, Any] | None = Field(
        default=None, description="The human's edited version, if they changed the draft."
    )
    review_minutes: float = Field(default=0.0, ge=0, description="Time spent reviewing.")
    note: str | None = None


class ApprovalResponse(BaseModel):
    task_id: uuid.UUID
    status: TaskStatus
    approved_at: datetime


class RecompileResponse(BaseModel):
    workload_id: uuid.UUID
    job_id: str
    status: Literal["queued"] = "queued"


# --- approvals ----------------------------------------------------------------


class ApprovalItem(BaseModel):
    approval_id: uuid.UUID
    task_id: uuid.UUID
    workload_id: uuid.UUID
    company: str
    node_id: str
    status: ApprovalStatus
    draft: str | None
    recipient: str | None
    action: str | None
    confidence: float | None
    needs_human: bool
    reason: str | None
    swarm_flagged: bool = Field(
        default=False,
        description="The swarm itself raised the flag (a hard flag the review gate never clears).",
    )
    swarm_reason: str | None = None
    created_at: datetime
    expires_at: datetime | None
    purpose: Literal["review", "clarification"] = Field(
        default="review",
        description="clarification: ``draft`` is the swarm's question; answer it with /answer.",
    )


class ApprovalList(BaseModel):
    items: list[ApprovalItem]


class DecisionResponse(BaseModel):
    approval_id: uuid.UUID
    task_id: uuid.UUID
    status: ApprovalStatus
    task_status: TaskStatus
    decided_at: datetime
    material_edit: bool | None
    resume_queued: bool


class AnswerRequest(BaseModel):
    """The human's answer to a swarm's clarification question."""

    answer: str = Field(min_length=1, max_length=8000)
    answered_by: str = Field(
        default="owner",
        min_length=1,
        max_length=120,
        description="Who answered, for the audit trail (the bearer token authenticates the call).",
    )
    minutes_spent: float = Field(default=0.0, ge=0)


class AnswerResponse(BaseModel):
    approval_id: uuid.UUID
    task_id: uuid.UUID
    status: ApprovalStatus
    task_status: TaskStatus
    rerun_task_id: uuid.UUID
    answered_at: datetime
    rerun_queued: bool


# --- time ledger --------------------------------------------------------------


class TimeEntryCreate(BaseModel):
    workload_id: uuid.UUID
    started_at: AwareDatetime
    ended_at: AwareDatetime
    billable: bool | None = Field(
        default=None, description="Defaults from the engagement's policy (hourly, T&M, gov)."
    )
    certified: bool = False
    description: str | None = None

    @model_validator(mode="after")
    def _positive(self) -> TimeEntryCreate:
        if self.ended_at <= self.started_at:
            raise ValueError("ended_at must be after started_at")
        return self


class TimeEntryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    workload_id: uuid.UUID
    started_at: datetime
    ended_at: datetime
    billable: bool
    certified: bool
    description: str | None
    hours: float


class TimeEntryList(BaseModel):
    items: list[TimeEntryOut]
    total_hours: float


class Timesheet(BaseModel):
    workload_id: uuid.UUID
    company: str
    period_from: datetime
    period_to: datetime
    entries: list[TimeEntryOut]
    total_hours: float


# --- compliance panel ---------------------------------------------------------

ComplianceLevel = Literal["ok", "alert", "over_limit", "unknown"]


class SamRegistration(BaseModel):
    llc_profile_id: uuid.UUID
    entity_name: str
    uei: str
    sam_expiration_date: date
    days_left: int
    alert: bool


class Subcontracting(BaseModel):
    workload_id: uuid.UUID
    company: str
    paid_total: float | None
    paid_to_others: float | None
    percent: float | None
    alert_percent: float = 40.0
    limit_percent: float = 50.0
    level: ComplianceLevel


class DeferralSummary(BaseModel):
    year: int
    total_ytd: float
    limit: float | None
    remaining: float | None
    level: ComplianceLevel
    note: str


class EUWorkingTime(BaseModel):
    eu_workload_ids: list[uuid.UUID]
    reference_weeks: int
    average_weekly_hours: float
    limit_hours: float = 48.0
    warning: bool


class UnknownAIPolicy(BaseModel):
    workload_id: uuid.UUID
    company: str
    role: str


class CompliancePanel(BaseModel):
    as_of: date
    sam_registrations: list[SamRegistration]
    subcontracting: list[Subcontracting]
    retirement_deferrals: DeferralSummary
    eu_working_time: EUWorkingTime
    unknown_ai_policy: list[UnknownAIPolicy]


# --- disclosures --------------------------------------------------------------


class DisclosureCreate(BaseModel):
    workload_id: uuid.UUID
    kind: DisclosureKind
    disclosed_to: str = Field(min_length=1, max_length=255)
    disclosed_at: AwareDatetime
    acknowledged: bool = False
    notes: str | None = None


class DisclosureOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    workload_id: uuid.UUID
    kind: DisclosureKind
    disclosed_to: str
    disclosed_at: datetime
    acknowledged: bool
    notes: str | None


class DisclosureList(BaseModel):
    items: list[DisclosureOut]


# --- policy profile -----------------------------------------------------------


class WorkloadPolicyUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    data_class: DataClass | None = None
    pay_basis: PayBasis | None = None
    government_funded: bool | None = None
    exclusivity_clause: bool | None = None
    disclosure_required: bool | None = None
    ai_use_policy: AIUsePolicy | None = None
    approved_ai_tools: list[str] | None = Field(default=None, max_length=64)
    allow_cloud_llm: bool | None = None
    jurisdiction: str | None = Field(default=None, pattern=r"^[A-Z]{2}(-[A-Z0-9]{1,3})?$")


class WorkloadPolicyOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    employment_type: EmploymentType
    data_class: DataClass
    pay_basis: PayBasis
    government_funded: bool
    exclusivity_clause: bool
    disclosure_required: bool
    ai_use_policy: AIUsePolicy
    approved_ai_tools: list[str]
    allow_cloud_llm: bool
    jurisdiction: str


# --- output metrics -----------------------------------------------------------


class OutputMetrics(BaseModel):
    items: list[OutputMetric]
