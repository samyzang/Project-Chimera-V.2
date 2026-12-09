"""Domain enumerations shared across modules and persisted in PostgreSQL."""

from __future__ import annotations

from enum import StrEnum


class EmploymentType(StrEnum):
    """How a workload is contracted. Drives isolation level and HITL policy."""

    W2 = "W2"
    CONTRACT = "CONTRACT"
    GOVCON = "GOVCON"


class WorkloadStatus(StrEnum):
    """Lifecycle of a workload from discovery to offboarding."""

    SOURCED = "SOURCED"
    APPLYING = "APPLYING"
    INTERVIEWING = "INTERVIEWING"
    ACTIVE = "ACTIVE"
    PAUSED = "PAUSED"
    ENDED = "ENDED"
    REJECTED = "REJECTED"


class ApplicationStatus(StrEnum):
    """State of a single application. Submission is always human-initiated."""

    DRAFTING = "DRAFTING"
    AWAITING_REVIEW = "AWAITING_REVIEW"
    SUBMITTED = "SUBMITTED"
    WITHDRAWN = "WITHDRAWN"
    REJECTED = "REJECTED"
    OFFER = "OFFER"


class TaskStatus(StrEnum):
    """State of a unit of work processed by a workload's swarm."""

    PENDING = "PENDING"
    RUNNING = "RUNNING"
    AWAITING_APPROVAL = "AWAITING_APPROVAL"
    NEEDS_HUMAN = "NEEDS_HUMAN"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    EXECUTED = "EXECUTED"
    FAILED = "FAILED"
