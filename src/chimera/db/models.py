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
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from chimera.core.db import Base, TimestampMixin
from chimera.core.enums import ApplicationStatus, EmploymentType, TaskStatus, WorkloadStatus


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

    workload: Mapped[WorkloadProfile] = relationship(back_populates="tasks")
