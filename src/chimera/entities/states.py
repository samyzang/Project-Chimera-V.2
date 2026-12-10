"""State fee and filing table, and reading a performance state from an opportunity.

Figures come from ``research_notes/.../entities_and_formation.md`` sections 2
and 6. Each entry carries its source; anything the research did not confirm
says so and asks the human to verify with the state. States not in the table
get a "verify with the state" deadline instead of a guess.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal
from typing import Final

from chimera.entities.enums import DeadlineKind

RESEARCH = "research_notes/Project Chimera improvement research/entities_and_formation.md"


@dataclass(frozen=True)
class AnnualFiling:
    """A yearly state filing due on a fixed date or on the formation anniversary month."""

    kind: DeadlineKind
    description: str
    source: str
    month: int | None = None  # fixed month; None means the formation anniversary month
    day: int = 1
    every_years: int = 1


@dataclass(frozen=True)
class StateRule:
    code: str
    formation_fee: Decimal | None
    annual_state_cost: Decimal | None
    filings: tuple[AnnualFiling, ...]
    note: str


STATE_RULES: Final[dict[str, StateRule]] = {
    "DE": StateRule(
        code="DE",
        formation_fee=Decimal("110"),
        annual_state_cost=Decimal("400"),
        filings=(
            AnnualFiling(
                DeadlineKind.FRANCHISE_TAX,
                "Delaware LLC annual tax ($400), due on or before June 1; late: $200 plus "
                "1.5% a month",
                "Delaware Division of Corporations, LLC/LP/GP Franchise Tax Instructions "
                f"(corp.delaware.gov/alt-entitytaxinstructions); {RESEARCH} s.2",
                month=6,
                day=1,
            ),
        ),
        note="Formation fee is an aggregator figure; the $400 tax is official.",
    ),
    "WY": StateRule(
        code="WY",
        formation_fee=Decimal("100"),
        annual_state_cost=Decimal("60"),
        filings=(
            AnnualFiling(
                DeadlineKind.ANNUAL_REPORT,
                "Wyoming annual report and license tax (minimum $60), due the first day of "
                "the anniversary month; unpaid after 60 days leads to dissolution",
                "Wyoming SOS fee schedule and Annual Report worksheet "
                f"(sos.wyo.gov); {RESEARCH} s.2 and s.6",
            ),
        ),
        note="",
    ),
    "NM": StateRule(
        code="NM",
        formation_fee=Decimal("50"),
        annual_state_cost=Decimal("0"),
        filings=(),
        note="Guides report no periodic LLC report in New Mexico; verify on sos.nm.gov "
        f"({RESEARCH} s.2).",
    ),
    "CA": StateRule(
        code="CA",
        formation_fee=Decimal("70"),
        annual_state_cost=Decimal("800"),
        filings=(
            AnnualFiling(
                DeadlineKind.FRANCHISE_TAX,
                "California annual LLC tax ($800, FTB 3522) by the 15th day of the 4th month "
                "of the tax year (calendar year assumed); LLC fee (FTB 3536) once California "
                "income reaches $250,000. First-year $400 under SB 122 is unconfirmed.",
                f"FTB Limited liability company page and FTB Pub. 3556; {RESEARCH} s.2 and s.6",
                month=4,
                day=15,
            ),
            AnnualFiling(
                DeadlineKind.ANNUAL_REPORT,
                "California Statement of Information ($20) every two years; filing month "
                "not confirmed by the research, verify with the Secretary of State",
                f"Aggregator fee tables (llcuniversity.com, llcstartguide.com); {RESEARCH} s.2",
                every_years=2,
            ),
        ),
        note="Any LLC doing business in California owes the $800 tax, wherever formed.",
    ),
    "TX": StateRule(
        code="TX",
        formation_fee=Decimal("300"),
        annual_state_cost=Decimal("0"),
        filings=(
            AnnualFiling(
                DeadlineKind.FRANCHISE_TAX,
                "Texas franchise tax report (no tax due below the threshold); May 15 is not "
                "from the research, verify with the Texas Comptroller",
                f"Aggregator fee tables, not re-fetched; {RESEARCH} s.2",
                month=5,
                day=15,
            ),
        ),
        note="Texas figures were not re-fetched from official sites.",
    ),
    "FL": StateRule(
        code="FL",
        formation_fee=Decimal("125"),
        annual_state_cost=Decimal("138.75"),
        filings=(
            AnnualFiling(
                DeadlineKind.ANNUAL_REPORT,
                "Florida annual report (~$138.75); May 1 is not from the research, verify "
                "with Sunbiz",
                f"Aggregator fee tables, not re-fetched; {RESEARCH} s.2",
                month=5,
                day=1,
            ),
        ),
        note="Florida figures were not re-fetched from official sites.",
    ),
    "NY": StateRule(
        code="NY",
        formation_fee=None,
        annual_state_cost=None,
        filings=(),
        note="The research has no New York fee or filing figures (only that the NY LLC "
        "Transparency Act exempts US-formed LLCs); verify with the NY Department of State "
        f"({RESEARCH} s.4).",
    ),
}

FALLBACK_VERIFY_DAYS: Final = 30
FALLBACK_SOURCE: Final = f"No state rule recorded in Chimera for this state; {RESEARCH} s.6 gap"

FEDERAL_RETURNS: Final[dict[str, tuple[int, int, str]]] = {
    "DISREGARDED": (4, 15, "Owner's Form 1040 with Schedule C (no separate entity return)"),
    "PARTNERSHIP": (3, 15, "Form 1065 and K-1s"),
    "S_CORP": (3, 15, "Form 1120-S and K-1s (plus payroll filings)"),
    "C_CORP": (4, 15, "Form 1120"),
}
FEDERAL_SOURCE: Final = (
    f"{RESEARCH} s.6 (return types); calendar-year IRS due dates, not re-fetched"
)

US_STATES: Final[dict[str, str]] = {
    "AL": "Alabama", "AK": "Alaska", "AZ": "Arizona", "AR": "Arkansas", "CA": "California",
    "CO": "Colorado", "CT": "Connecticut", "DE": "Delaware", "DC": "District of Columbia",
    "FL": "Florida", "GA": "Georgia", "HI": "Hawaii", "ID": "Idaho", "IL": "Illinois",
    "IN": "Indiana", "IA": "Iowa", "KS": "Kansas", "KY": "Kentucky", "LA": "Louisiana",
    "ME": "Maine", "MD": "Maryland", "MA": "Massachusetts", "MI": "Michigan", "MN": "Minnesota",
    "MS": "Mississippi", "MO": "Missouri", "MT": "Montana", "NE": "Nebraska", "NV": "Nevada",
    "NH": "New Hampshire", "NJ": "New Jersey", "NM": "New Mexico", "NY": "New York",
    "NC": "North Carolina", "ND": "North Dakota", "OH": "Ohio", "OK": "Oklahoma",
    "OR": "Oregon", "PA": "Pennsylvania", "RI": "Rhode Island", "SC": "South Carolina",
    "SD": "South Dakota", "TN": "Tennessee", "TX": "Texas", "UT": "Utah", "VT": "Vermont",
    "VA": "Virginia", "WA": "Washington", "WV": "West Virginia", "WI": "Wisconsin",
    "WY": "Wyoming",
}  # fmt: skip
_NAME_TO_CODE: Final = {name.lower(): code for code, name in US_STATES.items()}
_CODE_RE: Final = re.compile(r"(?:^|[,\s(/-])([A-Z]{2})(?=$|[\s,)/-]|\s+\d{5})")
_REMOTE_RE: Final = re.compile(r"\b(remote|telework|work from home|anywhere)\b", re.IGNORECASE)


@dataclass(frozen=True)
class Performance:
    """Where the work is performed, as far as the posting says."""

    state: str | None
    remote: bool


def read_performance(location: str | None, raw: dict[str, object] | None = None) -> Performance:
    """Deterministically read the performance state and remote flag from posting data."""
    state: str | None = None
    place = (raw or {}).get("placeOfPerformance")
    if isinstance(place, dict):
        st = place.get("state")
        code = st.get("code") if isinstance(st, dict) else st
        if isinstance(code, str) and code.upper() in US_STATES:
            state = code.upper()
    text = location or ""
    if state is None:
        # "City, ST" puts the state last; the last code also beats words like "IN" or "OR".
        codes = [m.group(1) for m in _CODE_RE.finditer(text) if m.group(1) in US_STATES]
        state = codes[-1] if codes else None
    if state is None:
        lowered = text.lower()
        for name, code in sorted(_NAME_TO_CODE.items(), key=lambda kv: -len(kv[0])):
            if re.search(rf"\b{re.escape(name)}\b", lowered):
                state = code
                break
    return Performance(state=state, remote=bool(_REMOTE_RE.search(text)))
