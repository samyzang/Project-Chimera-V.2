"""One research run: brief in, scrubbed findings out, every cap enforced.

The loop is ours, not the model's: before each request it checks the run's
budget and stops (recording why) rather than go over. Client tool calls are
answered here; ``record_findings`` stores findings as they arrive, so a run
stopped by a cap keeps what it already found. The only side effect of a run is
rows in the advisor tables.
"""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime, timedelta

from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from chimera.advisor import budget as b
from chimera.advisor.enums import RunStatus
from chimera.advisor.findings import store_finding
from chimera.advisor.repo import RepoReader
from chimera.advisor.schemas import RecordFindings
from chimera.advisor.settings import AdvisorSettings
from chimera.advisor.tools import RECORD_FINDINGS, GitHubToolRunner, client_tool_specs
from chimera.advisor.topics import build_brief
from chimera.core.errors import LLMError
from chimera.core.prompts import PromptLoader, get_prompt_loader
from chimera.core.research_llm import (
    AgentStep,
    ResearchConversation,
    ResearchLLM,
    ToolCall,
    ToolResult,
    WebToolConfig,
)
from chimera.db.models import AdvisorRun, AdvisorTopic

logger = logging.getLogger(__name__)


def web_config(settings: AdvisorSettings) -> WebToolConfig:
    return WebToolConfig(
        enabled=True,
        allowed_domains=tuple(settings.search_allowed_domains),
        blocked_domains=tuple(settings.search_blocked_domains),
        max_uses_per_request=settings.web_max_uses_per_request,
    )


class _Run:
    def __init__(
        self,
        session: AsyncSession,
        run: AdvisorRun,
        topic: AdvisorTopic,
        settings: AdvisorSettings,
        budget: b.RunBudget,
        github: GitHubToolRunner,
        now: datetime,
    ) -> None:
        self.session = session
        self.run = run
        self.topic = topic
        self.settings = settings
        self.budget = budget
        self.github = github
        self.now = now
        self.findings_seen = 0

    async def _record_findings(self, call: ToolCall) -> ToolResult:
        try:
            payload = RecordFindings.model_validate(call.input)
        except ValidationError as exc:
            self.run.findings_rejected += 1
            return ToolResult(
                tool_call_id=call.id,
                content=f"invalid findings: {exc.error_count()} error(s); fix and call again",
                is_error=True,
            )
        notes: list[str] = []
        for raw in payload.findings:
            if self.findings_seen >= self.settings.max_findings_per_run:
                notes.append(f"'{raw.title[:60]}': not stored, findings cap reached")
                continue
            self.findings_seen += 1
            outcome = await store_finding(
                self.session,
                raw,
                settings=self.settings,
                topic_id=self.topic.id,
                run_id=self.run.id,
                now=self.now,
            )
            if outcome.rejected:
                self.run.findings_rejected += 1
                notes.append(f"'{raw.title[:60]}': rejected ({outcome.rejected})")
            elif outcome.created:
                self.run.findings_new += 1
                notes.append(f"'{raw.title[:60]}': stored")
            else:
                self.run.findings_seen_again += 1
                notes.append(f"'{raw.title[:60]}': already known, merged")
        await self.session.commit()
        return ToolResult(tool_call_id=call.id, content="; ".join(notes) or "nothing stored")

    async def answer(self, calls: list[ToolCall]) -> list[ToolResult]:
        results: list[ToolResult] = []
        for call in calls:
            if call.name == RECORD_FINDINGS:
                results.append(await self._record_findings(call))
            elif self.github.handles(call.name):
                if self.budget.tool_calls_left <= 0:
                    results.append(
                        ToolResult(
                            tool_call_id=call.id,
                            content="tool-call budget exhausted; record findings and finish",
                            is_error=True,
                        )
                    )
                    continue
                self.budget.github_calls += 1
                results.append(await self.github.run(call))
            else:
                results.append(
                    ToolResult(
                        tool_call_id=call.id,
                        content=f"no such tool: {call.name}. You have only read tools.",
                        is_error=True,
                    )
                )
        return results

    def sync_usage(self) -> None:
        run, usage = self.run, self.budget.usage
        run.turns = self.budget.turns
        run.input_tokens = usage.input_tokens
        run.output_tokens = usage.output_tokens
        run.cache_read_tokens = usage.cache_read_tokens
        run.cache_write_tokens = usage.cache_write_tokens
        run.web_search_requests = usage.web_search_requests
        run.web_fetch_requests = usage.web_fetch_requests
        run.github_requests = self.budget.github_calls
        run.tool_calls = self.budget.tool_calls
        run.estimated_cost_usd = self.budget.cost


async def _finish(
    session: AsyncSession,
    run: AdvisorRun,
    topic: AdvisorTopic | None,
    status: RunStatus,
    reason: str,
    detail: str | None,
    now: datetime,
) -> AdvisorRun:
    run.status = status
    run.stop_reason = reason
    run.stop_detail = detail
    run.finished_at = max(datetime.now(UTC), run.started_at or now)
    if topic is not None:
        topic.last_run_at = now
        if topic.cadence_hours:
            topic.next_due_at = now + timedelta(hours=topic.cadence_hours)
    await session.commit()
    logger.info(
        "advisor run %s %s (%s): %s tokens, $%s",
        run.id,
        status.value,
        reason,
        run.input_tokens + run.output_tokens,
        run.estimated_cost_usd,
    )
    return run


async def execute_run(
    session: AsyncSession,
    run_id: uuid.UUID,
    *,
    llm: ResearchLLM,
    github: GitHubToolRunner,
    settings: AdvisorSettings,
    repo: RepoReader | None = None,
    prompts: PromptLoader | None = None,
    now: datetime | None = None,
) -> AdvisorRun:
    """Run one QUEUED research run to completion or to the first cap it reaches."""
    now = now or datetime.now(UTC)
    run = await session.get(AdvisorRun, run_id)
    if run is None:
        raise LookupError(f"no advisor run {run_id}")
    if run.status is not RunStatus.QUEUED:
        return run
    topic = await session.get(AdvisorTopic, run.topic_id)
    if topic is None:
        raise LookupError(f"no advisor topic {run.topic_id}")

    run.status = RunStatus.RUNNING
    run.started_at = now
    run.model = settings.agent_model
    await session.commit()

    if not settings.enabled:
        return await _finish(session, run, None, RunStatus.STOPPED, b.STOP_DISABLED, None, now)
    if await b.runs_started_today(session, now, exclude=run.id) >= settings.max_runs_per_day:
        return await _finish(
            session,
            run,
            None,
            RunStatus.STOPPED,
            b.STOP_RUNS_PER_DAY,
            f"cap {settings.max_runs_per_day}",
            now,
        )
    spent = await b.spend_today(session, now, exclude=run.id)
    budget = b.RunBudget(settings, spent_today_before=spent)
    stop = budget.stop_before_request()
    if stop:
        return await _finish(session, run, None, RunStatus.STOPPED, *stop, now)

    loader = prompts or get_prompt_loader()
    rotation = int(
        await session.scalar(
            select(func.count())
            .select_from(AdvisorRun)
            .where(AdvisorRun.topic_id == topic.id, AdvisorRun.id != run.id)
        )
        or 0
    )
    run.brief = build_brief(topic, repo=repo or RepoReader(), rotation=rotation, prompts=loader)
    await session.commit()

    state = _Run(session, run, topic, settings, budget, github, now)
    conversation: ResearchConversation = llm.start(
        system=loader.render("advisor/research_system"),
        brief=run.brief,
        tools=client_tool_specs(),
        web=web_config(settings),
    )
    results: list[ToolResult] = []
    pauses = 0
    try:
        while True:
            stop = budget.stop_before_request()
            if stop:
                state.sync_usage()
                return await _finish(session, run, topic, RunStatus.STOPPED, *stop, now)
            room = settings.max_tokens_per_run - budget.usage.total_tokens
            step: AgentStep = await conversation.step(
                results,
                max_tokens=max(1024, min(settings.agent_max_tokens_per_request, room)),
                max_server_tool_uses=budget.tool_calls_left,
            )
            budget.record(step.usage)
            if step.model:
                run.model = step.model
            # Findings in this turn are stored even if the turn ends the run.
            results = await state.answer(step.tool_calls)
            state.sync_usage()
            await session.commit()

            if step.stop_reason == "pause_turn":
                pauses += 1
                if pauses > settings.max_pause_resumes:
                    return await _finish(
                        session, run, topic, RunStatus.STOPPED, b.STOP_PAUSES, None, now
                    )
                continue
            if step.stop_reason == "tool_use" and step.tool_calls:
                if state.findings_seen >= settings.max_findings_per_run:
                    return await _finish(
                        session, run, topic, RunStatus.STOPPED, b.STOP_FINDINGS, None, now
                    )
                continue
            if step.stop_reason == "end_turn":
                summary = step.text.strip()[:4000] or None
                return await _finish(
                    session, run, topic, RunStatus.COMPLETED, b.STOP_COMPLETED, summary, now
                )
            if step.stop_reason == "refusal":
                return await _finish(
                    session, run, topic, RunStatus.STOPPED, b.STOP_REFUSAL, None, now
                )
            if step.stop_reason == "max_tokens":
                return await _finish(
                    session, run, topic, RunStatus.STOPPED, b.STOP_TRUNCATED, None, now
                )
            return await _finish(
                session,
                run,
                topic,
                RunStatus.STOPPED,
                b.STOP_ERROR,
                f"unexpected stop reason {step.stop_reason}",
                now,
            )
    except LLMError as exc:
        # Every earlier step was committed; nothing is pending here.
        state.sync_usage()
        return await _finish(session, run, topic, RunStatus.FAILED, b.STOP_ERROR, str(exc), now)
