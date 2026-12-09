"""Immutable, versioned ``SwarmConfig`` rows.

Every recompile inserts a new version; existing rows are never edited except
for the ``is_active`` / ``blueprint_approved`` flags. Only the active version
is used for *new* threads; a running thread keeps the version it started with
(its ``thread_id`` names the ``SwarmConfig`` id).
"""

from __future__ import annotations

import json
import uuid
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from chimera.core.errors import ChimeraError
from chimera.core.policy import EngagementPolicy
from chimera.db.models import Opportunity, SwarmConfig, TaskQueue, WorkloadProfile
from chimera.swarm_architect.blueprint import SwarmBlueprint, to_mermaid
from chimera.swarm_architect.dry_run import DryRunReport, dry_run
from chimera.swarm_architect.meta_agent import MetaAgent, WorkloadBrief
from chimera.swarm_architect.registry import ToolRegistry

_BRIEF_TASKS = 5


class BlueprintNotApprovedError(ChimeraError):
    """A free-form blueprint must be approved by a human before it can run."""


def thread_id_for(config_id: uuid.UUID, task_id: uuid.UUID) -> str:
    return f"swarm:{config_id}:{task_id}"


def config_id_from_thread(thread_id: str) -> uuid.UUID:
    prefix, config_id, _task = thread_id.split(":")
    if prefix != "swarm":
        raise ValueError(f"not a swarm thread id: {thread_id!r}")
    return uuid.UUID(config_id)


async def active_config(session: AsyncSession, workload_id: uuid.UUID) -> SwarmConfig | None:
    result = await session.execute(
        select(SwarmConfig)
        .where(SwarmConfig.workload_id == workload_id, SwarmConfig.is_active.is_(True))
        .order_by(SwarmConfig.version.desc())
        .limit(1)
    )
    return result.scalar_one_or_none()


async def _activate(session: AsyncSession, config: SwarmConfig) -> None:
    await session.execute(
        update(SwarmConfig)
        .where(SwarmConfig.workload_id == config.workload_id, SwarmConfig.id != config.id)
        .values(is_active=False)
    )
    config.is_active = True


async def store_blueprint(
    session: AsyncSession,
    *,
    workload_id: uuid.UUID,
    blueprint: SwarmBlueprint,
    template_id: str | None,
    template_version: int | None,
    parameters: dict[str, Any] | None,
    rationale: str,
    report: DryRunReport,
) -> SwarmConfig:
    """Insert the next version. Vetted templates go live; free-form waits for approval."""
    current = await session.scalar(
        select(func.max(SwarmConfig.version)).where(SwarmConfig.workload_id == workload_id)
    )
    vetted = template_id is not None and report.ok
    config = SwarmConfig(
        workload_id=workload_id,
        version=(current or 0) + 1,
        is_active=False,
        langgraph_json=blueprint.model_dump(mode="json"),
        template_id=template_id,
        template_version=template_version,
        blueprint_approved=vetted,
        tools_config={
            "tools": [t.id for t in blueprint.tools],
            "parameters": parameters,
            "rationale": rationale,
            "mermaid": to_mermaid(blueprint),
            "dry_run": report.model_dump(),
        },
    )
    session.add(config)
    await session.flush()
    if vetted:
        await _activate(session, config)
    return config


async def approve_blueprint(session: AsyncSession, config_id: uuid.UUID) -> SwarmConfig:
    """Record the human's approval of a blueprint and make it the active version."""
    config = await session.get(SwarmConfig, config_id, with_for_update=True)
    if config is None:
        raise LookupError(f"swarm config {config_id} not found")
    report = config.tools_config.get("dry_run") or {}
    if report.get("errors", ["no dry run"]) or report.get("uncovered"):
        raise BlueprintNotApprovedError("blueprint failed its dry run; it cannot be approved")
    config.blueprint_approved = True
    await _activate(session, config)
    return config


async def load_brief(session: AsyncSession, workload: WorkloadProfile) -> WorkloadBrief:
    """Assemble what the Meta-Agent sees: the posting it was won from and recent tasks."""
    posting = await session.scalar(
        select(Opportunity).where(Opportunity.workload_id == workload.id).limit(1)
    )
    tasks = await session.scalars(
        select(TaskQueue)
        .where(TaskQueue.workload_id == workload.id)
        .order_by(TaskQueue.created_at.desc())
        .limit(_BRIEF_TASKS)
    )
    return WorkloadBrief(
        company=workload.company,
        role=workload.role,
        employment_type=workload.employment_type,
        job_description=(posting.translated_text or posting.original_text) if posting else "",
        onboarding_documents="",
        initial_tasks=[json.dumps(t.input_data, default=str)[:2000] for t in tasks],
    )


async def recompile_workload(
    session: AsyncSession,
    workload_id: uuid.UUID,
    *,
    meta_agent: MetaAgent,
    tools: ToolRegistry,
) -> SwarmConfig:
    """Design, dry-run and store a new swarm version. Running threads are unaffected."""
    workload = await session.get(WorkloadProfile, workload_id)
    if workload is None:
        raise LookupError(f"workload {workload_id} not found")
    policy = EngagementPolicy.from_workload(workload)
    design = await meta_agent.design(await load_brief(session, workload), policy)
    report = await dry_run(design.blueprint, tools=tools)
    return await store_blueprint(
        session,
        workload_id=workload_id,
        blueprint=design.blueprint,
        template_id=design.template_id,
        template_version=design.template_version,
        parameters=design.parameters,
        rationale=design.rationale,
        report=report,
    )
