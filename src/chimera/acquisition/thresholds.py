"""Effective-dated FAR acquisition thresholds.

The 2025 inflation adjustment (FAR 1.109 / Part 2) raised the micro-purchase
threshold to $15,000 and the simplified acquisition threshold to $350,000 from
1 Oct 2025. The prior $10,000 / $250,000 values date from the FY2018 NDAA
(12 Dec 2017); earlier values are not tabulated and raise ``ValueError``. Look
values up by the solicitation's date, never by "today".
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import NamedTuple


class _Entry(NamedTuple):
    effective: date
    amount: Decimal


# Newest first.
MICRO_PURCHASE_THRESHOLD: tuple[_Entry, ...] = (
    _Entry(date(2025, 10, 1), Decimal("15000")),
    _Entry(date(2017, 12, 12), Decimal("10000")),
)
SIMPLIFIED_ACQUISITION_THRESHOLD: tuple[_Entry, ...] = (
    _Entry(date(2025, 10, 1), Decimal("350000")),
    _Entry(date(2017, 12, 12), Decimal("250000")),
)


def _lookup(table: tuple[_Entry, ...], on: date) -> Decimal:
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
