"""Celery jobs for Module 4: the work loop.

* ``chimera.execution.poll_interceptors(workload_id)``: read new inbound
  messages for one workload, queue them as tasks and start swarm runs.
* ``chimera.execution.route_draft(task_id)``: apply the review gate to a draft.
* ``chimera.execution.sweep_stale_approvals()``: expire and escalate stale approvals.

Swarm runs are started by Celery task name (``START_TASK``); this module never
imports Module 3 code.
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from collections.abc import Awaitable, Callable
from typing import Any, TypeVar

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from chimera.core.config import get_settings
from chimera.core.enums import AIUsePolicy, WorkloadStatus
from chimera.core.errors import ExternalToolError
from chimera.core.hitl import START_TASK
from chimera.db.models import TaskQueue, WorkloadProfile
from chimera.execution_env.approvals import sweep_stale_approvals
from chimera.execution_env.interceptors import (
    Interceptor,
    SourceConfig,
    build_interceptor,
    ingest,
    load_source_configs,
)
from chimera.execution_env.review_gate import route_task
from chimera.execution_env.settings import ExecutionSettings, get_execution_settings
from chimera.workers.celery_app import celery_app

logger = logging.getLogger(__name__)

T = TypeVar("T")
SendTask = Callable[[str, list[str]], Any]
_NO_AI = (AIUsePolicy.UNKNOWN, AIUsePolicy.PROHIBITED)


def _send(name: str, args: list[str]) -> Any:
    return celery_app.send_task(name, args=args)


def _run(fn: Callable[[AsyncSession], Awaitable[T]]) -> T:
    """Run an async DB job from a synchronous Celery worker."""

    async def main() -> T:
        engine = create_async_engine(get_settings().database_url, poolclass=NullPool)
        try:
            async with async_sessionmaker(engine, expire_on_commit=False)() as session:
                return await fn(session)
        finally:
            await engine.dispose()

    return asyncio.run(main())


async def poll_workload(
    session: AsyncSession,
    workload_id: uuid.UUID,
    configs: list[SourceConfig],
    settings: ExecutionSettings,
    *,
    factory: Callable[[SourceConfig], Interceptor] = build_interceptor,
    send: SendTask = _send,
) -> list[uuid.UUID]:
    """Ingest new messages for one ACTIVE workload; return the new task ids.

    Swarm runs start only when the engagement's AI-use policy is known and not
    prohibited; otherwise the tasks wait for the human.
    """
    workload = await session.get(WorkloadProfile, workload_id)
    if workload is None or workload.status is not WorkloadStatus.ACTIVE:
        return []
    created: list[TaskQueue] = []
    for config in configs:
        try:
            items = factory(config).fetch(since=None, limit=settings.interceptor_batch_size)
        except ExternalToolError:
            logger.exception("interceptor %s failed for workload %s", config.source, workload_id)
            continue
        created += await ingest(session, workload_id, items, task_type=config.task_type)
    await session.commit()
    ids = [task.id for task in created]
    if workload.ai_use_policy not in _NO_AI:
        for task_id in ids:
            send(START_TASK, [str(task_id)])
    return ids


async def route_draft_async(
    session: AsyncSession, task_id: uuid.UUID, settings: ExecutionSettings
) -> dict[str, Any]:
    task = await session.get(TaskQueue, task_id, with_for_update=True)
    if task is None:
        return {"task_id": str(task_id), "status": "missing"}
    decision = await route_task(session, task, settings)
    await session.commit()
    if decision is None:
        return {"task_id": str(task_id), "status": task.status.value, "routed": False}
    return {
        "task_id": str(task_id),
        "status": task.status.value,
        "routed": True,
        "route": decision.route.value,
        "reason": decision.reason,
    }


@celery_app.task(name="chimera.execution.poll_interceptors")  # type: ignore[untyped-decorator]
def poll_interceptors(workload_id: str) -> list[str]:
    settings = get_execution_settings()
    wid = uuid.UUID(workload_id)
    configs = load_source_configs(settings.interceptors_config).get(wid, [])
    if not configs:
        return []

    async def job(session: AsyncSession) -> list[uuid.UUID]:
        return await poll_workload(session, wid, configs, settings)

    return [str(i) for i in _run(job)]


@celery_app.task(name="chimera.execution.poll_all_interceptors")  # type: ignore[untyped-decorator]
def poll_all_interceptors() -> list[str]:
    """Fan out ``poll_interceptors`` to every configured workload (for Celery beat)."""
    configs = load_source_configs(get_execution_settings().interceptors_config)
    for wid in configs:
        _send("chimera.execution.poll_interceptors", [str(wid)])
    return [str(w) for w in configs]


@celery_app.task(name="chimera.execution.route_draft")  # type: ignore[untyped-decorator]
def route_draft(task_id: str) -> dict[str, Any]:
    settings = get_execution_settings()

    async def job(session: AsyncSession) -> dict[str, Any]:
        return await route_draft_async(session, uuid.UUID(task_id), settings)

    return _run(job)


@celery_app.task(name="chimera.execution.sweep_stale_approvals")  # type: ignore[untyped-decorator]
def sweep_stale_approvals_job() -> list[str]:
    settings = get_execution_settings()

    async def job(session: AsyncSession) -> list[uuid.UUID]:
        expired = await sweep_stale_approvals(session, settings)
        await session.commit()
        return expired

    return [str(i) for i in _run(job)]
