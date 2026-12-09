"""Effective-dated FAR acquisition thresholds (FAR 2.101 definitions).

Look values up by the solicitation's date (e.g. its posting or issue date), never
by "today". Dates outside the table fail closed with ``ValueError``:

* before 12 Dec 2017, the earliest value tabulated here;
* on or after 1 Oct 2030, the next statutory inflation adjustment under
  41 U.S.C. 1908 (every year divisible by five). The table must be re-verified
  against the FAR before then rather than silently reusing the 2025 values.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import NamedTuple


class _Entry(NamedTuple):
    effective: date
    amount: Decimal


# Exclusive end of what this table covers: the next five-yearly adjustment (41 U.S.C. 1908;
# FAR 1.109), described in https://www.federalregister.gov/documents/2020/10/02/2020-21690.
VALID_UNTIL = date(2030, 10, 1)

# Newest first.
MICRO_PURCHASE_THRESHOLD: tuple[_Entry, ...] = (
    # $15,000 from 1 Oct 2025: FAC 2025-06, FAR Case 2024-001, 90 FR 41872 (FAR 2.101).
    # https://www.federalregister.gov/documents/2025/08/27/2025-16412/federal-acquisition-regulation-inflation-adjustment-of-acquisition-related-thresholds
    # https://www.acquisition.gov/threshold-changes
    _Entry(date(2025, 10, 1), Decimal("15000")),
    # $10,000 by statute: NDAA FY2018 (Pub. L. 115-91, enacted 12 Dec 2017) sec. 806,
    # amending 41 U.S.C. 1902(a). The FAR text conformed on 31 Aug 2020 (FAC 2020-07,
    # FAR Case 2018-004, 85 FR 40064); the 1 Oct 2020 adjustment left it unchanged
    # (85 FR 62485).
    # https://www.federalregister.gov/documents/2020/07/02/2020-12763/federal-acquisition-regulation-increased-micro-purchase-and-simplified-acquisition-thresholds
    _Entry(date(2017, 12, 12), Decimal("10000")),
)
SIMPLIFIED_ACQUISITION_THRESHOLD: tuple[_Entry, ...] = (
    # $350,000 from 1 Oct 2025: FAC 2025-06, FAR Case 2024-001, 90 FR 41872 (FAR 2.101).
    # https://www.federalregister.gov/documents/2025/08/27/2025-16412/federal-acquisition-regulation-inflation-adjustment-of-acquisition-related-thresholds
    # https://www.acquisition.gov/threshold-changes
    _Entry(date(2025, 10, 1), Decimal("350000")),
    # $250,000 by statute: NDAA FY2018 (Pub. L. 115-91, enacted 12 Dec 2017) sec. 805,
    # amending 41 U.S.C. 134. FAR text conformed 31 Aug 2020 (85 FR 40064); unchanged
    # by the 1 Oct 2020 adjustment (85 FR 62485).
    # https://www.federalregister.gov/documents/2020/07/02/2020-12763/federal-acquisition-regulation-increased-micro-purchase-and-simplified-acquisition-thresholds
    _Entry(date(2017, 12, 12), Decimal("250000")),
)


class AcquisitionThresholds(NamedTuple):
    micro_purchase: Decimal
    simplified_acquisition: Decimal


def _lookup(table: tuple[_Entry, ...], on: date) -> Decimal:
    if on >= VALID_UNTIL:
        raise ValueError(
            f"thresholds for {on.isoformat()} are not verified (table valid until "
            f"{VALID_UNTIL.isoformat()}, the next FAR inflation adjustment)"
        )
    for entry in table:
        if on >= entry.effective:
            return entry.amount
    raise ValueError(f"no threshold on record for {on.isoformat()}")


def micro_purchase_threshold(on: date) -> Decimal:
    """The micro-purchase threshold in force on ``on``."""
    return _lookup(MICRO_PURCHASE_THRESHOLD, on)


def simplified_acquisition_threshold(on: date) -> Decimal:
    """The simplified acquisition threshold in force on ``on``."""
    return _lookup(SIMPLIFIED_ACQUISITION_THRESHOLD, on)


def thresholds_on(solicitation_date: date) -> AcquisitionThresholds:
    """Both base thresholds in force on a solicitation's date.

    Raises:
        ValueError: If the date is outside the verified table.
    """
    return AcquisitionThresholds(
        micro_purchase=micro_purchase_threshold(solicitation_date),
        simplified_acquisition=simplified_acquisition_threshold(solicitation_date),
    )
