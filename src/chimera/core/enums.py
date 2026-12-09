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


class DataClass(StrEnum):
    """Sensitivity of a workload's data. Decides where it may be processed.

    PUBLIC: no contractual restriction beyond normal confidentiality.
    FCI: Federal Contract Information (FAR 52.204-21 basic safeguarding).
    CUI: Controlled Unclassified Information (DFARS 252.204-7012 / NIST SP 800-171);
    only FedRAMP Moderate-or-higher endpoints or local models.
    """

    PUBLIC = "PUBLIC"
    FCI = "FCI"
    CUI = "CUI"


class PayBasis(StrEnum):
    """How the engagement pays. Hourly bases make time certifications billable."""

    SALARIED = "SALARIED"
    HOURLY = "HOURLY"
    FIXED_PRICE = "FIXED_PRICE"
    TIME_AND_MATERIALS = "TIME_AND_MATERIALS"


class AIUsePolicy(StrEnum):
    """What the engagement's contract or employer policy says about AI tools."""

    UNKNOWN = "UNKNOWN"
    ALLOWED = "ALLOWED"
    APPROVED_TOOLS_ONLY = "APPROVED_TOOLS_ONLY"
    PROHIBITED = "PROHIBITED"


class OpportunityStatus(StrEnum):
    """Lifecycle of a sourced opportunity before it becomes a workload."""

    NEW = "NEW"
    SHORTLISTED = "SHORTLISTED"
    DISCARDED = "DISCARDED"
    APPLYING = "APPLYING"
    CONVERTED = "CONVERTED"


class ApprovalStatus(StrEnum):
    """State of one human-in-the-loop decision point (a LangGraph interrupt)."""

    PENDING = "PENDING"
    APPROVED = "APPROVED"
    EDITED = "EDITED"
    REJECTED = "REJECTED"
    EXPIRED = "EXPIRED"


class DisclosureKind(StrEnum):
    """What was disclosed to an employer or client."""

    OUTSIDE_WORK = "OUTSIDE_WORK"
    AI_USE = "AI_USE"
    CONFLICT_OF_INTEREST = "CONFLICT_OF_INTEREST"
