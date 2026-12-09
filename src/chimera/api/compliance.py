"""Compliance panel computations (Module 5)."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from chimera.api.schemas import (
    ComplianceLevel,
    CompliancePanel,
    DeferralSummary,
    EUWorkingTime,
    SamRegistration,
    Subcontracting,
    UnknownAIPolicy,
)
from chimera.core.enums import AIUsePolicy, EmploymentType, WorkloadStatus
from chimera.db.models import LLCComplianceProfile, TimeEntry, WorkloadProfile
from chimera.execution_env.settings import ExecutionSettings

# IRC 402(g) elective deferral limit, per person across all plans (catch-ups excluded).
DEFERRAL_LIMITS: dict[int, Decimal] = {
    2024: Decimal("23000"),
    2025: Decimal("23500"),
    2026: Decimal("24500"),
}
DEFERRAL_ALERT_SHARE = Decimal("0.9")

SUBCONTRACT_ALERT_PERCENT = 40.0
SUBCONTRACT_LIMIT_PERCENT = 50.0
EU_WEEKLY_LIMIT_HOURS = 48.0

EU_COUNTRIES = frozenset(
    "AT BE BG HR CY CZ DK EE FI FR DE GR EL HU IE IT LV LT LU MT NL PL PT RO SK SI ES SE".split()
)
CLOSED = (WorkloadStatus.ENDED, WorkloadStatus.REJECTED)


def is_eu_jurisdiction(jurisdiction: str) -> bool:
    return jurisdiction.split("-", 1)[0].upper() in EU_COUNTRIES


def _subcontracting_inputs(path: Path | None) -> dict[uuid.UUID, dict[str, Any]]:
    if path is None or not path.is_file():
        return {}
    raw = json.loads(path.read_text(encoding="utf-8"))
    return {uuid.UUID(k): v for k, v in raw.items()}


def subcontracting_level(percent: float | None) -> ComplianceLevel:
    if percent is None:
        return "unknown"
    if percent >= SUBCONTRACT_LIMIT_PERCENT:
        return "over_limit"
    if percent >= SUBCONTRACT_ALERT_PERCENT:
        return "alert"
    return "ok"


def deferral_summary(total: Decimal, year: int) -> DeferralSummary:
    limit = DEFERRAL_LIMITS.get(year)
    note = "402(g) limit applies per person across all employer plans; catch-ups excluded."
    if limit is None:
        return DeferralSummary(
            year=year,
            total_ytd=float(total),
            limit=None,
            remaining=None,
            level="unknown",
            note=f"No 402(g) limit recorded for {year}. {note}",
        )
    level: ComplianceLevel = "ok"
    if total > limit:
        level = "over_limit"
    elif total >= limit * DEFERRAL_ALERT_SHARE:
        level = "alert"
    return DeferralSummary(
        year=year,
        total_ytd=float(total),
        limit=float(limit),
        remaining=float(limit - total),
        level=level,
        note=note,
    )


async def build_panel(
    session: AsyncSession, settings: ExecutionSettings, *, now: datetime | None = None
) -> CompliancePanel:
    now = now or datetime.now(UTC)
    today = now.date()

    sam = [
        SamRegistration(
            llc_profile_id=p.id,
            entity_name=p.entity_name,
            uei=p.uei,
            sam_expiration_date=p.sam_expiration_date,
            days_left=(p.sam_expiration_date - today).days,
            alert=(p.sam_expiration_date - today).days <= settings.sam_expiry_alert_days,
        )
        for p in await session.scalars(
            select(LLCComplianceProfile).order_by(LLCComplianceProfile.sam_expiration_date)
        )
    ]

    workloads = list(
        await session.scalars(select(WorkloadProfile).order_by(WorkloadProfile.company))
    )
    open_workloads = [w for w in workloads if w.status not in CLOSED]

    inputs = _subcontracting_inputs(settings.subcontracting_file)
    subcontracting: list[Subcontracting] = []
    for w in open_workloads:
        if w.employment_type is not EmploymentType.GOVCON:
            continue
        data = inputs.get(w.id, {})
        # Columns on the workload win; the JSON file is a fallback for older setups.
        total = w.subcontract_paid_total
        if total is None:
            total = data.get("paid_total")
        others = w.subcontract_paid_to_others
        if others is None:
            others = data.get("paid_to_others")
        percent = (
            round(100 * float(others) / float(total), 2)
            if total is not None and others is not None and float(total) > 0
            else None
        )
        subcontracting.append(
            Subcontracting(
                workload_id=w.id,
                company=w.company,
                paid_total=float(total) if total is not None else None,
                paid_to_others=float(others) if others is not None else None,
                percent=percent,
                level=subcontracting_level(percent),
            )
        )

    deferrals = deferral_summary(
        sum(
            (
                w.retirement_deferral_ytd
                for w in workloads
                # A row with no year recorded counts, so an overrun is never hidden.
                if w.retirement_deferral_year in (None, today.year)
            ),
            Decimal(0),
        ),
        today.year,
    )

    weeks = settings.eu_reference_weeks
    window_start = now - timedelta(weeks=weeks)
    clipped = func.extract(
        "epoch",
        func.least(TimeEntry.ended_at, now) - func.greatest(TimeEntry.started_at, window_start),
    )
    seconds = await session.scalar(
        select(func.coalesce(func.sum(clipped), 0)).where(
            TimeEntry.ended_at > window_start, TimeEntry.started_at < now
        )
    )
    average = float(seconds or 0) / 3600 / weeks
    eu_ids = [w.id for w in open_workloads if is_eu_jurisdiction(w.jurisdiction)]
    eu = EUWorkingTime(
        eu_workload_ids=eu_ids,
        reference_weeks=weeks,
        average_weekly_hours=round(average, 2),
        limit_hours=EU_WEEKLY_LIMIT_HOURS,
        warning=bool(eu_ids) and average > EU_WEEKLY_LIMIT_HOURS,
    )

    unknown = [
        UnknownAIPolicy(workload_id=w.id, company=w.company, role=w.role)
        for w in open_workloads
        if w.ai_use_policy is AIUsePolicy.UNKNOWN
    ]
    return CompliancePanel(
        as_of=today,
        sam_registrations=sam,
        subcontracting=subcontracting,
        retirement_deferrals=deferrals,
        eu_working_time=eu,
        unknown_ai_policy=unknown,
    )
