"""SBA size standards (13 CFR 121.201) and the size check for small-business set-asides.

The table lives in ``data/sba_size_standards.json``. It was generated from SBA's
official "Table of Small Business Size Standards Matched to NAICS Codes",
effective 17 March 2023:
https://data.sba.gov/sites/default/files/distribution/SBA-GCBD-2014-08-001/sba-table-of-size-standards_effective-march-17-2023_v0.xlsx
(listed as current at https://data.sba.gov/dataset/small-business-size-standards).
The file records the source's SHA-256 and the date its currency was last checked.

The check fails closed. A small-business set-aside passes only when the NAICS
code is known, the table in force has a plain receipts or employee standard for
it, and the LLC's verified figures are at or under that standard. Unknown codes
and unverified or missing figures block; footnotes, exceptions, asset-based
standards and a table not re-checked recently go to manual review.
"""

from __future__ import annotations

import json
from datetime import date
from decimal import Decimal
from enum import Enum
from functools import lru_cache
from importlib import resources
from typing import Final

from pydantic import BaseModel, ConfigDict, Field

# Reserved key in LLCComplianceProfile.active_clearances holding the LLC's size figures.
SIZE_KEY: Final = "SBA_SIZE"
DEFAULT_TABLE_MAX_AGE_DAYS: Final = 180
_MILLION: Final = Decimal(1_000_000)

# Set-aside programs (names as in LLCComplianceProfile.verified_set_asides) that are
# reserved for concerns that are small under the solicitation's NAICS size standard:
# FAR 19.502 (small business), 19.8 (8(a)), 19.13 (HUBZone), 19.14 (SDVOSB),
# 19.15 (WOSB/EDWOSB), VA VOSB (38 U.S.C. 8127) and DOI ISBEE.
SMALL_BUSINESS_PROGRAMS: Final = frozenset(
    {"SMALL_BUSINESS", "8A", "HUBZONE", "SDVOSB", "WOSB", "EDWOSB", "VOSB", "ISBEE"}
)
# SAM set-aside codes that are not tied to an SBA size standard (set-aside table at
# https://open.gsa.gov/api/get-opportunities-public-api/): Local Area Set-Aside (FAR 26.2),
# Indian Economic Enterprise (DOI) and Buy Indian (IHS). Every other program name, including
# spellings not recognized here, is size-checked: an unknown name must not skip the check.
NON_SIZE_PROGRAMS: Final = frozenset({"LAS", "IEE", "BICIV"})


class SizeStandardVariant(BaseModel):
    """One size standard: exactly one of the measures is set."""

    model_config = ConfigDict(frozen=True)

    label: str = "base"
    description: str
    receipts_millions: Decimal | None = None
    employees: int | None = None
    assets_millions: Decimal | None = None
    footnotes: tuple[str, ...] = ()

    def describe(self) -> str:
        if self.receipts_millions is not None:
            return f"${self.receipts_millions} million average annual receipts"
        if self.employees is not None:
            return f"{self.employees} employees"
        if self.assets_millions is not None:
            return f"${self.assets_millions} million in assets"
        return "no measure"


class SizeStandard(SizeStandardVariant):
    exceptions: tuple[SizeStandardVariant, ...] = ()


class SizeStandardTable(BaseModel):
    """An effective-dated table of size standards keyed by six-digit NAICS code."""

    model_config = ConfigDict(frozen=True)

    regulation: str
    effective: date
    source_url: str
    landing_page: str
    source_sha256: str
    verified_current_on: date
    footnotes: dict[str, str]
    standards: dict[str, SizeStandard]

    def lookup(self, naics: str, on: date) -> SizeStandard | None:
        """The standard for ``naics`` in force on ``on`` (None before the table took effect)."""
        if on < self.effective:
            return None
        return self.standards.get(naics.strip())


@lru_cache(maxsize=1)
def load_size_standards() -> SizeStandardTable:
    """The packaged SBA table."""
    raw = resources.files("chimera.acquisition").joinpath("data/sba_size_standards.json")
    return SizeStandardTable.model_validate(json.loads(raw.read_text(encoding="utf-8")))


class SizeFigures(BaseModel):
    """The LLC's size, as calculated under 13 CFR 121.104 / 121.106 including affiliates.

    In production it is built from the entity register by
    :func:`chimera.acquisition.compliance.load_credentials` (every affiliate summed); a
    figure under :data:`SIZE_KEY` on a profile alone is ignored there. Counts only with
    ``verified: true`` and while ``expires`` (if set) has not passed.
    """

    model_config = ConfigDict(frozen=True)

    average_annual_receipts_usd: Decimal | None = Field(default=None, ge=0)
    average_employees: Decimal | None = Field(default=None, ge=0)
    verified: bool = False
    as_of: date | None = None
    expires: date | None = None

    def is_valid_on(self, day: date) -> bool:
        return self.verified and (self.expires is None or self.expires >= day)


class _Fit(Enum):
    SMALL = "small"
    NOT_SMALL = "not small"
    UNVERIFIED = "unverified"
    UNSUPPORTED = "unsupported"


def _fit(variant: SizeStandardVariant, figures: SizeFigures | None, day: date) -> _Fit:
    valid = figures is not None and figures.is_valid_on(day)
    if variant.receipts_millions is not None:
        if not valid or figures is None or figures.average_annual_receipts_usd is None:
            return _Fit.UNVERIFIED
        limit = variant.receipts_millions * _MILLION
        return _Fit.SMALL if figures.average_annual_receipts_usd <= limit else _Fit.NOT_SMALL
    if variant.employees is not None:
        if not valid or figures is None or figures.average_employees is None:
            return _Fit.UNVERIFIED
        small = figures.average_employees <= variant.employees
        return _Fit.SMALL if small else _Fit.NOT_SMALL
    return _Fit.UNSUPPORTED  # asset-based (banks) or no measure: not checked automatically


class SizeCheck(BaseModel):
    """Outcome of the size check: ``reasons`` block, ``flags`` with ``manual_review`` hold."""

    reasons: list[str] = Field(default_factory=list)
    flags: list[str] = Field(default_factory=list)
    manual_review: bool = False

    @property
    def passed(self) -> bool:
        return not self.reasons and not self.manual_review


def check_size(
    *,
    program: str,
    naics: str | None,
    figures: SizeFigures | None,
    on: date,
    table: SizeStandardTable | None = None,
    table_max_age_days: int = DEFAULT_TABLE_MAX_AGE_DAYS,
) -> SizeCheck:
    """Is the LLC small for a ``program`` set-aside under the NAICS code's size standard?

    Args:
        program: Normalized set-aside program, e.g. ``SMALL_BUSINESS`` or ``WOSB``.
        naics: The solicitation's NAICS code.
        figures: The LLC's size figures, or None if none are on record.
        on: The day size is determined (the offer date, 13 CFR 121.404).
        table: Size standards; defaults to the packaged SBA table.
        table_max_age_days: Hold for review when the table's currency was last
            checked longer ago than this.
    """
    result = SizeCheck()
    if program in NON_SIZE_PROGRAMS:
        return result
    table = table or load_size_standards()
    code = (naics or "").strip()
    if not code:
        result.reasons.append(
            f"{program} set-aside: the NAICS code is unknown, so size under 13 CFR 121.201 "
            "cannot be checked"
        )
        return result
    standard = table.lookup(code, on)
    if standard is None:
        result.reasons.append(
            f"{program} set-aside: no SBA size standard on record for NAICS {code} "
            f"on {on.isoformat()} (table effective {table.effective.isoformat()})"
        )
        return result
    if (on - table.verified_current_on).days > table_max_age_days:
        result.manual_review = True
        result.flags.append(
            f"SBA size standards table last confirmed current on "
            f"{table.verified_current_on.isoformat()}; re-check {table.landing_page}"
        )

    base = _fit(standard, figures, on)
    head = f"{program} set-aside, NAICS {code} ({standard.describe()})"
    if base is _Fit.UNVERIFIED:
        measure = (
            "average annual receipts are"
            if standard.receipts_millions is not None
            else "average employee count is"
        )
        result.reasons.append(f"{head}: the LLC's {measure} not verified")
        return result
    if base is _Fit.UNSUPPORTED:
        result.manual_review = True
        result.flags.append(f"{head}: this standard is not checked automatically")
        return result

    others = {x.label: _fit(x, figures, on) for x in standard.exceptions}
    if base is _Fit.NOT_SMALL:
        small_under = [
            f"{x.label} ({x.description}, {x.describe()})"
            for x in standard.exceptions
            if others[x.label] is _Fit.SMALL
        ]
        if not small_under:
            result.reasons.append(f"{head}: the LLC exceeds the size standard")
            return result
        result.manual_review = True
        result.flags.append(
            f"{head}: the LLC exceeds the base standard and is small only if the "
            f"solicitation uses {', '.join(small_under)}"
        )
    elif any(fit is not _Fit.SMALL for fit in others.values()):
        result.manual_review = True
        result.flags.append(
            f"{head}: small under the base standard, but the NAICS code has exceptions "
            "with a different standard; confirm which one the solicitation uses"
        )

    for number in dict.fromkeys(
        [*standard.footnotes, *(f for x in standard.exceptions for f in x.footnotes)]
    ):
        result.manual_review = True
        text = table.footnotes.get(number, "")
        result.flags.append(f"{head}: SBA footnote {number} applies: {text[:400]}")
    return result
