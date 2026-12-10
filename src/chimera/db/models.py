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


# =============================================================================
# Module 6: legal entities and treasury
#
# The affiliation register (every entity the user owns, formed by Chimera or
# not), proposed entity actions awaiting the human, compliance deadlines, bank
# accounts, payees mirrored from the bank, standing transfer rules, transfers
# and the bank transactions they are reconciled against. Money is
# Numeric(14, 2) and Decimal, never float. The enum imports live here, not at
# the top of the file, so this section merges cleanly.
# =============================================================================

from chimera.entities.enums import (  # noqa: E402
    BusinessReason,
    DeadlineKind,
    EntityActionKind,
    EntityActionStatus,
    EntityOrigin,
    EntityStatus,
    EntityType,
    TaxClassification,
)
from chimera.treasury.enums import (  # noqa: E402
    AccountPurpose,
    BankProviderKind,
    PaymentRail,
    TransferCharacter,
    TransferOrigin,
    TransferRuleKind,
    TransferRuleStatus,
    TransferStatus,
)


def _money() -> Numeric[Decimal]:
    return Numeric(14, 2)


class LegalEntity(TimestampMixin, Base):
    """One legal entity in the user's affiliation register (13 CFR 121.103).

    Includes entities the user already owned (origin EXTERNAL). Size figures,
    EIN verification and the register review are set only by the human.
    """

    __tablename__ = "legal_entities"
    __table_args__ = (
        CheckConstraint(
            "origin <> 'CHIMERA' OR business_reason IS NOT NULL",
            name="chimera_entity_needs_business_reason",
        ),
        CheckConstraint("ein IS NULL OR ein ~ '^[0-9]{2}-[0-9]{7}$'", name="ein_format"),
        CheckConstraint(
            "ein_verified_at IS NULL OR (ein IS NOT NULL AND ein_verified_by IS NOT NULL)",
            name="ein_verification_needs_ein_and_human",
        ),
        CheckConstraint(
            "size_verified_at IS NULL OR (annual_receipts IS NOT NULL "
            "AND employee_count IS NOT NULL AND size_figures_as_of IS NOT NULL "
            "AND size_verified_by IS NOT NULL)",
            name="size_verification_needs_figures",
        ),
        CheckConstraint(
            "annual_receipts IS NULL OR annual_receipts >= 0", name="receipts_non_negative"
        ),
        CheckConstraint(
            "employee_count IS NULL OR employee_count >= 0", name="employees_non_negative"
        ),
        CheckConstraint("char_length(formation_state) = 2", name="formation_state_code"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    legal_name: Mapped[str] = mapped_column(String(255), nullable=False)
    entity_type: Mapped[EntityType] = mapped_column(
        _pg_enum(EntityType, "legal_entity_type"), nullable=False, default=EntityType.LLC
    )
    tax_classification: Mapped[TaxClassification] = mapped_column(
        _pg_enum(TaxClassification, "tax_classification"),
        nullable=False,
        default=TaxClassification.DISREGARDED,
    )
    formation_state: Mapped[str] = mapped_column(String(2), nullable=False)
    foreign_qualified_states: Mapped[list[str]] = mapped_column(
        ARRAY(String(2)), nullable=False, server_default="{}"
    )
    dba_names: Mapped[list[str]] = mapped_column(
        ARRAY(String(255)), nullable=False, server_default="{}"
    )
    status: Mapped[EntityStatus] = mapped_column(
        _pg_enum(EntityStatus, "legal_entity_status"),
        nullable=False,
        default=EntityStatus.PROPOSED,
        index=True,
    )
    origin: Mapped[EntityOrigin] = mapped_column(
        _pg_enum(EntityOrigin, "entity_origin"), nullable=False
    )
    business_reason: Mapped[BusinessReason | None] = mapped_column(
        _pg_enum(BusinessReason, "entity_business_reason")
    )
    reason_text: Mapped[str | None] = mapped_column(Text)
    govcon_intended: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, doc="Will bid on government work (needs SAM)."
    )
    opportunity_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("opportunities.id", ondelete="SET NULL"),
        doc="Opportunity whose plan proposed this entity.",
    )
    ein: Mapped[str | None] = mapped_column(String(10))
    ein_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ein_verified_by: Mapped[str | None] = mapped_column(String(255))
    provider: Mapped[str | None] = mapped_column(String(32), doc="Formation provider used.")
    provider_order_id: Mapped[str | None] = mapped_column(String(255))
    formed_on: Mapped[date | None] = mapped_column(Date)
    annual_receipts: Mapped[Decimal | None] = mapped_column(_money())
    employee_count: Mapped[int | None] = mapped_column(Integer)
    size_figures_as_of: Mapped[date | None] = mapped_column(Date)
    size_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    size_verified_by: Mapped[str | None] = mapped_column(String(255))
    llc_profile_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("llc_compliance_profiles.id", ondelete="SET NULL"),
        doc="Verified SAM data, entered by the human through /llc-profiles.",
    )
    register_reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    register_reviewed_by: Mapped[str | None] = mapped_column(String(255))


class EntityAction(TimestampMixin, Base):
    """A prepared entity action awaiting (or past) the human's approval.

    ``human_steps`` is a checklist of ``{id, text, done_at, done_by}``; only the
    confirm endpoint marks a step done. Nothing is submitted before approval.
    """

    __tablename__ = "entity_actions"
    __table_args__ = (
        CheckConstraint(
            "status NOT IN ('APPROVED', 'SUBMITTED', 'WAITING_ON_HUMAN_STEP', 'COMPLETED') "
            "OR (approved_at IS NOT NULL AND approved_by IS NOT NULL)",
            name="submission_requires_approval",
        ),
        CheckConstraint("(kind = 'EIN') = (ein_day IS NOT NULL)", name="ein_day_only_for_ein"),
        # The IRS online tool allows one EIN per responsible party per day.
        Index(
            "uq_entity_actions_one_ein_per_day",
            "ein_day",
            unique=True,
            postgresql_where=text("ein_day IS NOT NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    entity_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("legal_entities.id", ondelete="CASCADE"), nullable=False, index=True
    )
    opportunity_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("opportunities.id", ondelete="SET NULL")
    )
    kind: Mapped[EntityActionKind] = mapped_column(
        _pg_enum(EntityActionKind, "entity_action_kind"), nullable=False
    )
    status: Mapped[EntityActionStatus] = mapped_column(
        _pg_enum(EntityActionStatus, "entity_action_status"),
        nullable=False,
        default=EntityActionStatus.PROPOSED,
        index=True,
    )
    payload: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default="{}", doc="Prepared documents and filing data."
    )
    cost_estimate: Mapped[Decimal | None] = mapped_column(_money())
    annual_cost: Mapped[Decimal | None] = mapped_column(
        _money(), doc="Yearly carrying cost this action adds."
    )
    human_steps: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, server_default="[]"
    )
    approved_by: Mapped[str | None] = mapped_column(String(255))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    rejected_by: Mapped[str | None] = mapped_column(String(255))
    provider: Mapped[str | None] = mapped_column(String(32))
    provider_ref: Mapped[str | None] = mapped_column(String(255))
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error: Mapped[str | None] = mapped_column(Text)
    ein_day: Mapped[date | None] = mapped_column(
        Date, doc="US Eastern calendar day of an EIN action; unique across EIN actions."
    )


class ComplianceDeadline(TimestampMixin, Base):
    """A filing or renewal an entity owes. An overdue one blocks bids from that entity."""

    __tablename__ = "compliance_deadlines"
    __table_args__ = (
        UniqueConstraint(
            "entity_id", "kind", "jurisdiction", "due_date", name="entity_kind_place_due"
        ),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    entity_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("legal_entities.id", ondelete="CASCADE"), nullable=False, index=True
    )
    kind: Mapped[DeadlineKind] = mapped_column(
        _pg_enum(DeadlineKind, "compliance_deadline_kind"), nullable=False
    )
    jurisdiction: Mapped[str] = mapped_column(
        String(8), nullable=False, doc="Two-letter state code, 'US' (IRS) or 'SAM'."
    )
    due_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    done_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    done_by: Mapped[str | None] = mapped_column(String(255))
    description: Mapped[str | None] = mapped_column(Text)
    source: Mapped[str] = mapped_column(Text, nullable=False, doc="Citation for the rule.")


class IntercompanyAgreement(TimestampMixin, Base):
    """A signed intercompany agreement, recorded by the human on one entity's side.

    A transfer between two entities needs an active record on *both* sides.
    """

    __tablename__ = "intercompany_agreements"
    __table_args__ = (
        UniqueConstraint("entity_id", "counterparty_entity_id", name="entity_counterparty"),
        CheckConstraint("entity_id <> counterparty_entity_id", name="two_distinct_entities"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    entity_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("legal_entities.id", ondelete="CASCADE"), nullable=False, index=True
    )
    counterparty_entity_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("legal_entities.id", ondelete="CASCADE"), nullable=False
    )
    signed_on: Mapped[date] = mapped_column(Date, nullable=False)
    recorded_by: Mapped[str] = mapped_column(String(255), nullable=False)
    expires_on: Mapped[date | None] = mapped_column(Date)
    document_ref: Mapped[str | None] = mapped_column(Text)


class BankAccount(TimestampMixin, Base):
    """One of an entity's own bank accounts. ``token_env`` names an env var, never a token."""

    __tablename__ = "bank_accounts"
    __table_args__ = (
        UniqueConstraint("entity_id", "purpose", name="entity_purpose"),
        UniqueConstraint("provider", "external_account_id", name="provider_external_account"),
        CheckConstraint(
            "provider <> 'MERCURY' OR (token_env IS NOT NULL AND external_account_id IS NOT NULL)",
            name="mercury_needs_token_env_and_account",
        ),
        CheckConstraint(
            "token_env IS NULL OR token_env ~ '^[A-Z][A-Z0-9_]{1,127}$'", name="token_env_is_name"
        ),
        CheckConstraint(
            "(verified_at IS NULL) = (verified_by IS NULL)", name="verification_by_human"
        ),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    entity_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("legal_entities.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    provider: Mapped[BankProviderKind] = mapped_column(
        _pg_enum(BankProviderKind, "bank_provider"), nullable=False
    )
    external_account_id: Mapped[str | None] = mapped_column(String(255))
    purpose: Mapped[AccountPurpose] = mapped_column(
        _pg_enum(AccountPurpose, "bank_account_purpose"), nullable=False
    )
    last4: Mapped[str | None] = mapped_column(String(4))
    token_env: Mapped[str | None] = mapped_column(String(128))
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    verified_by: Mapped[str | None] = mapped_column(String(255))


class Payee(TimestampMixin, Base):
    """A recipient the human created in the bank's own app. Chimera never creates or edits one.

    Only a fingerprint of the bank details is kept, to detect changes (which
    restart the cooling-off period); account numbers are never stored.
    """

    __tablename__ = "payees"
    __table_args__ = (
        UniqueConstraint("entity_id", "provider_recipient_id", name="entity_recipient"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    entity_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("legal_entities.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    provider_recipient_id: Mapped[str] = mapped_column(String(255), nullable=False)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    details_changed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    details_fingerprint: Mapped[str | None] = mapped_column(String(64))
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    linked_account_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("bank_accounts.id", ondelete="SET NULL"),
        doc="Set by the human when this payee is an account of another of the user's entities.",
    )
    linked_by: Mapped[str | None] = mapped_column(String(255))


class TransferRule(TimestampMixin, Base):
    """A standing rule between two accounts of one entity, approved once by the human."""

    __tablename__ = "transfer_rules"
    __table_args__ = (
        CheckConstraint("from_account_id <> to_account_id", name="distinct_accounts"),
        CheckConstraint("per_transfer_cap > 0 AND monthly_cap > 0", name="positive_caps"),
        CheckConstraint(
            "status <> 'ACTIVE' OR (approved_at IS NOT NULL AND approved_by IS NOT NULL)",
            name="active_requires_approval",
        ),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    entity_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("legal_entities.id", ondelete="CASCADE"), nullable=False, index=True
    )
    from_account_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("bank_accounts.id", ondelete="RESTRICT"), nullable=False
    )
    to_account_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("bank_accounts.id", ondelete="RESTRICT"), nullable=False
    )
    kind: Mapped[TransferRuleKind] = mapped_column(
        _pg_enum(TransferRuleKind, "transfer_rule_kind"), nullable=False
    )
    parameters: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default="{}")
    per_transfer_cap: Mapped[Decimal] = mapped_column(_money(), nullable=False)
    monthly_cap: Mapped[Decimal] = mapped_column(_money(), nullable=False)
    status: Mapped[TransferRuleStatus] = mapped_column(
        _pg_enum(TransferRuleStatus, "transfer_rule_status"),
        nullable=False,
        default=TransferRuleStatus.PROPOSED,
    )
    description: Mapped[str | None] = mapped_column(Text)
    approved_by: Mapped[str | None] = mapped_column(String(255))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Transfer(TimestampMixin, Base):
    """One movement of money. Executed only from an APPROVED row, once, by a worker."""

    __tablename__ = "transfers"
    __table_args__ = (
        CheckConstraint("amount > 0", name="positive_amount"),
        CheckConstraint(
            "(to_account_id IS NULL) <> (payee_id IS NULL)", name="exactly_one_destination"
        ),
        CheckConstraint(
            "status NOT IN ('SENT', 'SETTLED') OR approved_at IS NOT NULL "
            "OR (rule_id IS NOT NULL AND within_rule_limits)",
            name="sending_requires_approval_or_rule",
        ),
        CheckConstraint("origin <> 'RULE' OR rule_id IS NOT NULL", name="rule_origin_has_rule"),
        CheckConstraint(
            "NOT within_rule_limits OR (rule_id IS NOT NULL AND character = 'OWN_ACCOUNT' "
            "AND rail = 'INTERNAL' AND to_account_id IS NOT NULL)",
            name="autonomy_only_own_account",
        ),
        CheckConstraint(
            "(approved_at IS NULL) = (approved_by IS NULL)", name="approval_by_named_human"
        ),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    entity_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("legal_entities.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    from_account_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("bank_accounts.id", ondelete="RESTRICT"), nullable=False
    )
    to_account_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("bank_accounts.id", ondelete="RESTRICT")
    )
    payee_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("payees.id", ondelete="RESTRICT"))
    amount: Mapped[Decimal] = mapped_column(_money(), nullable=False)
    status: Mapped[TransferStatus] = mapped_column(
        _pg_enum(TransferStatus, "transfer_status"),
        nullable=False,
        default=TransferStatus.PROPOSED,
        index=True,
    )
    origin: Mapped[TransferOrigin] = mapped_column(
        _pg_enum(TransferOrigin, "transfer_origin"), nullable=False
    )
    character: Mapped[TransferCharacter] = mapped_column(
        _pg_enum(TransferCharacter, "transfer_character"), nullable=False
    )
    rail: Mapped[PaymentRail] = mapped_column(_pg_enum(PaymentRail, "payment_rail"), nullable=False)
    rule_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("transfer_rules.id", ondelete="RESTRICT")
    )
    within_rule_limits: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        doc="Created by an ACTIVE rule and inside all its limits, so it may run unattended.",
    )
    source_transaction_id: Mapped[str | None] = mapped_column(String(255))
    idempotency_key: Mapped[str] = mapped_column(String(255), nullable=False, unique=True)
    requested_by: Mapped[str | None] = mapped_column(String(255))
    approved_by: Mapped[str | None] = mapped_column(String(255))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    rejected_by: Mapped[str | None] = mapped_column(String(255))
    external_id: Mapped[str | None] = mapped_column(String(255))
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    settled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reason: Mapped[str | None] = mapped_column(Text)
    error: Mapped[str | None] = mapped_column(Text)


class BankTransactionRecord(TimestampMixin, Base):
    """A transaction seen in an entity's bank account (polling now, a webhook later).

    Rules run only on settled deposits recorded here, so every autonomous amount
    traces back to bank data. Anything Chimera did not expect is flagged.
    """

    __tablename__ = "bank_transactions"
    __table_args__ = (
        UniqueConstraint("bank_account_id", "external_id", name="account_external_id"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    bank_account_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("bank_accounts.id", ondelete="CASCADE"), nullable=False, index=True
    )
    entity_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("legal_entities.id", ondelete="CASCADE"), nullable=False, index=True
    )
    external_id: Mapped[str] = mapped_column(String(255), nullable=False)
    amount: Mapped[Decimal] = mapped_column(_money(), nullable=False, doc="Negative = outgoing.")
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    kind: Mapped[str | None] = mapped_column(String(64))
    counterparty_id: Mapped[str | None] = mapped_column(String(255))
    counterparty_name: Mapped[str | None] = mapped_column(String(255))
    posted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    settled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    rules_applied_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    transfer_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("transfers.id", ondelete="SET NULL")
    )
    flagged: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, index=True)
    flag_reason: Mapped[str | None] = mapped_column(Text)


# =============================================================================
# Module 7: the Advisor
#
# Standing research topics, research runs with their usage and stop reason,
# deduplicated findings, proposals with the human decision on each, and advisor
# chat threads. None of these tables references a workload, entity or money
# table: the advisor's data is public research, and the advisor reads nothing
# else. Enum imports live here so this section merges cleanly.
# =============================================================================

from chimera.advisor.enums import (  # noqa: E402
    Effort,
    FindingKind,
    MessageRole,
    ProposalOrigin,
    ProposalStatus,
    Risk,
    RunStatus,
    RunTrigger,
    TopicKind,
)


class AdvisorTopic(TimestampMixin, Base):
    """A standing research brief. Seeded with defaults, editable through the API."""

    __tablename__ = "advisor_topics"
    __table_args__ = (
        CheckConstraint(
            "cadence_hours IS NULL OR cadence_hours >= 1", name="cadence_at_least_hourly"
        ),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    slug: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    kind: Mapped[TopicKind] = mapped_column(
        _pg_enum(TopicKind, "advisor_topic_kind"), nullable=False
    )
    description: Mapped[str] = mapped_column(Text, nullable=False)
    cadence_hours: Mapped[int | None] = mapped_column(
        Integer, doc="Hours between scheduled runs; NULL runs only on demand."
    )
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    next_due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    created_by: Mapped[str] = mapped_column(String(255), nullable=False, default="seed")


class AdvisorRun(TimestampMixin, Base):
    """One research agent run on one topic, with its usage and why it stopped."""

    __tablename__ = "advisor_runs"
    __table_args__ = (
        CheckConstraint(
            "status NOT IN ('COMPLETED', 'STOPPED', 'FAILED') OR "
            "(finished_at IS NOT NULL AND stop_reason IS NOT NULL)",
            name="finished_run_records_why",
        ),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    topic_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("advisor_topics.id", ondelete="CASCADE"), nullable=False, index=True
    )
    status: Mapped[RunStatus] = mapped_column(
        _pg_enum(RunStatus, "advisor_run_status"),
        nullable=False,
        default=RunStatus.QUEUED,
        index=True,
    )
    trigger: Mapped[RunTrigger] = mapped_column(
        _pg_enum(RunTrigger, "advisor_run_trigger"), nullable=False
    )
    requested_by: Mapped[str | None] = mapped_column(String(255))
    model: Mapped[str | None] = mapped_column(String(100))
    brief: Mapped[str | None] = mapped_column(Text, doc="The exact brief the agent was given.")
    stop_reason: Mapped[str | None] = mapped_column(String(64))
    stop_detail: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    turns: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    input_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    cache_read_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    cache_write_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    web_search_requests: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    web_fetch_requests: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    github_requests: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    tool_calls: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    estimated_cost_usd: Mapped[Decimal] = mapped_column(
        Numeric(12, 4), nullable=False, default=Decimal("0")
    )
    findings_new: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    findings_seen_again: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    findings_rejected: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class AdvisorFinding(TimestampMixin, Base):
    """One deduplicated, scrubbed research finding. Storing it changes nothing else."""

    __tablename__ = "advisor_findings"
    __table_args__ = (
        CheckConstraint("cardinality(sources) >= 1", name="has_a_source"),
        CheckConstraint("confidence >= 0 AND confidence <= 1", name="confidence_range"),
        CheckConstraint(
            "NOT touches_invariant OR cardinality(invariant_refs) >= 1",
            name="invariant_flag_names_one",
        ),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    dedup_key: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    kind: Mapped[FindingKind] = mapped_column(
        _pg_enum(FindingKind, "advisor_finding_kind"), nullable=False, index=True
    )
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    sources: Mapped[list[str]] = mapped_column(ARRAY(Text), nullable=False)
    confidence: Mapped[float] = mapped_column(Float, nullable=False)
    affected: Mapped[list[str]] = mapped_column(ARRAY(Text), nullable=False, server_default="{}")
    proposed_change: Mapped[str] = mapped_column(Text, nullable=False)
    effort: Mapped[Effort] = mapped_column(_pg_enum(Effort, "advisor_effort"), nullable=False)
    risk: Mapped[Risk] = mapped_column(_pg_enum(Risk, "advisor_risk"), nullable=False)
    verification_steps: Mapped[list[str]] = mapped_column(
        ARRAY(Text), nullable=False, server_default="{}"
    )
    touches_invariant: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    invariant_refs: Mapped[list[str]] = mapped_column(
        ARRAY(String(64)), nullable=False, server_default="{}"
    )
    provenance: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    redactions: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, doc="Secret-shaped strings scrubbed before storage."
    )
    topic_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("advisor_topics.id", ondelete="SET NULL"), index=True
    )
    first_run_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("advisor_runs.id", ondelete="SET NULL"), index=True
    )
    last_run_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("advisor_runs.id", ondelete="SET NULL")
    )
    seen_count: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    last_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class AdvisorProposal(TimestampMixin, Base):
    """A finding a human is asked to decide on. Deciding never changes Chimera itself."""

    __tablename__ = "advisor_proposals"
    __table_args__ = (
        CheckConstraint(
            "status IN ('NEW', 'SNOOZED') OR (decided_by IS NOT NULL AND decided_at IS NOT NULL)",
            name="decision_by_named_human",
        ),
        CheckConstraint(
            "status NOT IN ('ACCEPTED', 'DONE') OR implementation_brief IS NOT NULL",
            name="accepted_has_brief",
        ),
        CheckConstraint("status <> 'SNOOZED' OR snoozed_until IS NOT NULL", name="snooze_has_date"),
        CheckConstraint(
            "NOT touches_invariant OR cardinality(invariant_refs) >= 1",
            name="invariant_flag_names_one",
        ),
        CheckConstraint(
            "origin <> 'USER' OR promoted_by IS NOT NULL", name="user_promotion_is_named"
        ),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    finding_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("advisor_findings.id", ondelete="CASCADE"), nullable=False, unique=True
    )
    status: Mapped[ProposalStatus] = mapped_column(
        _pg_enum(ProposalStatus, "advisor_proposal_status"),
        nullable=False,
        default=ProposalStatus.NEW,
        index=True,
    )
    origin: Mapped[ProposalOrigin] = mapped_column(
        _pg_enum(ProposalOrigin, "advisor_proposal_origin"), nullable=False
    )
    promoted_by: Mapped[str | None] = mapped_column(String(255))
    touches_invariant: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    invariant_refs: Mapped[list[str]] = mapped_column(
        ARRAY(String(64)), nullable=False, server_default="{}"
    )
    needs_tool_review: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        doc="Suggests a new package or tool: review its provenance; it is never installed.",
    )
    provenance: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    decided_by: Mapped[str | None] = mapped_column(String(255))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    decision_note: Mapped[str | None] = mapped_column(Text)
    snoozed_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    implementation_brief: Mapped[str | None] = mapped_column(Text)


class AdvisorThread(TimestampMixin, Base):
    """One advisor chat conversation."""

    __tablename__ = "advisor_threads"

    id: Mapped[uuid.UUID] = _uuid_pk()
    title: Mapped[str] = mapped_column(String(200), nullable=False)


class AdvisorMessage(TimestampMixin, Base):
    """One message in an advisor thread, with the citations an answer carried."""

    __tablename__ = "advisor_messages"

    id: Mapped[uuid.UUID] = _uuid_pk()
    thread_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("advisor_threads.id", ondelete="CASCADE"), nullable=False, index=True
    )
    role: Mapped[MessageRole] = mapped_column(
        _pg_enum(MessageRole, "advisor_message_role"), nullable=False
    )
    content: Mapped[str] = mapped_column(Text, nullable=False)
    citations: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, server_default="[]"
    )
    research_run_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("advisor_runs.id", ondelete="SET NULL")
    )
