"""Enumerations for legal entities, entity actions and compliance deadlines."""

from __future__ import annotations

from enum import StrEnum


class EntityType(StrEnum):
    LLC = "LLC"
    CORPORATION = "CORPORATION"
    PARTNERSHIP = "PARTNERSHIP"


class TaxClassification(StrEnum):
    """Federal tax treatment. Changing it needs Form 2553 or 8832, signed by the human."""

    DISREGARDED = "DISREGARDED"
    PARTNERSHIP = "PARTNERSHIP"
    S_CORP = "S_CORP"
    C_CORP = "C_CORP"


class EntityStatus(StrEnum):
    PROPOSED = "PROPOSED"
    APPROVED = "APPROVED"
    FILING = "FILING"
    FORMED = "FORMED"
    ACTIVE = "ACTIVE"
    DISSOLVING = "DISSOLVING"
    DISSOLVED = "DISSOLVED"
    REJECTED = "REJECTED"


class EntityOrigin(StrEnum):
    """EXTERNAL: the user already owned it. CHIMERA: Chimera proposed and prepared it."""

    EXTERNAL = "EXTERNAL"
    CHIMERA = "CHIMERA"


class BusinessReason(StrEnum):
    """The only reasons a new entity may be proposed for (everything else fails closed)."""

    LIABILITY_SEGREGATION = "LIABILITY_SEGREGATION"
    CLIENT_REQUIRES_SEPARATE_ENTITY = "CLIENT_REQUIRES_SEPARATE_ENTITY"
    NO_ENTITY_YET = "NO_ENTITY_YET"


class EntityActionKind(StrEnum):
    FORM = "FORM"
    DBA = "DBA"
    FOREIGN_QUALIFY = "FOREIGN_QUALIFY"
    ANNUAL_REPORT = "ANNUAL_REPORT"
    REGISTERED_AGENT = "REGISTERED_AGENT"
    EIN = "EIN"
    TAX_ELECTION = "TAX_ELECTION"
    OPEN_BANK_ACCOUNT = "OPEN_BANK_ACCOUNT"
    SAM_REGISTRATION = "SAM_REGISTRATION"
    DISSOLVE = "DISSOLVE"


class EntityActionStatus(StrEnum):
    PROPOSED = "PROPOSED"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    SUBMITTED = "SUBMITTED"
    WAITING_ON_HUMAN_STEP = "WAITING_ON_HUMAN_STEP"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


OPEN_ACTION_STATUSES = (
    EntityActionStatus.PROPOSED,
    EntityActionStatus.APPROVED,
    EntityActionStatus.SUBMITTED,
    EntityActionStatus.WAITING_ON_HUMAN_STEP,
)


class DeadlineKind(StrEnum):
    ANNUAL_REPORT = "ANNUAL_REPORT"
    FRANCHISE_TAX = "FRANCHISE_TAX"
    REGISTERED_AGENT_RENEWAL = "REGISTERED_AGENT_RENEWAL"
    FEDERAL_RETURN = "FEDERAL_RETURN"
    SAM_RENEWAL = "SAM_RENEWAL"
    STATE_VERIFY = "STATE_VERIFY"


class PlanDecision(StrEnum):
    NO_ENTITY_NEEDED = "NO_ENTITY_NEEDED"
    REUSE = "REUSE"
    DBA = "DBA"
    FOREIGN_QUALIFY = "FOREIGN_QUALIFY"
    NEW_ENTITY = "NEW_ENTITY"
    BLOCKED = "BLOCKED"
