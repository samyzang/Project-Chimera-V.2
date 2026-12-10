"""Storing findings, promoting them to proposals, and recording human decisions.

Storing a finding is the only thing a research run does. Nothing in this module
(or anywhere in the Advisor) edits code, configuration, dependencies, prompts or
invariants: accepting a proposal records who decided and renders a Markdown
implementation brief for a human or a coding agent they choose to hand it to.
"""

from __future__ import annotations

import hashlib
import re
import unicodedata
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from chimera.advisor import invariants
from chimera.advisor.enums import (
    Effort,
    FindingKind,
    ProposalOrigin,
    ProposalStatus,
    Risk,
)
from chimera.advisor.sanitize import clean_source, clean_text
from chimera.advisor.schemas import FindingIn
from chimera.advisor.settings import AdvisorSettings
from chimera.core.errors import ChimeraError
from chimera.core.prompts import PromptLoader, get_prompt_loader
from chimera.db.models import AdvisorFinding, AdvisorProposal

MAX_SOURCES = 20
_STOP_WORDS = frozenset({"a", "an", "the", "of", "in", "for", "to", "and", "on", "is", "now"})


class AdvisorError(ChimeraError):
    """Base for advisor domain errors."""


class AdvisorNotFoundError(AdvisorError):
    pass


class AdvisorConflictError(AdvisorError):
    pass


class InvalidProposalDecisionError(AdvisorError):
    pass


# --------------------------------------------------------------------------- dedup


def normalise_title(title: str) -> str:
    text = unicodedata.normalize("NFKC", title).lower()
    text = re.sub(r"(?<=\d),(?=\d)", "", text)  # 15,000 -> 15000
    text = re.sub(r"[^\w.\s-]", " ", text)
    tokens = {t.strip(".-") for t in text.split()}
    return " ".join(sorted(t for t in tokens if t and t not in _STOP_WORDS))


def dedup_key(kind: FindingKind, title: str) -> str:
    """Same kind and the same words in the title (any order, case or punctuation)."""
    return hashlib.sha256(f"{kind.value}|{normalise_title(title)}".encode()).hexdigest()


# --------------------------------------------------------------------------- storage


@dataclass
class StoreOutcome:
    finding: AdvisorFinding | None
    created: bool
    rejected: str | None = None
    proposal: AdvisorProposal | None = None


def _clean_provenance(raw: dict[str, Any] | None) -> tuple[dict[str, Any] | None, int]:
    if raw is None:
        return None, 0
    redactions = 0
    out: dict[str, Any] = {}
    for key, value in raw.items():
        if isinstance(value, str):
            if key == "repository":
                out[key] = clean_source(value)
                continue
            cleaned = clean_text(value, max_chars=300)
            redactions += len(cleaned.redactions)
            out[key] = cleaned.text
        elif isinstance(value, list):
            items = [clean_text(str(v), max_chars=100) for v in value[:20]]
            redactions += sum(len(i.redactions) for i in items)
            out[key] = [i.text for i in items]
        else:
            out[key] = value
    return out, redactions


async def store_finding(
    session: AsyncSession,
    raw: FindingIn,
    *,
    settings: AdvisorSettings,
    topic_id: uuid.UUID | None,
    run_id: uuid.UUID | None,
    now: datetime | None = None,
) -> StoreOutcome:
    """Scrub, neutralise, flag and store one finding, merging it into a duplicate if any."""
    now = now or datetime.now(UTC)
    sources = [s for s in (clean_source(u) for u in raw.sources) if s]
    sources = list(dict.fromkeys(sources))[:MAX_SOURCES]
    if not sources:
        return StoreOutcome(None, False, rejected="no usable http(s) source")

    redactions = 0

    def text(value: str, limit: int) -> str:
        nonlocal redactions
        cleaned = clean_text(value, max_chars=limit)
        redactions += len(cleaned.redactions)
        return cleaned.text

    title = text(raw.title, 300)
    if not title:
        return StoreOutcome(None, False, rejected="empty title after cleaning")
    summary = text(raw.summary, 4000)
    proposed = text(raw.proposed_change, 8000)
    affected = [a for a in (text(p, 200) for p in raw.affected) if a][:30]
    steps = [s for s in (text(v, 1000) for v in raw.verification_steps) if s][:20]
    provenance, prov_redactions = _clean_provenance(
        raw.provenance.model_dump() if raw.provenance else None
    )
    redactions += prov_redactions
    touches, refs = invariants.resolve(
        agent_flag=raw.touches_invariant,
        agent_refs=raw.invariant_ids,
        affected=affected,
        text=f"{title}\n{summary}\n{proposed}",
    )
    kind = FindingKind(raw.kind.upper())
    key = dedup_key(kind, title)

    finding = await session.scalar(select(AdvisorFinding).where(AdvisorFinding.dedup_key == key))
    created = finding is None
    if finding is None:
        finding = AdvisorFinding(
            dedup_key=key,
            kind=kind,
            title=title,
            summary=summary,
            sources=sources,
            confidence=raw.confidence,
            affected=affected,
            proposed_change=proposed,
            effort=Effort(raw.effort.upper()),
            risk=Risk(raw.risk.upper()),
            verification_steps=steps,
            touches_invariant=touches,
            invariant_refs=refs,
            provenance=provenance,
            redactions=redactions,
            topic_id=topic_id,
            first_run_id=run_id,
            last_run_id=run_id,
            seen_count=1,
            last_seen_at=now,
        )
        session.add(finding)
    else:
        finding.seen_count += 1
        finding.last_seen_at = now
        finding.last_run_id = run_id
        finding.sources = list(dict.fromkeys([*finding.sources, *sources]))[:MAX_SOURCES]
        finding.confidence = max(finding.confidence, raw.confidence)
        finding.redactions += redactions
        # Flags only accumulate; a later run cannot clear one.
        merged = list(dict.fromkeys([*finding.invariant_refs, *refs]))
        finding.invariant_refs = merged
        finding.touches_invariant = finding.touches_invariant or touches
        if provenance and not finding.provenance:
            finding.provenance = provenance
    await session.flush()

    proposal = None
    if (
        finding.kind is FindingKind.SECURITY
        and finding.confidence >= settings.auto_promote_security_confidence
    ):
        proposal = await _ensure_proposal(session, finding, ProposalOrigin.AUTO_SECURITY, None)
    return StoreOutcome(finding, created, proposal=proposal)


# --------------------------------------------------------------------------- proposals


async def _ensure_proposal(
    session: AsyncSession,
    finding: AdvisorFinding,
    origin: ProposalOrigin,
    promoted_by: str | None,
) -> AdvisorProposal:
    existing = await session.scalar(
        select(AdvisorProposal).where(AdvisorProposal.finding_id == finding.id)
    )
    if existing is not None:
        # Keep the proposal's flags in step with the finding's (they only grow).
        existing.invariant_refs = list(
            dict.fromkeys([*existing.invariant_refs, *finding.invariant_refs])
        )
        existing.touches_invariant = existing.touches_invariant or finding.touches_invariant
        return existing
    proposal = AdvisorProposal(
        finding_id=finding.id,
        status=ProposalStatus.NEW,
        origin=origin,
        promoted_by=promoted_by,
        touches_invariant=finding.touches_invariant,
        invariant_refs=list(finding.invariant_refs),
        needs_tool_review=finding.kind is FindingKind.NEW_TOOL or finding.provenance is not None,
        provenance=finding.provenance,
    )
    session.add(proposal)
    await session.flush()
    return proposal


async def promote(
    session: AsyncSession, finding_id: uuid.UUID, *, promoted_by: str
) -> tuple[AdvisorProposal, bool]:
    """Make a finding a proposal. Returns the proposal and whether it is new."""
    finding = await session.get(AdvisorFinding, finding_id)
    if finding is None:
        raise AdvisorNotFoundError(f"no finding {finding_id}")
    existing = await session.scalar(
        select(AdvisorProposal).where(AdvisorProposal.finding_id == finding.id)
    )
    if existing is not None:
        return existing, False
    return await _ensure_proposal(session, finding, ProposalOrigin.USER, promoted_by), True


_TRANSITIONS: dict[ProposalStatus, frozenset[ProposalStatus]] = {
    ProposalStatus.NEW: frozenset(
        {ProposalStatus.ACCEPTED, ProposalStatus.REJECTED, ProposalStatus.SNOOZED}
    ),
    ProposalStatus.SNOOZED: frozenset(
        {ProposalStatus.ACCEPTED, ProposalStatus.REJECTED, ProposalStatus.SNOOZED}
    ),
    ProposalStatus.ACCEPTED: frozenset({ProposalStatus.DONE, ProposalStatus.REJECTED}),
    ProposalStatus.REJECTED: frozenset(),
    ProposalStatus.DONE: frozenset(),
}


async def decide(
    session: AsyncSession,
    proposal_id: uuid.UUID,
    *,
    decision: ProposalStatus,
    decided_by: str,
    note: str | None = None,
    snoozed_until: datetime | None = None,
    acknowledge_invariants: bool = False,
    now: datetime | None = None,
    prompts: PromptLoader | None = None,
) -> AdvisorProposal:
    """Record a human decision. Accepting renders the implementation brief; nothing is applied.

    Raises:
        AdvisorNotFoundError: No such proposal.
        InvalidProposalDecisionError: The transition is not allowed, a snooze has no
            future date, or an invariant-touching proposal is accepted without
            ``acknowledge_invariants``.
    """
    now = now or datetime.now(UTC)
    proposal = await session.get(AdvisorProposal, proposal_id)
    if proposal is None:
        raise AdvisorNotFoundError(f"no proposal {proposal_id}")
    if decision not in _TRANSITIONS[proposal.status]:
        raise InvalidProposalDecisionError(
            f"a {proposal.status.value} proposal cannot become {decision.value}"
        )
    if decision is ProposalStatus.SNOOZED:
        if snoozed_until is None or snoozed_until <= now:
            raise InvalidProposalDecisionError("snoozing needs a snoozed_until in the future")
        proposal.snoozed_until = snoozed_until
    else:
        proposal.snoozed_until = None
    if decision is ProposalStatus.ACCEPTED:
        if proposal.touches_invariant and not acknowledge_invariants:
            raise InvalidProposalDecisionError(
                "this proposal touches CLAUDE.md invariants ("
                + ", ".join(proposal.invariant_refs)
                + "); accept it only with acknowledge_invariants=true"
            )
        finding = await session.get(AdvisorFinding, proposal.finding_id)
        assert finding is not None  # FK, cascade
        proposal.implementation_brief = render_implementation_brief(
            proposal, finding, decided_by=decided_by, decided_at=now, note=note, prompts=prompts
        )
    if decision is not ProposalStatus.SNOOZED:
        proposal.decided_by = decided_by
        proposal.decided_at = now
    proposal.decision_note = note
    proposal.status = decision
    await session.flush()
    return proposal


async def wake_snoozed(session: AsyncSession, now: datetime | None = None) -> int:
    """Return proposals whose snooze has ended to NEW."""
    now = now or datetime.now(UTC)
    rows = (
        await session.scalars(
            select(AdvisorProposal).where(
                AdvisorProposal.status == ProposalStatus.SNOOZED,
                AdvisorProposal.snoozed_until <= now,
            )
        )
    ).all()
    for proposal in rows:
        proposal.status = ProposalStatus.NEW
        proposal.snoozed_until = None
    await session.flush()
    return len(rows)


def _bullets(items: list[str], empty: str) -> str:
    return "\n".join(f"- {i}" for i in items) if items else f"- {empty}"


def render_implementation_brief(
    proposal: AdvisorProposal,
    finding: AdvisorFinding,
    *,
    decided_by: str,
    decided_at: datetime,
    note: str | None,
    prompts: PromptLoader | None = None,
) -> str:
    """Ready-to-paste Markdown for whoever implements the proposal. Never executed here."""
    invariant_warning = ""
    if proposal.touches_invariant:
        invariant_warning = (
            "- **This proposal touches CLAUDE.md invariants.** Keep each one intact; if the "
            "change cannot be made without relaxing one, stop and ask the maintainer.\n"
            + "".join(f"  - {line}\n" for line in invariants.describe(proposal.invariant_refs))
        )
    tool_warning = ""
    if proposal.needs_tool_review:
        tool_warning = (
            "- **This suggests a new package or tool.** Review its provenance below (licence, "
            "maintainers, releases, advisories) before adding it, pin it, and record it in the "
            "lockfile through the normal dependency workflow.\n"
        )
    provenance = ""
    if proposal.provenance:
        lines = [f"- {k}: {v}" for k, v in proposal.provenance.items() if v not in (None, [], "")]
        provenance = (
            "\n## Provenance (gathered by the research agent; verify it)\n\n"
            + "\n".join(lines)
            + "\n"
        )
    decision_note = f"\n## Decision note\n\n{note}\n" if note else ""
    steps = [f"{i}. {s}" for i, s in enumerate(finding.verification_steps, 1)]
    loader = prompts or get_prompt_loader()
    return loader.render(
        "advisor/implementation_brief",
        title=finding.title,
        decided_by=decided_by,
        decided_at=decided_at.date().isoformat(),
        proposal_id=str(proposal.id),
        finding_id=str(finding.id),
        kind=finding.kind.value.lower(),
        confidence=f"{finding.confidence:.2f}",
        effort=finding.effort.value.lower(),
        risk=finding.risk.value.lower(),
        invariant_warning=invariant_warning,
        tool_warning=tool_warning,
        summary=finding.summary,
        sources=_bullets([f"<{s}>" for s in finding.sources], "none"),
        affected=_bullets(finding.affected, "not stated"),
        proposed_change=finding.proposed_change,
        verification_steps="\n".join(steps) if steps else "- not stated",
        provenance=provenance,
        decision_note=decision_note,
    )
