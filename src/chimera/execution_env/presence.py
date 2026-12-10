"""Honest presence and AI-disclosure labels.

Presence comes from exactly two inputs: busy blocks on the user's real calendar
and activity timestamps that the user's own client reports when the user
actually does something. There is deliberately no heartbeat, no input
simulation and no way to mark the user "active" without a real report. An
AI-drafted message the human approves carries a disclosure label whenever the
engagement requires it.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Any, Protocol

from chimera.core.errors import ExternalToolError
from chimera.core.policy import EngagementPolicy
from chimera.execution_env.settings import ExecutionSettings


class PresenceStatus(StrEnum):
    BUSY = "BUSY"  # inside a real calendar busy block
    ACTIVE = "ACTIVE"  # the user's own client reported real activity recently
    AWAY = "AWAY"  # neither


@dataclass(frozen=True)
class BusyBlock:
    start: datetime
    end: datetime


class CalendarClient(Protocol):
    def busy_blocks(self, time_min: datetime, time_max: datetime) -> list[BusyBlock]: ...


class GoogleFreeBusyCalendar:
    """Busy blocks from Google Calendar ``freebusy.query`` (read-only).

    Args:
        service: A Calendar API resource (``googleapiclient.discovery.build('calendar', 'v3')``).
        calendar_ids: Calendars to check; ``primary`` by default.
    """

    def __init__(self, service: Any, calendar_ids: Sequence[str] = ("primary",)) -> None:
        self._service = service
        self._ids = list(calendar_ids)

    def busy_blocks(self, time_min: datetime, time_max: datetime) -> list[BusyBlock]:
        body = {
            "timeMin": time_min.isoformat(),
            "timeMax": time_max.isoformat(),
            "items": [{"id": cid} for cid in self._ids],
        }
        try:
            result = self._service.freebusy().query(body=body).execute()
        except Exception as exc:
            raise ExternalToolError(f"calendar: freebusy failed: {exc}") from exc
        blocks: list[BusyBlock] = []
        for cal in (result.get("calendars") or {}).values():
            for b in cal.get("busy") or []:
                blocks.append(
                    BusyBlock(datetime.fromisoformat(b["start"]), datetime.fromisoformat(b["end"]))
                )
        return blocks


@dataclass(frozen=True)
class ActivityReport:
    """A real activity event from the user's own client (keyboard, click, send...)."""

    occurred_at: datetime
    client: str
    workload_id: uuid.UUID | None = None


class ActivityStore:
    """Latest real activity per user client.

    Only :meth:`record` sets activity, and it refuses timestamps from the future.
    """

    def __init__(self, settings: ExecutionSettings) -> None:
        self._max_skew = timedelta(seconds=settings.presence_max_clock_skew_s)
        self._last: datetime | None = None

    def record(self, report: ActivityReport, *, now: datetime) -> None:
        if report.occurred_at.tzinfo is None:
            raise ValueError("activity timestamps must be timezone-aware")
        if report.occurred_at > now + self._max_skew:
            raise ValueError("activity timestamp is in the future")
        if self._last is None or report.occurred_at > self._last:
            self._last = report.occurred_at

    @property
    def last_activity(self) -> datetime | None:
        return self._last


@dataclass(frozen=True)
class Presence:
    status: PresenceStatus
    since: datetime | None
    until: datetime | None
    basis: str


def derive_presence(
    *,
    now: datetime,
    busy: Sequence[BusyBlock],
    last_activity: datetime | None,
    settings: ExecutionSettings,
) -> Presence:
    """Presence from real calendar blocks and real activity only."""
    for block in busy:
        if block.start <= now < block.end:
            return Presence(PresenceStatus.BUSY, block.start, block.end, "calendar busy block")
    idle = timedelta(minutes=settings.presence_idle_minutes)
    if last_activity is not None and now - idle <= last_activity <= now + idle:
        return Presence(PresenceStatus.ACTIVE, last_activity, None, "reported user activity")
    return Presence(PresenceStatus.AWAY, last_activity, None, "no recent activity or busy block")


def current_presence(
    calendar: CalendarClient,
    activity: ActivityStore,
    settings: ExecutionSettings,
    *,
    now: datetime,
) -> Presence:
    busy = calendar.busy_blocks(now - timedelta(minutes=1), now + timedelta(minutes=1))
    return derive_presence(
        now=now, busy=busy, last_activity=activity.last_activity, settings=settings
    )


def requires_ai_label(policy: EngagementPolicy, settings: ExecutionSettings) -> bool:
    """True when AI-drafted messages for this engagement must say so."""
    return settings.ai_disclosure_always or policy.disclosure_required


def apply_disclosure_label(text: str, policy: EngagementPolicy, settings: ExecutionSettings) -> str:
    """Append the configured AI-disclosure label when required (idempotent)."""
    label = settings.ai_disclosure_label.strip()
    if not label or not requires_ai_label(policy, settings) or label in text:
        return text
    return f"{text.rstrip()}\n\n{label}"
