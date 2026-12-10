"""Per-entity compliance calendar.

When an entity becomes ACTIVE (and on every daily sweep), :func:`ensure_deadlines`
creates its next state filings (formation state and every foreign-qualified
state), registered-agent renewal, federal return and, if it is linked to a SAM
registration, the SAM renewal. A state with no rule in
:data:`~chimera.entities.states.STATE_RULES` gets a "verify with the state"
deadline. A kind already open (not done) in a jurisdiction is not duplicated.
"""

from __future__ import annotations

import calendar as _cal
from dataclasses import dataclass
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from chimera.db.models import ComplianceDeadline, LegalEntity, LLCComplianceProfile
from chimera.entities.enums import DeadlineKind
from chimera.entities.states import (
    FALLBACK_SOURCE,
    FALLBACK_VERIFY_DAYS,
    FEDERAL_RETURNS,
    FEDERAL_SOURCE,
    STATE_RULES,
    AnnualFiling,
)


@dataclass(frozen=True)
class DeadlineSpec:
    kind: DeadlineKind
    jurisdiction: str
    due_date: date
    description: str
    source: str


def _on(year: int, month: int, day: int) -> date:
    return date(year, month, min(day, _cal.monthrange(year, month)[1]))


def _next_fixed(month: int, day: int, *, after: date, today: date, every: int = 1) -> date:
    """First (month, day) strictly after ``after`` and not before ``today``, every N years."""
    due = _on(after.year, month, day)
    if due <= after:
        due = _on(after.year + 1, month, day)
    while due < today:
        due = _on(due.year + every, month, day)
    return due


def _state_filing(
    filing: AnnualFiling, state: str, formed: date | None, today: date
) -> DeadlineSpec:
    if filing.month is not None:
        due = _next_fixed(
            filing.month, filing.day, after=formed or today, today=today, every=filing.every_years
        )
        return DeadlineSpec(filing.kind, state, due, filing.description, filing.source)
    if formed is None:
        return DeadlineSpec(
            DeadlineKind.STATE_VERIFY,
            state,
            today + timedelta(days=FALLBACK_VERIFY_DAYS),
            f"{state}: record the formation date so the anniversary-month filing can be "
            f"scheduled ({filing.description})",
            filing.source,
        )
    due = _on(formed.year + filing.every_years, formed.month, filing.day)
    while due < today:
        due = _on(due.year + filing.every_years, formed.month, filing.day)
    return DeadlineSpec(filing.kind, state, due, filing.description, filing.source)


def deadline_specs(
    entity: LegalEntity, profile: LLCComplianceProfile | None, today: date
) -> list[DeadlineSpec]:
    """The next deadline of every kind this entity owes, as of ``today``."""
    formed = entity.formed_on
    specs: list[DeadlineSpec] = []
    for state in [entity.formation_state, *entity.foreign_qualified_states]:
        rule = STATE_RULES.get(state)
        if rule is None:
            specs.append(
                DeadlineSpec(
                    DeadlineKind.STATE_VERIFY,
                    state,
                    today + timedelta(days=FALLBACK_VERIFY_DAYS),
                    f"{state}: verify the annual report, franchise tax and fees with the state",
                    FALLBACK_SOURCE,
                )
            )
            continue
        specs += [_state_filing(f, state, formed, today) for f in rule.filings]
    if formed is not None:
        specs.append(
            DeadlineSpec(
                DeadlineKind.REGISTERED_AGENT_RENEWAL,
                entity.formation_state,
                _next_fixed(formed.month, formed.day, after=formed, today=today),
                "Registered agent renewal (about $50-$300 a year)",
                "entities_and_formation.md s.2 and s.6 (FileForms, CorpNet, Stripe Atlas prices)",
            )
        )
    month, day, form = FEDERAL_RETURNS[entity.tax_classification.value]
    specs.append(
        DeadlineSpec(
            DeadlineKind.FEDERAL_RETURN,
            "US",
            _next_fixed(month, day, after=today - timedelta(days=1), today=today),
            f"Federal return: {form}",
            FEDERAL_SOURCE,
        )
    )
    if profile is not None:
        specs.append(
            DeadlineSpec(
                DeadlineKind.SAM_RENEWAL,
                "SAM",
                profile.sam_expiration_date,
                "Renew the SAM.gov registration (every 12 months; the entity administrator "
                "does it and refreshes the reps and certs)",
                "entities_and_formation.md s.6",
            )
        )
    return specs


async def ensure_deadlines(session: AsyncSession, entity: LegalEntity, today: date) -> int:
    """Insert the entity's next deadlines that are not already open. Returns how many."""
    profile = (
        await session.get(LLCComplianceProfile, entity.llc_profile_id)
        if entity.llc_profile_id
        else None
    )
    open_rows = await session.execute(
        select(ComplianceDeadline.kind, ComplianceDeadline.jurisdiction).where(
            ComplianceDeadline.entity_id == entity.id, ComplianceDeadline.done_at.is_(None)
        )
    )
    open_keys = {(kind, place) for kind, place in open_rows.all()}
    created = 0
    for spec in deadline_specs(entity, profile, today):
        if (spec.kind, spec.jurisdiction) in open_keys:
            continue
        if spec.kind is DeadlineKind.STATE_VERIFY and await _verify_done(session, entity, spec):
            continue
        result = await session.execute(
            insert(ComplianceDeadline)
            .values(
                entity_id=entity.id,
                kind=spec.kind,
                jurisdiction=spec.jurisdiction,
                due_date=spec.due_date,
                description=spec.description,
                source=spec.source,
            )
            .on_conflict_do_nothing()
            .returning(ComplianceDeadline.id)
        )
        if result.scalar_one_or_none() is not None:
            created += 1
            open_keys.add((spec.kind, spec.jurisdiction))
    return created


async def _verify_done(session: AsyncSession, entity: LegalEntity, spec: DeadlineSpec) -> bool:
    """A "verify with the state" check, once done, is not repeated."""
    found = await session.scalar(
        select(ComplianceDeadline.id).where(
            ComplianceDeadline.entity_id == entity.id,
            ComplianceDeadline.kind == DeadlineKind.STATE_VERIFY,
            ComplianceDeadline.jurisdiction == spec.jurisdiction,
            ComplianceDeadline.done_at.is_not(None),
        )
    )
    return found is not None
