"""GovCon compliance gate.

Decides whether the user's LLC may pursue a government solicitation. The gate
fails closed: if a requirement is unknown, unverified, expired or missing from
the :class:`~chimera.db.models.LLCComplianceProfile`, the solicitation is
discarded. Nothing downstream (scoring, application drafting, quoting) may run
for a solicitation this gate rejects; :func:`ensure_eligible` is the call that
enforces that.

Checks, each producing a reason: SAM registration valid at the deadline, SAM
registration active with no active exclusion, NAICS, personnel clearance,
set-aside, SBA size under the NAICS size standard for small-business set-asides
(:mod:`chimera.acquisition.size_standards`), certifications, a hard stop on any
facility clearance (FCL) the LLC does not verifiably hold, and CMMC (DFARS
252.204-7021) / SPRS. A Level 2 (C3PAO) requirement, CUI markings, AI clauses,
negated set-aside language and any description or attachment that could not be
fetched or parsed are flagged for a human instead of being passed or discarded
silently.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from datetime import date, timedelta
from decimal import Decimal
from enum import IntEnum
from typing import Any, Final

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from chimera.acquisition.govcon_scan import TextScanResult
from chimera.acquisition.size_standards import (
    DEFAULT_TABLE_MAX_AGE_DAYS,
    SIZE_KEY,
    SizeFigures,
    SizeStandardTable,
    check_size,
)
from chimera.core.errors import ComplianceViolationError
from chimera.core.llm import StructuredLLM
from chimera.core.prompts import PromptLoader, get_prompt_loader
from chimera.db.models import LegalEntity, LLCComplianceProfile
from chimera.entities.size import aggregate_size
from chimera.entities.standing import entity_in_good_standing

CMMC_PHASE2_FLAG: Final = (
    "CMMC Level 2 (C3PAO) required, but CMMC Phase II suspended since 2026-07-13; "
    "expect an amendment to Level 2 (Self) and confirm with the contracting officer"
)
# Reserved key in LLCComplianceProfile.active_clearances holding the SAM entity status.
SAM_STATUS_KEY: Final = "SAM_ENTITY_STATUS"
DEFAULT_EXCLUSION_MAX_AGE_DAYS: Final = 30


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


class SamEntityStatus(BaseModel):
    """SAM.gov registration status and exclusion check for the LLC's UEI."""

    model_config = ConfigDict(frozen=True)

    registration_active: bool
    active_exclusion: bool
    checked_on: date
    source: str = "profile"


class ComplianceCredentials(BaseModel):
    """Database-independent snapshot of an :class:`LLCComplianceProfile`.

    Credential keys the extended gate reads (each needs ``verified: true``):
    ``FCL_<LEVEL>`` (facility clearance, e.g. ``FCL_SECRET``), ``SPRS`` (current
    SPRS assessment and affirmation; ``expires`` = next affirmation due),
    ``CMMC_L1_SELF``, ``CMMC_L2_SELF``, ``CMMC_L2_C3PAO``, ``CMMC_L3_DIBCAC``.
    """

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
    sam_status: SamEntityStatus | None = Field(
        default=None,
        description="Registration and exclusion check; None means unverified (fails closed).",
    )
    size: SizeFigures | None = Field(
        default=None,
        description="Average annual receipts / employees under 13 CFR 121.104/106; None "
        "means unverified, which blocks small-business set-asides.",
    )
    standing_problems: tuple[str, ...] = Field(
        default=(),
        description="Why the entity behind this profile is not in good standing (from the "
        "entity register). Any entry blocks every bid from it.",
    )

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
        clearances = dict(profile.active_clearances)
        raw_status = clearances.pop(SAM_STATUS_KEY, None)
        sam_status = None
        if isinstance(raw_status, dict):
            try:
                sam_status = SamEntityStatus.model_validate(raw_status)
            except ValidationError:
                sam_status = None  # a malformed record counts as unverified
        raw_size = clearances.pop(SIZE_KEY, None)
        size = None
        if isinstance(raw_size, dict):
            try:
                size = SizeFigures.model_validate(raw_size)
            except ValidationError:
                size = None  # a malformed record counts as unverified
        return cls(
            entity_name=profile.entity_name,
            uei=profile.uei,
            cage_code=profile.cage_code,
            sam_expiration_date=profile.sam_expiration_date,
            naics_codes=frozenset(profile.naics_codes),
            credentials=clearances,
            verified_set_asides=frozenset(profile.verified_set_asides),
            sam_status=sam_status,
            size=size,
        )

    def highest_clearance_on(self, day: date) -> ClearanceLevel | None:
        levels = [
            level
            for name, record in self.credentials.items()
            if record.is_valid_on(day) and (level := parse_clearance(name)) is not None
        ]
        return max(levels, default=None)

    def highest_facility_clearance_on(self, day: date) -> ClearanceLevel | None:
        levels = [
            level
            for name, record in self.credentials.items()
            if name.startswith("FCL_")
            and record.is_valid_on(day)
            and (level := parse_clearance(name.removeprefix("FCL_"))) is not None
        ]
        return max(levels, default=None)

    def holds(self, names: tuple[str, ...], day: date) -> bool:
        """True if any of ``names`` is a verified credential valid on ``day``."""
        return any(
            (record := self.credentials.get(_normalize(n))) is not None and record.is_valid_on(day)
            for n in names
        )


class SolicitationRequirements(BaseModel):
    """Eligibility requirements extracted from a solicitation or statement of work."""

    solicitation_id: str
    naics_code: str | None = None
    required_clearance: str | None = Field(
        default=None, description="Highest personnel clearance the SOW requires."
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
    facility_clearance_required: bool = Field(
        default=False, description="True if the offeror itself must hold a facility clearance."
    )
    facility_clearance_level: str | None = Field(
        default=None, description="Facility clearance level, e.g. 'Secret', if stated."
    )
    cmmc_level: int | None = Field(
        default=None, ge=1, le=3, description="CMMC level required under DFARS 252.204-7021."
    )
    cmmc_c3pao: bool = Field(
        default=False, description="True if a third-party (C3PAO) CMMC assessment is required."
    )
    sprs_required: bool = Field(
        default=False, description="True if a current SPRS assessment must be on record."
    )


class ComplianceDecision(BaseModel):
    """Outcome of the gate.

    ``eligible`` is True only when ``reasons`` is empty and no manual review is
    pending. ``reasons`` disqualify; ``flags`` need a human's attention.
    """

    solicitation_id: str
    eligible: bool
    reasons: list[str] = Field(default_factory=list)
    flags: list[str] = Field(default_factory=list)
    manual_review: bool = False
    quarantined: bool = Field(
        default=False, description="CUI markings found: never send this text to any LLM."
    )


def quarantine_decision(solicitation_id: str, markings: list[str]) -> ComplianceDecision:
    """Decision for a solicitation whose text carries CUI markings."""
    return ComplianceDecision(
        solicitation_id=solicitation_id,
        eligible=False,
        manual_review=True,
        quarantined=True,
        flags=[f"CUI marking found ({m}); quarantined for manual review" for m in markings],
    )


def _merge_scan(
    requirements: SolicitationRequirements, scan: TextScanResult
) -> SolicitationRequirements:
    """Union of LLM-extracted and regex-detected requirements (the scan can only add)."""
    levels = [x for x in (requirements.cmmc_level, scan.cmmc_level) if x is not None]
    return requirements.model_copy(
        update={
            "facility_clearance_required": requirements.facility_clearance_required
            or scan.facility_clearance,
            "facility_clearance_level": requirements.facility_clearance_level
            or scan.facility_clearance_level,
            "cmmc_level": max(levels, default=None),
            "cmmc_c3pao": requirements.cmmc_c3pao or scan.cmmc_c3pao,
            "sprs_required": requirements.sprs_required or scan.sprs_required,
        }
    )


_L3 = ("CMMC_L3_DIBCAC", "CMMC_L3")
_L2_C3PAO = ("CMMC_L2_C3PAO", *_L3)
_L2_ANY = ("CMMC_L2_SELF", "CMMC_L2", *_L2_C3PAO)
_L1_ANY = ("CMMC_L1_SELF", "CMMC_L1", *_L2_ANY)
_CMMC_SATISFIES: Final[dict[tuple[int, bool], tuple[str, ...]]] = {
    (1, False): _L1_ANY,
    (1, True): _L1_ANY,
    (2, False): _L2_ANY,
    (2, True): _L2_C3PAO,
    (3, False): _L3,
    (3, True): _L3,
}


def _check_sam_status(
    credentials: ComplianceCredentials, today: date, max_age_days: int, reasons: list[str]
) -> None:
    status = credentials.sam_status
    if status is None:
        reasons.append("SAM registration status and exclusions are not verified")
        return
    if not status.registration_active:
        reasons.append("SAM registration is not active")
    if status.active_exclusion:
        reasons.append("the LLC has an active exclusion in SAM")
    if status.checked_on < today - timedelta(days=max_age_days):
        reasons.append(
            f"SAM status/exclusion check of {status.checked_on.isoformat()} is older than "
            f"{max_age_days} days"
        )


def _check_facility_clearance(
    req: SolicitationRequirements,
    credentials: ComplianceCredentials,
    check_day: date,
    reasons: list[str],
) -> None:
    if not (req.facility_clearance_required or req.facility_clearance_level):
        return
    held = credentials.highest_facility_clearance_on(check_day)
    needed = parse_clearance(req.facility_clearance_level) if req.facility_clearance_level else None
    if held is None:
        reasons.append(
            "HARD STOP: facility clearance (FCL) required and the LLC holds no verified FCL "
            "(an FCL must be sponsored by an agency or a cleared contractor)"
        )
    elif needed is None:
        reasons.append("HARD STOP: facility clearance required at an undetermined level")
    elif held < needed:
        reasons.append(f"HARD STOP: requires a {needed.name} FCL; verified FCL: {held.name}")


def _check_cmmc(
    req: SolicitationRequirements,
    credentials: ComplianceCredentials,
    check_day: date,
    scan: TextScanResult | None,
    reasons: list[str],
    flags: list[str],
) -> bool:
    """CMMC and SPRS checks. Returns True if the decision needs manual review."""
    if scan is not None and scan.dfars_7021 and req.cmmc_level is None:
        reasons.append("DFARS 252.204-7021 is cited but the CMMC level could not be determined")
    if (req.sprs_required or req.cmmc_level) and not credentials.holds(("SPRS",), check_day):
        reasons.append("no current, verified SPRS assessment and affirmation on record")
    if req.cmmc_level is None:
        return False
    c3pao = req.cmmc_c3pao and req.cmmc_level == 2
    if credentials.holds(_CMMC_SATISFIES[(req.cmmc_level, c3pao)], check_day):
        return False
    if c3pao:
        flags.append(CMMC_PHASE2_FLAG)
        if credentials.holds(_L2_ANY, check_day):
            return True  # Level 2 (Self) held: likely biddable after amendment
    kind = " (C3PAO)" if c3pao else ""
    reasons.append(f"CMMC Level {req.cmmc_level}{kind} is required and not verified")
    return False


def _check_clearance(
    clearance: str, credentials: ComplianceCredentials, check_day: date, reasons: list[str]
) -> None:
    needed = parse_clearance(clearance)
    if needed is None:
        record = credentials.credentials.get(_normalize(clearance))
        if record is None or not record.is_valid_on(check_day):
            reasons.append(f"clearance '{clearance}' is not verified")
        return
    held = credentials.highest_clearance_on(check_day)
    if held is None or held < needed:
        reason = f"requires {needed.name} clearance; verified: {held.name if held else 'none'}"
        if reason not in reasons:
            reasons.append(reason)


def evaluate_eligibility(
    requirements: SolicitationRequirements,
    credentials: ComplianceCredentials,
    *,
    today: date,
    scan: TextScanResult | None = None,
    exclusion_max_age_days: int = DEFAULT_EXCLUSION_MAX_AGE_DAYS,
    unchecked_documents: Sequence[str] = (),
    size_table: SizeStandardTable | None = None,
    size_table_max_age_days: int = DEFAULT_TABLE_MAX_AGE_DAYS,
) -> ComplianceDecision:
    """Check every requirement against verified credentials. Fails closed.

    Args:
        requirements: What the solicitation demands.
        credentials: What the LLC has verified.
        today: Evaluation date (injected so results are reproducible).
        scan: Deterministic text scan of the solicitation. Its findings add to
            ``requirements``; CUI markings quarantine; AI-clause hits become flags.
        exclusion_max_age_days: Oldest acceptable SAM status/exclusion check.
        unchecked_documents: Descriptions or attachments that could not be fetched or
            parsed, each with its reason. Any entry holds an otherwise eligible
            solicitation for manual review: requirements may hide in what was not read.
        size_table: SBA size standards; defaults to the packaged table.
        size_table_max_age_days: Hold small-business set-asides for review when the
            size table was last confirmed current longer ago than this.

    Returns:
        A decision listing every reason the LLC is ineligible, if any.
    """
    if scan is not None and scan.quarantined:
        return quarantine_decision(requirements.solicitation_id, scan.cui_markings)
    if scan is not None:
        requirements = _merge_scan(requirements, scan)
    reasons: list[str] = []
    flags: list[str] = []
    manual_size = False
    # Credentials must still be valid when the response is due, not just today.
    check_day = max(today, requirements.response_deadline or today)

    if requirements.requirements_unclear:
        reasons.append("requirements could not be determined; manual review required")

    reasons.extend(f"entity not in good standing: {p}" for p in credentials.standing_problems)

    if credentials.sam_expiration_date < check_day:
        reasons.append(
            f"SAM.gov registration expires {credentials.sam_expiration_date.isoformat()}, "
            f"before {check_day.isoformat()}"
        )

    if requirements.naics_code and requirements.naics_code not in credentials.naics_codes:
        reasons.append(f"NAICS {requirements.naics_code} is not registered for the LLC")

    clearances = [requirements.required_clearance]
    if scan is not None and scan.personnel_clearance:
        clearances.append(scan.personnel_clearance)
    for clearance in dict.fromkeys(c for c in clearances if c):
        _check_clearance(clearance, credentials, check_day, reasons)

    set_asides = [requirements.set_aside, *(scan.set_asides if scan is not None else [])]
    for set_aside in dict.fromkeys(s for s in set_asides if s):
        program = _normalize(set_aside)
        if program not in credentials.verified_set_asides:
            reasons.append(f"set-aside '{set_aside}' is not verified for the LLC")
        size = check_size(
            program=program,
            naics=requirements.naics_code,
            figures=credentials.size,
            on=today,
            table=size_table,
            table_max_age_days=size_table_max_age_days,
        )
        reasons.extend(r for r in size.reasons if r not in reasons)
        flags.extend(f for f in size.flags if f not in flags)
        manual_size = manual_size or size.manual_review

    for cert in requirements.required_certifications:
        key = _normalize(cert)
        record = credentials.credentials.get(key)
        if key in credentials.verified_set_asides:
            continue
        if record is None or not record.is_valid_on(check_day):
            reasons.append(f"certification '{cert}' is not verified")

    _check_sam_status(credentials, today, exclusion_max_age_days, reasons)
    _check_facility_clearance(requirements, credentials, check_day, reasons)
    manual = _check_cmmc(requirements, credentials, check_day, scan, reasons, flags)

    if scan is not None:
        if scan.gsar_ai_clause:
            flags.append(
                "GSAR 552.239-7001 (AI clause) cited: check whether LLM functionality is a "
                "material feature and government data would enter an LLM"
            )
        flags.extend(f"generative-AI restriction: {s}" for s in scan.genai_restrictions)
        flags.extend(f"set-aside language to confirm: '{s}'" for s in scan.ambiguous_set_asides)

    flags.extend(f"not checked: {d}" for d in unchecked_documents)
    # What was not read can only add requirements: hold an otherwise clean result.
    held = bool(unchecked_documents) or bool(scan is not None and scan.ambiguous_set_asides)
    manual = manual or ((held or manual_size) and not reasons)

    return ComplianceDecision(
        solicitation_id=requirements.solicitation_id,
        eligible=not reasons and not manual,
        reasons=reasons,
        flags=flags,
        manual_review=manual,
    )


def ensure_eligible(
    requirements: SolicitationRequirements,
    credentials: ComplianceCredentials,
    *,
    today: date,
) -> ComplianceDecision:
    """Like :func:`evaluate_eligibility`, but raise if the LLC is not eligible.

    Raises:
        ComplianceViolationError: If any requirement is not met or review is pending.
    """
    decision = evaluate_eligibility(requirements, credentials, today=today)
    if not decision.eligible:
        raise ComplianceViolationError(
            requirements.solicitation_id, decision.reasons or decision.flags
        )
    return decision


async def load_credentials(
    session: AsyncSession, llc_profile_id: uuid.UUID, *, today: date | None = None
) -> ComplianceCredentials:
    """Load the LLC's verified credentials from PostgreSQL, joined with the entity register.

    Size always comes from :func:`chimera.entities.size.aggregate_size`: the verified
    figures of every entity the user controls, summed (13 CFR 121.103(a)(6)). A figure
    stored on the profile alone never counts, because it may leave out affiliates. When
    the register cannot give a verified, fresh total, size is ``None`` and every
    small-business set-aside is blocked.

    The profile must be linked to a register entity in good standing
    (:func:`chimera.entities.standing.entity_in_good_standing`); otherwise every bid from
    it is blocked.

    Raises:
        ComplianceViolationError: If no profile exists (no verified credentials at all).
    """
    profile = await session.get(LLCComplianceProfile, llc_profile_id)
    if profile is None:
        raise ComplianceViolationError("*", [f"no LLC compliance profile {llc_profile_id}"])
    credentials = ComplianceCredentials.from_profile(profile)

    total = await aggregate_size(session, today=today)
    size = (
        None
        if total is None
        else SizeFigures(
            average_annual_receipts_usd=total.annual_receipts,
            average_employees=Decimal(total.employee_count),
            verified=True,
            as_of=total.oldest_figures_as_of,
        )
    )

    entity = await session.scalar(
        select(LegalEntity).where(LegalEntity.llc_profile_id == profile.id).limit(1)
    )
    if entity is None:
        problems = [
            "this LLC profile is not linked to an entity in the entity register; "
            "register the LLC (POST /entities) and link it"
        ]
    else:
        in_good_standing, problems = await entity_in_good_standing(session, entity.id, today)
        if in_good_standing:
            problems = []
    return credentials.model_copy(update={"size": size, "standing_problems": tuple(problems)})


async def extract_requirements(
    llm: StructuredLLM,
    *,
    solicitation_id: str,
    document: str,
    loader: PromptLoader | None = None,
) -> SolicitationRequirements:
    """Extract eligibility requirements from a public solicitation with the LLM.

    Never call this with CUI-marked text; run
    :func:`chimera.acquisition.govcon_scan.scan_solicitation` first.
    """
    loader = loader or get_prompt_loader()
    extracted = await llm.generate(
        system=loader.render("acquisition/system"),
        user=loader.render(
            "acquisition/govcon_requirements", solicitation_id=solicitation_id, document=document
        ),
        schema=SolicitationRequirements,
    )
    return extracted.model_copy(update={"solicitation_id": solicitation_id})
