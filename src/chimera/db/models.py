"""PostgreSQL schema for Project Chimera.

Every workload-scoped table carries ``workload_id`` so queries can always be
filtered to one tenant. Dynamic structures (swarm graphs, tool configs, task
payloads) use JSONB; enumerations are stored as native PostgreSQL enums.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID, ExcludeConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from chimera.core.db import Base, TimestampMixin
from chimera.core.enums import (
    AIUsePolicy,
    ApplicationStatus,
    ApprovalStatus,
    DataClass,
    DisclosureKind,
    EmploymentType,
    OpportunityStatus,
    PayBasis,
    TaskStatus,
    WorkloadStatus,
)


def _pg_enum(enum_cls: type[Any], name: str) -> Enum:
    return Enum(enum_cls, name=name, values_callable=lambda e: [m.value for m in e])


def _uuid_pk() -> Mapped[uuid.UUID]:
    return mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )


class LLCComplianceProfile(TimestampMixin, Base):
    """Verified registration data for the user's LLC (GovCon eligibility source of truth).

    Only credentials recorded here count as verified. The GovCon gate in
    :mod:`chimera.acquisition.compliance` discards any solicitation whose
    requirements are not covered by this record.
    """

    __tablename__ = "llc_compliance_profiles"
    __table_args__ = (
        CheckConstraint("char_length(uei) = 12", name="uei_length"),
        CheckConstraint("char_length(cage_code) = 5", name="cage_code_length"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    entity_name: Mapped[str] = mapped_column(String(255), nullable=False)
    uei: Mapped[str] = mapped_column(String(12), unique=True, nullable=False)
    cage_code: Mapped[str] = mapped_column(String(5), unique=True, nullable=False)
    sam_expiration_date: Mapped[date] = mapped_column(Date, nullable=False)
    naics_codes: Mapped[list[str]] = mapped_column(
        ARRAY(String(6)), nullable=False, server_default="{}"
    )
    active_clearances: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        nullable=False,
        server_default="{}",
        doc="Map of clearance level -> {'verified': bool, 'expires': ISO date, ...}.",
    )
    verified_set_asides: Mapped[list[str]] = mapped_column(
        ARRAY(String(32)), nullable=False, server_default="{}"
    )

    workloads: Mapped[list[WorkloadProfile]] = relationship(back_populates="llc_profile")


class WorkloadProfile(TimestampMixin, Base):
    """One engagement (job, contract or government award) and its operating parameters."""

    __tablename__ = "workload_profiles"
    __table_args__ = (
        CheckConstraint(
            "automatability_score IS NULL OR automatability_score BETWEEN 0 AND 100",
            name="automatability_score_range",
        ),
        CheckConstraint(
            "employment_type <> 'GOVCON' OR llc_profile_id IS NOT NULL",
            name="govcon_requires_llc",
        ),
        CheckConstraint(
            "employment_type <> 'GOVCON' OR data_class <> 'PUBLIC'",
            name="govcon_data_is_fci_or_cui",
        ),
        CheckConstraint(
            "data_class <> 'CUI' OR NOT allow_cloud_llm",
            name="cui_never_on_commercial_llm",
        ),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    company: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[str] = mapped_column(String(255), nullable=False)
    employment_type: Mapped[EmploymentType] = mapped_column(
        _pg_enum(EmploymentType, "employment_type"), nullable=False, index=True
    )
    status: Mapped[WorkloadStatus] = mapped_column(
        _pg_enum(WorkloadStatus, "workload_status"),
        nullable=False,
        default=WorkloadStatus.SOURCED,
        index=True,
    )
    compensation_amount: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    compensation_unit: Mapped[str | None] = mapped_column(
        String(16), doc="'hour', 'year', 'fixed' or 'month'."
    )
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="USD")
    timezone: Mapped[str] = mapped_column(String(64), nullable=False, default="UTC")
    language: Mapped[str] = mapped_column(String(16), nullable=False, default="en")
    automatability_score: Mapped[float | None] = mapped_column(Float)
    core_hours: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        nullable=False,
        server_default="{}",
        doc="Expected availability window, e.g. {'start': '09:00', 'end': '13:00'}.",
    )
    allow_cloud_llm: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        doc="Whether this workload's data may be sent to cloud LLM APIs. Off until the "
        "engagement's confidentiality terms permit it; always off for CUI.",
    )
    source_url: Mapped[str | None] = mapped_column(Text)

    # --- Engagement policy profile (legal guardrails) -----------------------
    data_class: Mapped[DataClass] = mapped_column(
        _pg_enum(DataClass, "data_class"), nullable=False, default=DataClass.PUBLIC
    )
    pay_basis: Mapped[PayBasis] = mapped_column(
        _pg_enum(PayBasis, "pay_basis"), nullable=False, default=PayBasis.SALARIED
    )
    government_funded: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, doc="Paid with public funds (FCA exposure)."
    )
    exclusivity_clause: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, doc="Contract forbids or limits outside work."
    )
    disclosure_required: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, doc="Outside work must be disclosed."
    )
    ai_use_policy: Mapped[AIUsePolicy] = mapped_column(
        _pg_enum(AIUsePolicy, "ai_use_policy"), nullable=False, default=AIUsePolicy.UNKNOWN
    )
    approved_ai_tools: Mapped[list[str]] = mapped_column(
        ARRAY(String(64)), nullable=False, server_default="{}"
    )
    jurisdiction: Mapped[str] = mapped_column(
        String(16), nullable=False, default="US", doc="ISO country, optionally -region (US-CA)."
    )
    expected_weekly_hours: Mapped[float | None] = mapped_column(Float)
    competitors: Mapped[list[str]] = mapped_column(
        ARRAY(String(255)),
        nullable=False,
        server_default="{}",
        doc="Organisations this engagement competes with, for conflict checks.",
    )
    retirement_deferral_ytd: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        nullable=False,
        default=Decimal("0"),
        doc="Elective 401(k)/403(b) deferrals this year through this employer (402(g)).",
    )
    retirement_deferral_year: Mapped[int | None] = mapped_column(
        Integer, doc="Tax year retirement_deferral_ytd belongs to; other years are ignored."
    )
    subcontract_paid_total: Mapped[Decimal | None] = mapped_column(
        Numeric(14, 2), doc="Amount paid under this set-aside contract so far."
    )
    subcontract_paid_to_others: Mapped[Decimal | None] = mapped_column(
        Numeric(14, 2), doc="Part of it paid to firms that are not similarly situated."
    )
    llc_profile_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("llc_compliance_profiles.id", ondelete="RESTRICT")
    )

    llc_profile: Mapped[LLCComplianceProfile | None] = relationship(back_populates="workloads")
    applications: Mapped[list[ApplicationLog]] = relationship(
        back_populates="workload", cascade="all, delete-orphan"
    )
    swarm_configs: Mapped[list[SwarmConfig]] = relationship(
        back_populates="workload", cascade="all, delete-orphan"
    )
    tasks: Mapped[list[TaskQueue]] = relationship(
        back_populates="workload", cascade="all, delete-orphan"
    )
    time_entries: Mapped[list[TimeEntry]] = relationship(
        back_populates="workload", cascade="all, delete-orphan"
    )
    disclosures: Mapped[list[DisclosureRecord]] = relationship(
        back_populates="workload", cascade="all, delete-orphan"
    )


class ApplicationLog(TimestampMixin, Base):
    """Audit trail for one application. A submission must be verified by the user."""

    __tablename__ = "application_logs"
    __table_args__ = (
        CheckConstraint(
            "status <> 'SUBMITTED' OR (user_verified_submission AND submitted_at IS NOT NULL)",
            name="submission_requires_user_verification",
        ),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    workload_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("workload_profiles.id", ondelete="CASCADE"), nullable=False, index=True
    )
    status: Mapped[ApplicationStatus] = mapped_column(
        _pg_enum(ApplicationStatus, "application_status"),
        nullable=False,
        default=ApplicationStatus.DRAFTING,
    )
    ats_portal_url: Mapped[str | None] = mapped_column(Text)
    resume_version: Mapped[str | None] = mapped_column(String(64))
    cover_letter_version: Mapped[str | None] = mapped_column(String(64))
    user_verified_submission: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    notes: Mapped[str | None] = mapped_column(Text)
    draft_content: Mapped[dict[str, Any] | None] = mapped_column(
        JSONB, doc="Resume, cover letter and claims with the vault fact ids behind each."
    )
    regional_format: Mapped[str | None] = mapped_column(String(16))

    workload: Mapped[WorkloadProfile] = relationship(back_populates="applications")


class SwarmConfig(TimestampMixin, Base):
    """A versioned, validated swarm blueprint compiled into a LangGraph for one workload."""

    __tablename__ = "swarm_configs"
    __table_args__ = (UniqueConstraint("workload_id", "version", name="workload_version"),)

    id: Mapped[uuid.UUID] = _uuid_pk()
    workload_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("workload_profiles.id", ondelete="CASCADE"), nullable=False, index=True
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    langgraph_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    template_id: Mapped[str | None] = mapped_column(
        String(64), doc="Vetted template the blueprint came from; NULL for free-form."
    )
    template_version: Mapped[int | None] = mapped_column(Integer)
    blueprint_approved: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        doc="Human approved this blueprint. Free-form blueprints cannot run until then.",
    )
    tools_config: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default="{}")

    workload: Mapped[WorkloadProfile] = relationship(back_populates="swarm_configs")


class TaskQueue(TimestampMixin, Base):
    """One unit of work handled by a workload's swarm and reviewed by the human."""

    __tablename__ = "task_queue"
    __table_args__ = (
        CheckConstraint(
            "confidence_score IS NULL OR confidence_score BETWEEN 0 AND 1",
            name="confidence_score_range",
        ),
        CheckConstraint(
            "status <> 'EXECUTED' OR human_approved",
            name="execution_requires_approval",
        ),
        # One task per inbound message, even when two pollers race.
        Index(
            "uq_task_queue_inbound_item",
            "workload_id",
            "source",
            text("(input_data->>'external_id')"),
            unique=True,
            postgresql_where=text("input_data ? 'external_id'"),
        ),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    workload_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("workload_profiles.id", ondelete="CASCADE"), nullable=False, index=True
    )
    status: Mapped[TaskStatus] = mapped_column(
        _pg_enum(TaskStatus, "task_status"),
        nullable=False,
        default=TaskStatus.PENDING,
        index=True,
    )
    source: Mapped[str | None] = mapped_column(
        String(32), doc="Origin channel: 'slack', 'email', 'jira', 'manual', ..."
    )
    input_data: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    output_data: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    confidence_score: Mapped[float | None] = mapped_column(Float)
    human_approved: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    human_minutes_spent: Mapped[float] = mapped_column(
        Float, nullable=False, default=0.0, doc="Review time, used for Automation ROI."
    )
    task_type: Mapped[str | None] = mapped_column(
        String(64), index=True, doc="Category used for per-type confidence calibration."
    )
    thread_id: Mapped[str | None] = mapped_column(
        String(255), doc="LangGraph thread (checkpoint) this task runs on."
    )
    calibration_features: Mapped[dict[str, Any] | None] = mapped_column(
        JSONB, doc="Signals behind confidence_score (self-report, agreement, verifier...)."
    )
    material_edit: Mapped[bool | None] = mapped_column(
        Boolean, doc="Set at review: did the human materially change the draft?"
    )

    workload: Mapped[WorkloadProfile] = relationship(back_populates="tasks")
    approvals: Mapped[list[Approval]] = relationship(
        back_populates="task", cascade="all, delete-orphan"
    )


class Approval(TimestampMixin, Base):
    """One human decision point: a LangGraph ``interrupt`` awaiting the user."""

    __tablename__ = "approvals"

    id: Mapped[uuid.UUID] = _uuid_pk()
    task_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("task_queue.id", ondelete="CASCADE"), nullable=False, index=True
    )
    thread_id: Mapped[str] = mapped_column(String(255), nullable=False)
    interrupt_id: Mapped[str] = mapped_column(String(255), nullable=False, unique=True)
    node_id: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[ApprovalStatus] = mapped_column(
        _pg_enum(ApprovalStatus, "approval_status"),
        nullable=False,
        default=ApprovalStatus.PENDING,
        index=True,
    )
    payload: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, doc="What the human is shown: draft, recipient, action."
    )
    decision: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    task: Mapped[TaskQueue] = relationship(back_populates="approvals")


class TimeEntry(TimestampMixin, Base):
    """A block of time worked on one engagement.

    Billable entries (hourly, T&M or government-funded engagements) may never
    overlap one another across *any* engagements: PostgreSQL rejects the insert.
    Certifying the same hour to two payers is the conduct behind the wire-fraud
    and False Claims Act cases in the research report.
    """

    __tablename__ = "time_entries"
    __table_args__ = (
        CheckConstraint("ended_at > started_at", name="positive_duration"),
        ExcludeConstraint(
            (text("tstzrange(started_at, ended_at, '[)')"), "&&"),
            name="no_overlapping_billable_time",
            using="gist",
            where=text("billable"),
        ),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    workload_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("workload_profiles.id", ondelete="CASCADE"), nullable=False, index=True
    )
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ended_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    billable: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    certified: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, doc="Reported to the payer on a timesheet."
    )
    description: Mapped[str | None] = mapped_column(Text)

    workload: Mapped[WorkloadProfile] = relationship(back_populates="time_entries")


class DisclosureRecord(TimestampMixin, Base):
    """Evidence that outside work, AI use or a conflict was disclosed."""

    __tablename__ = "disclosure_records"

    id: Mapped[uuid.UUID] = _uuid_pk()
    workload_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("workload_profiles.id", ondelete="CASCADE"), nullable=False, index=True
    )
    kind: Mapped[DisclosureKind] = mapped_column(
        _pg_enum(DisclosureKind, "disclosure_kind"), nullable=False
    )
    disclosed_to: Mapped[str] = mapped_column(String(255), nullable=False)
    disclosed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    acknowledged: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    notes: Mapped[str | None] = mapped_column(Text)

    workload: Mapped[WorkloadProfile] = relationship(back_populates="disclosures")


class Opportunity(TimestampMixin, Base):
    """A sourced job posting or solicitation (Module 1 output)."""

    __tablename__ = "opportunities"
    __table_args__ = (
        UniqueConstraint("source", "external_id", name="source_external_id"),
        CheckConstraint("fit_score IS NULL OR fit_score BETWEEN 0 AND 100", name="fit_score_range"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    source: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    external_id: Mapped[str] = mapped_column(String(255), nullable=False)
    url: Mapped[str | None] = mapped_column(Text)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    organization: Mapped[str | None] = mapped_column(String(255))
    employment_type: Mapped[EmploymentType] = mapped_column(
        _pg_enum(EmploymentType, "employment_type"), nullable=False
    )
    status: Mapped[OpportunityStatus] = mapped_column(
        _pg_enum(OpportunityStatus, "opportunity_status"),
        nullable=False,
        default=OpportunityStatus.NEW,
        index=True,
    )
    language: Mapped[str] = mapped_column(String(16), nullable=False, default="en")
    original_text: Mapped[str] = mapped_column(Text, nullable=False)
    translated_text: Mapped[str | None] = mapped_column(Text)
    location: Mapped[str | None] = mapped_column(String(255))
    posted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    response_deadline: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    naics_code: Mapped[str | None] = mapped_column(String(6))
    set_aside: Mapped[str | None] = mapped_column(String(32))
    fit_score: Mapped[float | None] = mapped_column(Float, index=True)
    score_breakdown: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    compliance_decision: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    discard_reason: Mapped[str | None] = mapped_column(Text)
    manual_review: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=text("false"),
        doc="Needs a human look: CUI quarantine, CMMC flags or unclear requirements.",
    )
    raw: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default="{}")
    workload_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("workload_profiles.id", ondelete="SET NULL"),
        doc="Set when the opportunity is won and becomes a workload.",
    )


class UserActivity(Base):
    """A real activity event reported by the user's own client. Presence derives from these."""

    __tablename__ = "user_activity"

    id: Mapped[uuid.UUID] = _uuid_pk()
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True
    )
    client: Mapped[str] = mapped_column(String(64), nullable=False)
    workload_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("workload_profiles.id", ondelete="CASCADE")
    )
    received_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class LessonCandidate(TimestampMixin, Base):
    """One reviewer correction, kept as evidence for a lesson. A candidate is not memory.

    A correction is split into normalised changes (and the reviewer's note), each
    with a ``lesson_key``. A lesson is retained in Hindsight only once enough
    candidates with the same key come from distinct origin tasks (a task and its
    clarification re-runs count once); ``promoted_at`` records when that happened.
    """

    __tablename__ = "lesson_candidates"
    __table_args__ = (
        # One vote per origin task; its leading columns also index lookups by key.
        UniqueConstraint("workload_id", "lesson_key", "origin_task_id"),
        CheckConstraint("kind IN ('edit', 'note')", name="lesson_kind"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    workload_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("workload_profiles.id", ondelete="CASCADE"), nullable=False
    )
    task_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("task_queue.id", ondelete="CASCADE"), nullable=False, index=True
    )
    origin_task_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        nullable=False,
        doc="The task the inbound item first ran as; independence is counted on this.",
    )
    lesson_key: Mapped[str] = mapped_column(
        String(64), nullable=False, doc="sha256 of the normalised change or note."
    )
    kind: Mapped[str] = mapped_column(String(8), nullable=False)
    removed: Mapped[str] = mapped_column(Text, nullable=False, default="")
    added: Mapped[str] = mapped_column(Text, nullable=False, default="")
    task_type: Mapped[str | None] = mapped_column(String(64))
    promoted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
