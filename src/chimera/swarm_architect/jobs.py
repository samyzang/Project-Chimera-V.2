"""Celery jobs for Module 3: start and resume swarm threads, recompile a swarm.

Each job runs its own event loop with its own engine and checkpointer, so
nothing async is shared between jobs.
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from typing import Any

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from chimera.core.config import Settings, get_settings
from chimera.core.errors import DataPolicyError
from chimera.core.hitl import RESUME_TASK, START_TASK
from chimera.core.llm import AnthropicLLM
from chimera.integrations.hindsight_memory import SwarmMemory
from chimera.swarm_architect.meta_agent import MetaAgent, MetaAgentError
from chimera.swarm_architect.registry import process_tool_registry
from chimera.swarm_architect.runtime import open_runtime
from chimera.swarm_architect.versions import recompile_workload
from chimera.workers.celery_app import celery_app

logger = logging.getLogger(__name__)

RECOMPILE_TASK = "chimera.swarm.recompile"
ROUTE_DRAFT_TASK = "chimera.execution.route_draft"
_PAUSED = ("AWAITING_APPROVAL", "NEEDS_HUMAN")


def _route_if_paused(result: dict[str, Any]) -> dict[str, Any]:
    """Hand a paused run to the calibrated review gate (Module 4)."""
    if result.get("status") in _PAUSED:
        celery_app.send_task(ROUTE_DRAFT_TASK, args=[str(result["task_id"])])
    return result


def _install_runners() -> None:
    from chimera.execution_env.delivery import install_delivery_runners
    from chimera.execution_env.tool_runners import install_tool_runners

    install_delivery_runners()
    install_tool_runners()


def _memory(settings: Settings) -> SwarmMemory | None:
    """Long-term memory, or None when Hindsight is switched off."""
    return SwarmMemory(settings) if settings.hindsight_enabled else None


async def _close(memory: SwarmMemory | None) -> None:
    if memory is not None:
        await _close(memory)


async def start_swarm(task_id: uuid.UUID) -> dict[str, Any]:
    _install_runners()
    settings = get_settings()
    memory = _memory(settings)
    try:
        async with open_runtime(settings=settings, memory=memory) as runtime:
            return (await runtime.start(task_id)).as_dict()
    finally:
        await _close(memory)


async def resume_swarm(approval_id: uuid.UUID) -> dict[str, Any]:
    _install_runners()
    settings = get_settings()
    memory = _memory(settings)
    try:
        async with open_runtime(settings=settings, memory=memory) as runtime:
            return (await runtime.resume(approval_id)).as_dict()
    finally:
        await _close(memory)


async def recompile_swarm(workload_id: uuid.UUID) -> dict[str, Any]:
    settings = get_settings()
    engine = create_async_engine(settings.database_url, poolclass=NullPool)
    memory = _memory(settings)
    tools = process_tool_registry()
    meta = MetaAgent(AnthropicLLM(settings), tools=tools, memory=memory)
    try:
        async with async_sessionmaker(engine, expire_on_commit=False)() as session:
            try:
                config = await recompile_workload(
                    session, workload_id, meta_agent=meta, tools=tools
                )
            except (DataPolicyError, MetaAgentError) as exc:
                logger.warning("swarm recompile for %s blocked: %s", workload_id, exc)
                return {"workload_id": str(workload_id), "status": "blocked", "detail": str(exc)}
            await session.commit()
            return {
                "workload_id": str(workload_id),
                "status": "active" if config.is_active else "awaiting_blueprint_approval",
                "swarm_config_id": str(config.id),
                "version": config.version,
                "template_id": config.template_id,
            }
    finally:
        await _close(memory)
        await engine.dispose()


@celery_app.task(name=START_TASK)  # type: ignore[untyped-decorator]
def start_swarm_job(task_id: str) -> dict[str, Any]:
    """Run a task on its workload's active swarm until the first human approval."""
    return _route_if_paused(asyncio.run(start_swarm(uuid.UUID(task_id))))


@celery_app.task(name=RESUME_TASK)  # type: ignore[untyped-decorator]
def resume_swarm_job(approval_id: str) -> dict[str, Any]:
    """Resume a paused thread with the decision stored on the ``Approval`` row."""
    return _route_if_paused(asyncio.run(resume_swarm(uuid.UUID(approval_id))))


@celery_app.task(name=RECOMPILE_TASK)  # type: ignore[untyped-decorator]
def recompile_swarm_job(workload_id: str) -> dict[str, Any]:
    """Design a new swarm version with the Meta-Agent; new threads use it once active."""
    return asyncio.run(recompile_swarm(uuid.UUID(workload_id)))
