"""Deterministic text scans of solicitations, run before any LLM sees the text.

* CUI markings in the posting or its attachments quarantine the opportunity: it
  is never sent to an LLM or a translation service and goes to manual review.
* GSAR 552.239-7001 and generative-AI restrictions are flagged, not discarded.
* DFARS 252.204-7021 (CMMC), SPRS clauses and facility-clearance language feed
  the GovCon gate, so an LLM that misses them cannot open the gate.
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
    return TextScanResult(
        gsar_ai_clause=bool(_GSAR_AI.search(full)),
        genai_restrictions=list(dict.fromkeys(restrictions)),
        dfars_7021=bool(_DFARS_7021.search(full)),
        sprs_required=bool(_SPRS.search(full)),
        cmmc_level=max(levels, default=None),
        cmmc_c3pao=bool(_C3PAO.search(full)),
        facility_clearance=bool(_FCL.search(full)),
        facility_clearance_level=level_name,
    )
