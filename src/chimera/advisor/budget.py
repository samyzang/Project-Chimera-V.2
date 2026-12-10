"""Hard caps on research: runs per day, tool calls and tokens per run, daily spend.

Spend is an estimate from reported usage at the prices in settings (UTC day).
Every check happens before a request is made, so a run stops before it would
go over, and records which cap stopped it.
"""

from __future__ import annotations

from datetime import UTC, datetime, time, timedelta
from decimal import Decimal

from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from chimera.advisor.enums import RunStatus
from chimera.advisor.settings import AdvisorSettings
from chimera.core.research_llm import ResearchUsage
from chimera.db.models import AdvisorRun

MTOK = Decimal(1_000_000)

# Stop reasons recorded on a run.
STOP_COMPLETED = "completed"
STOP_DISABLED = "disabled"
STOP_RUNS_PER_DAY = "max_runs_per_day"
STOP_SPEND = "daily_spend_ceiling"
STOP_TOOL_CALLS = "max_tool_calls_per_run"
STOP_TOKENS = "max_tokens_per_run"
STOP_TURNS = "max_turns_per_run"
STOP_FINDINGS = "max_findings_per_run"
STOP_PAUSES = "max_pause_resumes"
STOP_REFUSAL = "model_refusal"
STOP_TRUNCATED = "output_truncated"
STOP_ERROR = "error"


def estimate_cost(usage: ResearchUsage, settings: AdvisorSettings) -> Decimal:
    cost = (
        Decimal(usage.input_tokens) * settings.price_input_per_mtok
        + Decimal(usage.output_tokens) * settings.price_output_per_mtok
        + Decimal(usage.cache_read_tokens) * settings.price_cache_read_per_mtok
        + Decimal(usage.cache_write_tokens) * settings.price_cache_write_per_mtok
    ) / MTOK
    cost += Decimal(usage.web_search_requests) * settings.price_web_search_per_1k / Decimal(1000)
    return cost.quantize(Decimal("0.0001"))


def day_start(now: datetime) -> datetime:
    return datetime.combine(now.astimezone(UTC).date(), time(0), tzinfo=UTC)


async def runs_started_today(
    session: AsyncSession, now: datetime, *, exclude: object | None = None
) -> int:
    query = (
        select(func.count())
        .select_from(AdvisorRun)
        .where(
            AdvisorRun.started_at >= day_start(now),
            AdvisorRun.started_at < day_start(now) + timedelta(days=1),
        )
    )
    if exclude is not None:
        query = query.where(AdvisorRun.id != exclude)
    return int(await session.scalar(query) or 0)


async def spend_today(
    session: AsyncSession, now: datetime, *, exclude: object | None = None
) -> Decimal:
    query = select(func.coalesce(func.sum(AdvisorRun.estimated_cost_usd), 0)).where(
        AdvisorRun.started_at >= day_start(now),
        AdvisorRun.started_at < day_start(now) + timedelta(days=1),
    )
    if exclude is not None:
        query = query.where(AdvisorRun.id != exclude)
    return Decimal(await session.scalar(query) or 0)


class BudgetStatus(BaseModel):
    enabled: bool
    day: str
    runs_today: int
    max_runs_per_day: int
    runs_remaining: int
    spend_today_usd: Decimal
    daily_spend_ceiling_usd: Decimal
    spend_remaining_usd: Decimal
    max_tool_calls_per_run: int
    max_tokens_per_run: int
    running: int
    queued: int


async def budget_status(
    session: AsyncSession, settings: AdvisorSettings, now: datetime | None = None
) -> BudgetStatus:
    now = now or datetime.now(UTC)
    runs = await runs_started_today(session, now)
    spend = await spend_today(session, now)
    counts = dict(
        (
            await session.execute(
                select(AdvisorRun.status, func.count())
                .where(AdvisorRun.status.in_([RunStatus.RUNNING, RunStatus.QUEUED]))
                .group_by(AdvisorRun.status)
            )
        ).all()
    )
    return BudgetStatus(
        enabled=settings.enabled,
        day=day_start(now).date().isoformat(),
        runs_today=runs,
        max_runs_per_day=settings.max_runs_per_day,
        runs_remaining=max(0, settings.max_runs_per_day - runs),
        spend_today_usd=spend,
        daily_spend_ceiling_usd=settings.daily_spend_ceiling_usd,
        spend_remaining_usd=max(Decimal(0), settings.daily_spend_ceiling_usd - spend),
        max_tool_calls_per_run=settings.max_tool_calls_per_run,
        max_tokens_per_run=settings.max_tokens_per_run,
        running=int(counts.get(RunStatus.RUNNING, 0)),
        queued=int(counts.get(RunStatus.QUEUED, 0)),
    )


class RunBudget:
    """Per-run accounting, checked before every request."""

    def __init__(self, settings: AdvisorSettings, *, spent_today_before: Decimal) -> None:
        self._s = settings
        self.usage = ResearchUsage()
        self.github_calls = 0
        self.turns = 0
        self._spent_before = spent_today_before
        self._last_context = 0

    @property
    def tool_calls(self) -> int:
        return self.usage.server_tool_calls + self.github_calls

    @property
    def tool_calls_left(self) -> int:
        return max(0, self._s.max_tool_calls_per_run - self.tool_calls)

    @property
    def cost(self) -> Decimal:
        return estimate_cost(self.usage, self._s)

    def record(self, step_usage: ResearchUsage) -> None:
        u = self.usage
        self.usage = ResearchUsage(
            input_tokens=u.input_tokens + step_usage.input_tokens,
            output_tokens=u.output_tokens + step_usage.output_tokens,
            cache_read_tokens=u.cache_read_tokens + step_usage.cache_read_tokens,
            cache_write_tokens=u.cache_write_tokens + step_usage.cache_write_tokens,
            web_search_requests=u.web_search_requests + step_usage.web_search_requests,
            web_fetch_requests=u.web_fetch_requests + step_usage.web_fetch_requests,
        )
        # The next request re-sends at least this whole context.
        self._last_context = step_usage.total_tokens
        self.turns += 1

    def stop_before_request(self) -> tuple[str, str] | None:
        """Why the next request must not be made, or None."""
        s = self._s
        if self.turns >= s.max_turns_per_run:
            return STOP_TURNS, f"{self.turns} turns"
        if self.tool_calls_left < 2:
            # A request offers web search and web fetch, each at least one use.
            return STOP_TOOL_CALLS, f"{self.tool_calls} of {s.max_tool_calls_per_run} tool calls"
        projected = self.usage.total_tokens + self._last_context
        if projected > s.max_tokens_per_run:
            return (
                STOP_TOKENS,
                f"{self.usage.total_tokens} tokens used; the next request would need about "
                f"{self._last_context} more (cap {s.max_tokens_per_run})",
            )
        # Project the next request's cost the same way: its whole context at the input price.
        next_cost = Decimal(self._last_context) * s.price_input_per_mtok / MTOK
        if self._spent_before + self.cost + next_cost >= s.daily_spend_ceiling_usd:
            return (
                STOP_SPEND,
                f"today's estimated spend ${self._spent_before + self.cost:.4f} "
                f"(ceiling ${s.daily_spend_ceiling_usd})",
            )
        return None
