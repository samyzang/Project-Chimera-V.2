"""GovCon compliance gate.

Decides whether the user's LLC may pursue a government solicitation. The gate
fails closed: if a requirement is unknown, unverified, expired or missing from
the :class:`~chimera.db.models.LLCComplianceProfile`, the solicitation is
discarded. Nothing downstream (scoring, application drafting, quoting) may run
for a solicitation this gate rejects; :func:`ensure_eligible` is the call that
enforces that.
"""

from __future__ import annotations

import uuid
from datetime import date
from enum import IntEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy.ext.asyncio import AsyncSession

from chimera.core.errors import ComplianceViolationError
from chimera.db.models import LLCComplianceProfile


class ClearanceLevel(IntEnum):
    """Ordered U.S. security clearance levels; a higher level satisfies a lower one."""

    PUBLIC_TRUST = 1
    CONFIDENTIAL = 2
    SECRET = 3
    TOP_SECRET = 4
    TS_SCI = 5


def _normalize(token: str) -> str:
    return token.strip().upper().replace("-", "_").replace(" ", "_").replace("/", "_")


def parse_clearance(raw: str) -> ClearanceLevel | None:
    """Map a free-text clearance name to a :class:`ClearanceLevel` (``None`` if unknown)."""
    key = _normalize(raw)
    aliases = {"TS": "TOP_SECRET", "TS_SCI": "TS_SCI", "TOP_SECRET_SCI": "TS_SCI"}
    key = aliases.get(key, key)
    try:
        return ClearanceLevel[key]
    except KeyError:
        return None


class CredentialRecord(BaseModel):
    """One clearance or certification held by the LLC, as stored in ``active_clearances``."""

    model_config = ConfigDict(frozen=True)

    verified: bool = False
    expires: date | None = None

    def is_valid_on(self, day: date) -> bool:
        return self.verified and (self.expires is None or self.expires >= day)


class ComplianceCredentials(BaseModel):
    """Database-independent snapshot of an :class:`LLCComplianceProfile`."""

    model_config = ConfigDict(frozen=True)

    entity_name: str
    uei: str = Field(min_length=12, max_length=12)
    cage_code: str = Field(min_length=5, max_length=5)
    sam_expiration_date: date
    naics_codes: frozenset[str] = frozenset()
    credentials: dict[str, CredentialRecord] = Field(
        default_factory=dict,
        description="Clearances and certifications keyed by normalized name, e.g. 'SECRET', "
        "'CMMC_L2'. Only entries with verified=True count.",
    )
    verified_set_asides: frozenset[str] = frozenset()

    @field_validator("credentials", mode="before")
    @classmethod
    def _normalize_keys(cls, value: dict[str, Any]) -> dict[str, Any]:
        return {_normalize(k): v for k, v in value.items()}

    @field_validator("verified_set_asides", mode="before")
    @classmethod
    def _normalize_set_asides(cls, value: Any) -> frozenset[str]:
        return frozenset(_normalize(v) for v in value)

    @classmethod
    def from_profile(cls, profile: LLCComplianceProfile) -> ComplianceCredentials:
        return cls(
            entity_name=profile.entity_name,
            uei=profile.uei,
            cage_code=profile.cage_code,
            sam_expiration_date=profile.sam_expiration_date,
            naics_codes=frozenset(profile.naics_codes),
            credentials=profile.active_clearances,
            verified_set_asides=frozenset(profile.verified_set_asides),
        )

    def highest_clearance_on(self, day: date) -> ClearanceLevel | None:
        levels = [
            level
            for name, record in self.credentials.items()
            if record.is_valid_on(day) and (level := parse_clearance(name)) is not None
        ]
        return max(levels, default=None)


class SolicitationRequirements(BaseModel):
    """Eligibility requirements extracted from a solicitation or statement of work."""

    solicitation_id: str
    naics_code: str | None = None
    required_clearance: str | None = Field(
        default=None, description="Highest personnel or facility clearance the SOW requires."
    )
    set_aside: str | None = Field(
        default=None, description="Set-aside program, e.g. '8A', 'WOSB', 'SDVOSB', 'HUBZONE'."
    )
    required_certifications: list[str] = Field(default_factory=list)
    response_deadline: date | None = None
    requirements_unclear: bool = Field(
        default=False,
        description="True when extraction could not determine the requirements with confidence.",
    )


class ComplianceDecision(BaseModel):
    """Outcome of the gate. ``eligible`` is True only when ``reasons`` is empty."""

    solicitation_id: str
    eligible: bool
    reasons: list[str] = Field(default_factory=list)


def evaluate_eligibility(
    requirements: SolicitationRequirements,
    credentials: ComplianceCredentials,
    *,
    today: date,
) -> ComplianceDecision:
    """Check every requirement against verified credentials. Fails closed.

    Args:
        requirements: What the solicitation demands.
        credentials: What the LLC has verified.
        today: Evaluation date (injected so results are reproducible).

    Returns:
        A decision listing every reason the LLC is ineligible, if any.
    """
    reasons: list[str] = []
    # Credentials must still be valid when the response is due, not just today.
    check_day = max(today, requirements.response_deadline or today)

    if requirements.requirements_unclear:
        reasons.append("requirements could not be determined; manual review required")

    if credentials.sam_expiration_date < check_day:
        reasons.append(
            f"SAM.gov registration expires {credentials.sam_expiration_date.isoformat()}, "
            f"before {check_day.isoformat()}"
        )

    if requirements.naics_code and requirements.naics_code not in credentials.naics_codes:
        reasons.append(f"NAICS {requirements.naics_code} is not registered for the LLC")

    if requirements.required_clearance:
        needed = parse_clearance(requirements.required_clearance)
        if needed is None:
            record = credentials.credentials.get(_normalize(requirements.required_clearance))
            if record is None or not record.is_valid_on(check_day):
                reasons.append(f"clearance '{requirements.required_clearance}' is not verified")
        else:
            held = credentials.highest_clearance_on(check_day)
            if held is None or held < needed:
                reasons.append(
                    f"requires {needed.name} clearance; verified: {held.name if held else 'none'}"
                )

    if requirements.set_aside and _normalize(requirements.set_aside) not in (
        credentials.verified_set_asides
    ):
        reasons.append(f"set-aside '{requirements.set_aside}' is not verified for the LLC")

    for cert in requirements.required_certifications:
        key = _normalize(cert)
        record = credentials.credentials.get(key)
        if key in credentials.verified_set_asides:
            continue
        if record is None or not record.is_valid_on(check_day):
            reasons.append(f"certification '{cert}' is not verified")

    return ComplianceDecision(
        solicitation_id=requirements.solicitation_id,
        eligible=not reasons,
        reasons=reasons,
    )


def ensure_eligible(
    requirements: SolicitationRequirements,
    credentials: ComplianceCredentials,
    *,
    today: date,
) -> ComplianceDecision:
    """Like :func:`evaluate_eligibility`, but raise if the LLC is not eligible.

    Raises:
        ComplianceViolationError: If any requirement is not met.
    """
    decision = evaluate_eligibility(requirements, credentials, today=today)
    if not decision.eligible:
        raise ComplianceViolationError(requirements.solicitation_id, decision.reasons)
    return decision


async def load_credentials(
    session: AsyncSession, llc_profile_id: uuid.UUID
) -> ComplianceCredentials:
    """Load the LLC's verified credentials from PostgreSQL.

    Raises:
        ComplianceViolationError: If no profile exists (no verified credentials at all).
    """
    profile = await session.get(LLCComplianceProfile, llc_profile_id)
    if profile is None:
        raise ComplianceViolationError("*", [f"no LLC compliance profile {llc_profile_id}"])
    return ComplianceCredentials.from_profile(profile)
