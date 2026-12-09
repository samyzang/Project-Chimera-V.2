"""Deterministic text scans of solicitations, run before any LLM sees the text.

* CUI markings in the posting or its attachments quarantine the opportunity: it
  is never sent to an LLM or a translation service and goes to manual review.
* GSAR 552.239-7001 and generative-AI restrictions are flagged, not discarded.
* DFARS 252.204-7021 (CMMC), SPRS clauses, facility-clearance language,
  personnel-clearance language and set-aside language feed the GovCon gate, so an
  LLM that misses them cannot open the gate. The scans can only add requirements;
  they over-match on purpose (a false hit blocks or holds, a miss could pass).
"""

from __future__ import annotations

import re
from collections.abc import Iterable

from pydantic import BaseModel, Field

from chimera.acquisition.sources.base import Attachment

# Banner and marking patterns. Case-sensitive on purpose: markings are upper case,
# and lower-case prose such as "controlled unclassified information" in a clause
# citation is not a marking.
_CUI_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("CUI", re.compile(r"(?<![A-Za-z0-9])CUI(?![A-Za-z0-9])")),
    ("CONTROLLED UNCLASSIFIED INFORMATION", re.compile(r"CONTROLLED\s+UNCLASSIFIED\s+INFORMATION")),
    ("//SP-", re.compile(r"//\s*SP-")),
    ("FEDCON", re.compile(r"\bFEDCON\b")),
)

_GSAR_AI = re.compile(r"552\.239-7001")
_GENAI = re.compile(
    r"[^.\n]*\b(generative\s+(artificial\s+intelligence|ai)|gen\s*ai|large\s+language\s+models?|"
    r"llms?|chatgpt|ai[- ]generated|artificial\s+intelligence\s+tools?)\b[^.\n]*",
    re.IGNORECASE,
)
_RESTRICTIVE = re.compile(
    r"\b(prohibit\w*|not\s+(be\s+)?(use|permit|allow)\w*|shall\s+not|must\s+not|may\s+not|"
    r"restrict\w*|disclos\w*|ban\w*|forbid\w*)\b",
    re.IGNORECASE,
)
_DFARS_7021 = re.compile(r"252\.204-7021")
_SPRS = re.compile(r"252\.204-70(19|20)|\bSPRS\b")
_CMMC_LEVEL = re.compile(r"CMMC\s+(?:status\s+of\s+)?Level\s*([123])", re.IGNORECASE)
_C3PAO = re.compile(r"C3PAO|third[- ]party\s+assessment|Level\s*2\s*\(\s*C3PAO", re.IGNORECASE)
_FCL = re.compile(r"\b(facility\s+(security\s+)?clearance|FCL\b|DD\s*(Form\s*)?254)", re.IGNORECASE)
_FCL_LEVEL = re.compile(
    r"(?P<a>top\s+secret|secret|confidential)\s+(level\s+)?facility\s+(security\s+)?clearance|"
    r"facility\s+(security\s+)?clearance\s+(\(FCL\)\s+)?(at\s+(the\s+)?)?"
    r"(?P<b>top\s+secret|secret|confidential)",
    re.IGNORECASE,
)

# Personnel clearance. A match preceded by "facility" is a facility clearance and is
# left to the FCL check.
_CLEARANCE_LEVEL = (
    r"top[\s-]+secret(?:\s*/\s*|\s+|\s*-\s*)sci|ts\s*/\s*sci|top[\s-]+secret|"
    r"secret|confidential|public[\s-]+trust"
)
_PERSONNEL_CLEARANCE = re.compile(
    rf"\b(?P<a>{_CLEARANCE_LEVEL})[\s-]+(?:level[\s-]+)?(?:personnel[\s-]+)?"
    r"(?:security[\s-]+)?(?:clearances?|eligibility|positions?|background\s+investigations?)\b|"
    rf"\bclearances?\s+(?:level\s+)?(?:of|at)\s+(?:the\s+)?(?P<b>{_CLEARANCE_LEVEL})\b|"
    r"\b(?P<c>TS\s*/\s*SCI)\b",
    re.IGNORECASE,
)
_FACILITY_BEFORE = re.compile(r"(facility|FCL)[\s()-]*(security\s+)?$", re.IGNORECASE)
_CLEARANCE_RANK = {"PUBLIC TRUST": 1, "CONFIDENTIAL": 2, "SECRET": 3, "TOP SECRET": 4, "TS/SCI": 5}

# Set-aside language. Each program phrase must sit next to "set-aside" or "sole source".
_SET_ASIDE_PROGRAMS: tuple[tuple[str, str], ...] = (
    (
        "EDWOSB",
        r"EDWOSB|economically\s+disadvantaged\s+(?:WOSB|women[\s-]+owned(?:\s+small)?"
        r"(?:\s+business(?:es)?)?(?:\s+concerns?)?)",
    ),
    (
        "SDVOSB",
        r"SDVOSBC?|service[\s-]+disabled[\s,]+veteran[\s-]+owned(?:\s+small)?"
        r"(?:\s+business(?:es)?)?(?:\s+concerns?)?",
    ),
    ("WOSB", r"WOSB|women[\s-]+owned\s+small\s+business(?:es)?(?:\s+concerns?)?"),
    ("VOSB", r"VOSB|veteran[\s-]+owned\s+small\s+business(?:es)?(?:\s+concerns?)?"),
    ("HUBZONE", r"hub\s*zone(?:\s+small\s+business(?:es)?)?(?:\s+concerns?)?"),
    ("8A", r"(?<![\d.-])8\s*\(\s*a\s*\)(?:\s+(?:program\s+)?participants?)?"),
    ("SMALL_BUSINESS", r"small[\s-]+business(?:es)?(?:\s+concerns?)?"),
)
_SET_ASIDE_WORD = r"(?:set[\s-]*asides?|sole[\s-]*source)"
_SET_ASIDE_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = tuple(
    (
        name,
        re.compile(
            rf"(?<!\w)(?P<p>{phrase})(?!\w)(?:\W+\w+){{0,3}}?\W+{_SET_ASIDE_WORD}|"
            rf"\b{_SET_ASIDE_WORD}\W+(?:\w+\W+){{0,5}}?(?P<q>{phrase})(?!\w)",
            re.IGNORECASE,
        ),
    )
    for name, phrase in _SET_ASIDE_PROGRAMS
)
# A clause title in a clause list (e.g. "52.219-6, Notice of Total Small Business
# Set-Aside" in 52.212-5) is listed whether or not it applies; it is not a determination.
_CLAUSE_BEFORE = re.compile(r"52\.219-\d+[^.\n]{0,40}$")
_NEGATED_BEFORE = re.compile(r"\b(not|no|non|neither|nor)\b[\s\w-]{0,15}$", re.IGNORECASE)


class TextScanResult(BaseModel):
    """What the deterministic scan found."""

    cui_markings: list[str] = Field(
        default_factory=list, description="'<where>: <marking>' for every CUI marking found."
    )
    gsar_ai_clause: bool = False
    genai_restrictions: list[str] = Field(default_factory=list)
    dfars_7021: bool = False
    sprs_required: bool = False
    cmmc_level: int | None = None
    cmmc_c3pao: bool = False
    facility_clearance: bool = False
    facility_clearance_level: str | None = None
    personnel_clearance: str | None = Field(
        default=None, description="Highest personnel clearance named, e.g. 'Secret', 'TS/SCI'."
    )
    set_asides: list[str] = Field(
        default_factory=list, description="Set-aside programs named, e.g. 'SMALL_BUSINESS'."
    )
    ambiguous_set_asides: list[str] = Field(
        default_factory=list,
        description="Negated set-aside language ('not a small business set-aside') to review.",
    )

    @property
    def quarantined(self) -> bool:
        return bool(self.cui_markings)


def find_cui_markings(text: str) -> list[str]:
    return [label for label, pattern in _CUI_PATTERNS if pattern.search(text)]


def scan_for_cui(text: str, attachments: Iterable[Attachment] = ()) -> list[str]:
    """Every CUI marking in the posting text or its attachments, labelled by location."""
    found = [f"posting: {m}" for m in find_cui_markings(text)]
    for attachment in attachments:
        found.extend(f"{attachment.name}: {m}" for m in find_cui_markings(attachment.text))
    return found


def _level_name(raw: str) -> str:
    key = " ".join(raw.upper().replace("-", " ").split())
    if "SCI" in key:
        return "TS/SCI"
    return key


def find_personnel_clearance(text: str) -> str | None:
    """Highest personnel clearance the text names ('Public Trust' ... 'TS/SCI'), if any."""
    best: str | None = None
    for match in _PERSONNEL_CLEARANCE.finditer(text):
        if _FACILITY_BEFORE.search(text[max(0, match.start() - 30) : match.start()]):
            continue
        level = _level_name(match.group("a") or match.group("b") or match.group("c"))
        if best is None or _CLEARANCE_RANK[level] > _CLEARANCE_RANK[best]:
            best = level
    if best is None:
        return None
    return {"PUBLIC TRUST": "Public Trust", "TS/SCI": "TS/SCI"}.get(best, best.title())


def find_set_asides(text: str) -> tuple[list[str], list[str]]:
    """Set-aside programs the text names, and negated mentions for a human to read.

    More specific programs win over a generic "small business" match on the same words.
    """
    taken: list[tuple[int, int]] = []
    found: list[str] = []
    negated: list[str] = []
    for name, pattern in _SET_ASIDE_PATTERNS:
        for match in pattern.finditer(text):
            group = "p" if match.group("p") is not None else "q"
            span = match.span(group)
            if any(span[0] < end and start < span[1] for start, end in taken):
                continue
            before = text[max(0, match.start() - 60) : match.start()]
            if _CLAUSE_BEFORE.search(before):
                continue
            taken.append(span)
            if _NEGATED_BEFORE.search(before[-25:]):
                context = text[max(0, match.start() - 25) : match.end()]
                negated.append(" ".join(re.sub(r"^\S*\s", "", context).split()))
            elif name not in found:
                found.append(name)
    return found, list(dict.fromkeys(negated))


def scan_solicitation(text: str, attachments: Iterable[Attachment] = ()) -> TextScanResult:
    """Scan the posting and its attachments."""
    attachments = list(attachments)
    cui = scan_for_cui(text, attachments)
    if cui:
        # Do not look further into marked text; it goes to a human as-is.
        return TextScanResult(cui_markings=cui)
    full = "\n\n".join([text, *(a.text for a in attachments)])
    restrictions = [
        " ".join(m.group(0).split())[:300]
        for m in _GENAI.finditer(full)
        if _RESTRICTIVE.search(m.group(0))
    ]
    levels = [int(m.group(1)) for m in _CMMC_LEVEL.finditer(full)]
    fcl_level = _FCL_LEVEL.search(full)
    level_name = None
    if fcl_level:
        raw_level = fcl_level.group("a") or fcl_level.group("b")
        level_name = " ".join(raw_level.split()).title()
    set_asides, ambiguous = find_set_asides(full)
    return TextScanResult(
        personnel_clearance=find_personnel_clearance(full),
        set_asides=set_asides,
        ambiguous_set_asides=ambiguous,
        gsar_ai_clause=bool(_GSAR_AI.search(full)),
        genai_restrictions=list(dict.fromkeys(restrictions)),
        dfars_7021=bool(_DFARS_7021.search(full)),
        sprs_required=bool(_SPRS.search(full)),
        cmmc_level=max(levels, default=None),
        cmmc_c3pao=bool(_C3PAO.search(full)),
        facility_clearance=bool(_FCL.search(full)),
        facility_clearance_level=level_name,
    )
