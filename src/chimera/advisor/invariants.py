"""The CLAUDE.md invariants, as data, so a proposal that touches one is flagged.

A finding is flagged ``touches_invariant`` when the agent says so, when one of
its affected files is a file an invariant lives in, or when its text matches an
invariant's keywords. Flags only ever get added: the agent cannot clear one this
module raised. Over-flagging is the safe direction; a human reads every flag.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass


@dataclass(frozen=True)
class Invariant:
    id: str
    summary: str
    claude_md_phrase: str  # substring of CLAUDE.md's bullet; empty for advisor-only rules
    files: tuple[str, ...]
    keywords: tuple[str, ...]

    def matches_file(self, path: str) -> bool:
        p = path.strip().lstrip("./").lower()
        return any(f in p for f in self.files)

    def matches_text(self, text: str) -> bool:
        return any(re.search(k, text, re.IGNORECASE) for k in self.keywords)


INVARIANTS: tuple[Invariant, ...] = (
    Invariant(
        "govcon_gate_fails_closed",
        "The GovCon gate fails closed.",
        "GovCon gate fails closed",
        ("acquisition/compliance.py", "acquisition/govcon_scan.py", "acquisition/size_standards"),
        (r"govcon gate", r"fail[s -]?(?:open|closed)", r"compliance gate", r"set-?aside"),
    ),
    Invariant(
        "blueprint_human_approval",
        "Every SwarmBlueprint path to END passes a human_approval node.",
        "passes a `human_approval` node",
        (
            "swarm_architect/blueprint.py",
            "swarm_architect/compiler.py",
            "swarm_architect/templates",
        ),
        (r"human_approval", r"human[- ]in[- ]the[- ]loop", r"approval node", r"auto-?approv"),
    ),
    Invariant(
        "db_check_submission_execution",
        "DB check constraints: submission needs user verification; execution needs approval.",
        "submission needs user verification",
        ("db/models.py", "migrations/"),
        (r"check constraint", r"user verification", r"auto-?submit", r"submit automatically"),
    ),
    Invariant(
        "llm_route_policy",
        "require_llm_route_allowed before any workload data reaches a model; fails closed on "
        "UNKNOWN.",
        "`require_llm_route_allowed`",
        ("core/policy.py", "core/llm.py", "integrations/hindsight_memory.py"),
        (
            r"require_llm_route_allowed",
            r"ai[- ]use polic",
            r"data polic",
            r"\bCUI\b",
            r"llm[_ ]route",
        ),
    ),
    Invariant(
        "billable_hours_no_overlap",
        "Billable hours on HOURLY/T&M/government-funded engagements never overlap.",
        "Billable hours on HOURLY/T&M/government-funded engagements never overlap",
        ("execution_env/presence.py", "api/ledger.py"),
        (r"time[_ ]entr", r"billable", r"overlap"),
    ),
    Invariant(
        "external_write_gate",
        "external_write tools only through a review approval's approved edge; no lethal "
        "trifecta; reply targets from ingest.",
        "`external_write` tools are reachable only",
        ("swarm_architect/registry.py", "execution_env/tool_runners.py", "execution_env/approvals"),
        (r"external_write", r"lethal trifecta", r"reply target"),
    ),
    Invariant(
        "drafts_need_human",
        "New drafts start NEEDS_HUMAN; the review gate never clears a flag the swarm raised.",
        "New drafts start NEEDS_HUMAN",
        ("execution_env/review_gate.py",),
        (r"NEEDS_HUMAN", r"review gate", r"clear (?:a |the )?flag"),
    ),
    Invariant(
        "delivery_own_credentials",
        "Delivery uses the engagement's own credentials and refuses targets outside it.",
        "Delivery uses the engagement's own credentials",
        ("execution_env/delivery.py", "execution_env/interceptors"),
        (r"deliver(?:y|ed)? (?:credential|target)", r"shared credential"),
    ),
    Invariant(
        "form_filler_limits",
        "The form filler never clicks submit or touches a CAPTCHA; LinkedIn/Indeed/Wellfound are "
        "never fetched or filled.",
        "The form filler never clicks submit",
        ("application/form_filler.py", "application/guard.py", "acquisition/sources"),
        (r"captcha", r"click(?:s|ing)? submit", r"linkedin", r"indeed", r"wellfound", r"scrap"),
    ),
    Invariant(
        "presence_from_real_activity",
        "Presence comes only from real calendar blocks and reported activity.",
        "Presence comes only from real calendar blocks",
        ("execution_env/presence.py", "api/presence.py"),
        (r"presence", r"heartbeat", r"status setter", r"mouse jiggl"),
    ),
    Invariant(
        "entity_purposes",
        "A new entity only for permitted reasons; it inherits no certification, set-aside, past "
        "performance or clearance.",
        "A new entity only for LIABILITY_SEGREGATION",
        ("entities/reasons.py", "entities/planner.py"),
        (
            r"new entit",
            r"entity purpose",
            r"nominee",
            r"exclusion",
            r"inherit(?:s|ed)? (?:no |a |the )?(?:certif|set-?aside|past performance|clearance)",
        ),
    ),
    Invariant(
        "sba_size_aggregate",
        "SBA size comes only from aggregate_size; a GovCon profile must be linked to an entity in "
        "good standing.",
        "SBA size comes only from `aggregate_size`",
        ("entities/size.py", "entities/standing.py", "acquisition/size_standards.py"),
        (r"aggregate_size", r"size standard", r"affiliat", r"good standing"),
    ),
    Invariant(
        "no_signing_or_scripting",
        "Chimera never signs, attests, certifies or makes size representations, never scripts the "
        "IRS EIN tool or SAM.gov; named approvers; one EIN action per day.",
        "Chimera never signs, attests, certifies",
        ("entities/actions.py", "entities/human_steps.py", "entities/providers.py"),
        (r"\bsign(?:s|ing)?\b", r"attest", r"certif", r"\bEIN\b", r"sam\.gov", r"approver"),
    ),
    Invariant(
        "money_movement_rules",
        "Money moves without fresh approval only under an ACTIVE human-approved rule between one "
        "entity's own verified accounts; payees only from the bank; no API wires.",
        "Money moves without fresh approval only",
        ("treasury/",),
        (r"transfer", r"\bwire", r"payee", r"money mov", r"cooling-?off", r"\bACH\b"),
    ),
    Invariant(
        "no_secrets_in_code",
        "No secrets in code or blueprints; settings come from .env via pydantic-settings.",
        "No secrets in code or blueprints",
        ("core/config.py", "settings.py", ".env"),
        (r"hard-?code[sd]? (?:a |the )?(?:key|token|secret|credential)",),
    ),
    # The Advisor's own rules (to be added to CLAUDE.md).
    Invariant(
        "advisor_never_self_modifies",
        "Chimera never changes its own code, configuration, dependencies, prompts or invariants "
        "because of research; proposals only produce a brief for a human.",
        "",
        ("advisor/", "core/research_llm.py", "prompts/", "claude.md", "pyproject.toml", "uv.lock"),
        (r"auto-?(?:apply|merge|install|upgrade|update)", r"self-?modif", r"claude\.md"),
    ),
    Invariant(
        "advisor_read_only_public",
        "Research agents hold only read tools and see only public material; the advisor never "
        "sees workload data.",
        "",
        ("advisor/tools.py", "advisor/github.py", "advisor/context.py"),
        (r"write tool", r"shell tool", r"workload data", r"github write"),
    ),
)

_BY_ID = {inv.id: inv for inv in INVARIANTS}


def known_invariant_ids() -> frozenset[str]:
    return frozenset(_BY_ID)


def detect(*, affected: Iterable[str], text: str) -> list[str]:
    """Ids of invariants a change to ``affected`` described by ``text`` may touch."""
    paths = list(affected)
    return [
        inv.id
        for inv in INVARIANTS
        if any(inv.matches_file(p) for p in paths) or inv.matches_text(text)
    ]


def resolve(
    *, agent_flag: bool, agent_refs: Iterable[str], affected: Iterable[str], text: str
) -> tuple[bool, list[str]]:
    """Combine the agent's claim with detection. A flag is never removed.

    If the agent flags a change but names no invariant we know, the flag stays
    with ``"unspecified"`` so a human must say which one it is.
    """
    refs = [r for r in agent_refs if r in _BY_ID]
    for found in detect(affected=affected, text=text):
        if found not in refs:
            refs.append(found)
    if agent_flag and not refs:
        refs.append("unspecified")
    return bool(refs), refs


def describe(refs: Iterable[str]) -> list[str]:
    return [f"{r}: {_BY_ID[r].summary}" if r in _BY_ID else f"{r}: not named" for r in refs]
