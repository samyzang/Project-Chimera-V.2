"""Which topics are due, and queuing their runs within the daily caps."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from chimera.advisor import budget as b
from chimera.advisor.enums import RunStatus, RunTrigger
from chimera.advisor.settings import AdvisorSettings
from chimera.db.models import AdvisorRun, AdvisorTopic


async def schedule_due(
    session: AsyncSession, settings: AdvisorSettings, now: datetime | None = None
) -> list[AdvisorRun]:
    """Create QUEUED runs for due topics, oldest first, without passing the daily caps.

    The caller commits and then queues ``chimera.advisor.run_topic`` for each run.
    """
    now = now or datetime.now(UTC)
    if not settings.enabled:
        return []
    if await b.spend_today(session, now) >= settings.daily_spend_ceiling_usd:
        return []
    queued = int(
        await session.scalar(
            select(func.count())
            .select_from(AdvisorRun)
            .where(AdvisorRun.status == RunStatus.QUEUED)
        )
        or 0
    )
    room = settings.max_runs_per_day - await b.runs_started_today(session, now) - queued
    if room <= 0:
        return []
    due = (
        await session.scalars(
            select(AdvisorTopic)
            .where(
                AdvisorTopic.enabled.is_(True),
                AdvisorTopic.cadence_hours.is_not(None),
                or_(AdvisorTopic.next_due_at.is_(None), AdvisorTopic.next_due_at <= now),
            )
            .order_by(AdvisorTopic.next_due_at.asc().nulls_first(), AdvisorTopic.slug)
            .limit(room)
        )
    ).all()
    runs: list[AdvisorRun] = []
    for topic in due:
        assert topic.cadence_hours is not None
        topic.next_due_at = now + timedelta(hours=topic.cadence_hours)
        run = AdvisorRun(topic_id=topic.id, status=RunStatus.QUEUED, trigger=RunTrigger.SCHEDULE)
        session.add(run)
        runs.append(run)
    await session.flush()
    return runs
