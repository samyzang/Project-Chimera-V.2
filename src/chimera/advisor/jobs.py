"""Celery jobs for Module 7 (the Advisor).

* ``chimera.advisor.schedule_due_topics()``: on beat; seed default topics, wake
  snoozed proposals, and queue a run for each due topic within the daily caps.
* ``chimera.advisor.run_topic(topic_id, run_id=None)``: run one research agent.
  The API and the advisor chat create the QUEUED run first and pass its id.
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any, TypeVar

import httpx
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from chimera.advisor import budget as b
from chimera.advisor.agent import execute_run
from chimera.advisor.enums import RunStatus, RunTrigger
from chimera.advisor.findings import wake_snoozed
from chimera.advisor.github import GitHubReadClient
from chimera.advisor.schedule import schedule_due
from chimera.advisor.settings import AdvisorSettings, get_advisor_settings
from chimera.advisor.tools import GitHubToolRunner
from chimera.advisor.topics import ensure_default_topics
from chimera.core.config import get_settings
from chimera.core.research_llm import AnthropicResearchLLM, ResearchLLM
from chimera.db.models import AdvisorRun
from chimera.workers.celery_app import celery_app

logger = logging.getLogger(__name__)

RUN_TOPIC_TASK = "chimera.advisor.run_topic"
SCHEDULE_TASK = "chimera.advisor.schedule_due_topics"
T = TypeVar("T")


def build_research_llm(settings: AdvisorSettings) -> ResearchLLM:
    core = get_settings()
    key = core.anthropic_api_key
    return AnthropicResearchLLM(
        model=settings.agent_model,
        effort=settings.agent_effort,
        task_budget_tokens=settings.agent_task_budget_tokens,
        refusal_fallbacks=core.llm_refusal_fallbacks,
        api_key=key.get_secret_value() if key else None,
    )


def _run(fn: Callable[[AsyncSession], Awaitable[T]]) -> T:
    async def main() -> T:
        engine = create_async_engine(get_settings().database_url, poolclass=NullPool)
        try:
            async with async_sessionmaker(engine, expire_on_commit=False)() as session:
                return await fn(session)
        finally:
            await engine.dispose()

    return asyncio.run(main())


@celery_app.task(name=SCHEDULE_TASK)  # type: ignore[untyped-decorator]
def schedule_due_topics_job() -> dict[str, Any]:
    async def go(session: AsyncSession) -> dict[str, Any]:
        settings = get_advisor_settings()
        seeded = await ensure_default_topics(session)
        woken = await wake_snoozed(session)
        runs = await schedule_due(session, settings)
        await session.commit()
        for run in runs:
            celery_app.send_task(RUN_TOPIC_TASK, args=[str(run.topic_id), str(run.id)])
        return {"seeded": seeded, "woken": woken, "queued": [str(r.id) for r in runs]}

    return _run(go)


@celery_app.task(name=RUN_TOPIC_TASK)  # type: ignore[untyped-decorator]
def run_topic_job(topic_id: str, run_id: str | None = None) -> dict[str, Any]:
    async def go(session: AsyncSession) -> dict[str, Any]:
        settings = get_advisor_settings()
        if run_id is None:
            run = AdvisorRun(
                topic_id=uuid.UUID(topic_id), status=RunStatus.QUEUED, trigger=RunTrigger.MANUAL
            )
            session.add(run)
            await session.commit()
            rid = run.id
        else:
            rid = uuid.UUID(run_id)
        try:
            async with httpx.AsyncClient(timeout=settings.http_timeout_s) as client:
                github = GitHubToolRunner(
                    GitHubReadClient(settings, client), max_chars=settings.tool_result_max_chars
                )
                done = await execute_run(
                    session, rid, llm=build_research_llm(settings), github=github, settings=settings
                )
        except Exception as exc:
            logger.exception("advisor run %s crashed", rid)
            await session.rollback()
            failed = await session.get(AdvisorRun, rid)
            if failed is not None and failed.status in (RunStatus.QUEUED, RunStatus.RUNNING):
                failed.status = RunStatus.FAILED
                failed.stop_reason = b.STOP_ERROR
                failed.stop_detail = type(exc).__name__
                failed.finished_at = datetime.now(UTC)
                await session.commit()
            raise
        return {
            "run_id": str(done.id),
            "status": done.status.value,
            "stop_reason": done.stop_reason,
            "findings_new": done.findings_new,
            "estimated_cost_usd": str(done.estimated_cost_usd),
        }

    return _run(go)
