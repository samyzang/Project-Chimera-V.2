"""Run swarm threads: start a task, pause at approvals, resume on the human's decision.

``start(task_id)`` runs a ``TaskQueue`` row on its workload's active
``SwarmConfig`` until the first ``human_approval`` interrupt, stores an
``Approval`` row for it and marks the task ``NEEDS_HUMAN`` until the review
gate routes it (``AWAITING_APPROVAL`` means "ready for review"). ``resume(approval_id)`` reads the
decision the API stored on that row and resumes the same thread with
``Command(resume={interrupt_id: decision})``. When the graph reaches ``END``
the task gets its outcome. A thread always resumes on the ``SwarmConfig`` it
started with, because its ``thread_id`` names that config.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from langgraph.types import Checkpointer, Command
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from chimera.core.config import Settings, get_settings
from chimera.core.enums import ApprovalStatus, TaskStatus
from chimera.core.errors import DataPolicyError, ExternalToolError
from chimera.core.hitl import ApprovalDecision
from chimera.core.policy import EngagementPolicy
from chimera.db.models import Approval, SwarmConfig, TaskQueue, WorkloadProfile
from chimera.execution_env.lessons import origin_of, promote_lessons, record_candidates
from chimera.execution_env.settings import ExecutionSettings, get_execution_settings
from chimera.integrations.hindsight_memory import SwarmMemory
from chimera.swarm_architect.blueprint import SwarmBlueprint
from chimera.swarm_architect.checkpoint import open_checkpointer
from chimera.swarm_architect.compiler import (
    CompileContext,
    SwarmGraph,
    SwarmState,
    as_state,
    compile_blueprint,
    initial_state,
    summarize_state,
)
from chimera.swarm_architect.registry import (
    ModelRegistry,
    ToolRegistry,
    default_model_registry,
    process_tool_registry,
)
from chimera.swarm_architect.settings import SwarmSettings, get_swarm_settings
from chimera.swarm_architect.versions import (
    active_config,
    config_id_from_thread,
    thread_id_for,
)

logger = logging.getLogger(__name__)

_DECISION_STATUS = {
    "approve": ApprovalStatus.APPROVED,
    "edit": ApprovalStatus.EDITED,
    "reject": ApprovalStatus.REJECTED,
}
_OPEN = (TaskStatus.AWAITING_APPROVAL, TaskStatus.NEEDS_HUMAN)
# The review API records the human's decision on the task (APPROVED/REJECTED)
# before queueing the resume, so those states may still be resumed. The
# interrupt-id check below stops a second resume of the same approval.
_RESUMABLE = (*_OPEN, TaskStatus.APPROVED, TaskStatus.REJECTED)


@dataclass
class RunResult:
    task_id: uuid.UUID
    status: TaskStatus
    approval_ids: list[uuid.UUID] = field(default_factory=list)
    detail: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "task_id": str(self.task_id),
            "status": self.status.value,
            "approval_ids": [str(a) for a in self.approval_ids],
            "detail": self.detail,
        }


class SwarmRuntime:
    def __init__(
        self,
        *,
        sessionmaker: async_sessionmaker[AsyncSession],
        checkpointer: Checkpointer,
        models: ModelRegistry,
        tools: ToolRegistry,
        memory: SwarmMemory | None = None,
        settings: Settings | None = None,
        swarm_settings: SwarmSettings | None = None,
        execution_settings: ExecutionSettings | None = None,
    ) -> None:
        self._sessions = sessionmaker
        self._checkpointer = checkpointer
        self._models = models
        self._tools = tools
        self._memory = memory
        self._settings = settings or get_settings()
        self._swarm = swarm_settings or get_swarm_settings()
        self._execution = execution_settings or get_execution_settings()

    # ---------------------------------------------------------------- helpers
    def _graph(self, blueprint: SwarmBlueprint, policy: EngagementPolicy) -> SwarmGraph:
        ctx = CompileContext(
            blueprint=blueprint,
            policy=policy,
            models=self._models,
            tools=self._tools,
            # Confidence routing is the calibrated review gate's job (execution_env),
            # applied after each interrupt; the graph flags only hard reasons
            # (clarification requests, failed verification, missing confidence).
            hitl_threshold=0.0,
        )
        return compile_blueprint(ctx, checkpointer=self._checkpointer)

    def _run_config(self, thread_id: str) -> Any:
        return {
            "configurable": {"thread_id": thread_id},
            "recursion_limit": self._swarm.swarm_recursion_limit,
        }

    async def _lessons(self, policy: EngagementPolicy, task: TaskQueue) -> list[str]:
        if self._memory is None:
            return []
        query = f"{task.task_type or task.source or 'task'}: {str(task.input_data)[:1000]}"
        try:
            return await self._memory.recall_guidance(policy, query)
        except ExternalToolError as exc:
            logger.warning("swarm: recall failed for task %s: %s", task.id, exc)
            return []

    # ------------------------------------------------------------------ start
    async def start(self, task_id: uuid.UUID) -> RunResult:
        async with self._sessions() as session:
            task = await session.get(TaskQueue, task_id, with_for_update=True)
            if task is None:
                raise LookupError(f"task {task_id} not found")
            if task.status is not TaskStatus.PENDING:
                return RunResult(task.id, task.status, detail="task already started")
            workload = await session.get(WorkloadProfile, task.workload_id)
            assert workload is not None
            config = await active_config(session, task.workload_id)
            if config is None or not config.blueprint_approved:
                detail = "no active swarm" if config is None else "swarm blueprint not approved"
                return RunResult(task.id, task.status, detail=detail)
            policy = EngagementPolicy.from_workload(workload)
            thread_id = thread_id_for(config.id, task.id)
            lessons = await self._lessons(policy, task)
            state = initial_state(
                task_id=task.id,
                workload_id=workload.id,
                task_input=task.input_data,
                lessons=lessons,
            )
            features = {"lessons_found": len(lessons), "swarm_config_version": config.version}
            blueprint = SwarmBlueprint.model_validate(config.langgraph_json)
            task.thread_id = thread_id
            task.status = TaskStatus.RUNNING
            await session.commit()

        return await self._advance(task_id, thread_id, blueprint, policy, state, features)

    # ----------------------------------------------------------------- resume
    async def resume(self, approval_id: uuid.UUID) -> RunResult:
        async with self._sessions() as session:
            approval = await session.get(Approval, approval_id, with_for_update=True)
            if approval is None:
                raise LookupError(f"approval {approval_id} not found")
            if approval.decision is None:
                raise ValueError(f"approval {approval_id} has no decision yet")
            decision = ApprovalDecision.model_validate(approval.decision)
            task = await session.get(TaskQueue, approval.task_id, with_for_update=True)
            assert task is not None
            if task.status not in _RESUMABLE:
                return RunResult(task.id, task.status, detail="task is not awaiting approval")
            config = await session.get(SwarmConfig, config_id_from_thread(approval.thread_id))
            workload = await session.get(WorkloadProfile, task.workload_id)
            assert config is not None and workload is not None
            policy = EngagementPolicy.from_workload(workload)
            blueprint = SwarmBlueprint.model_validate(config.langgraph_json)
            graph = self._graph(blueprint, policy)
            snapshot = await graph.aget_state(self._run_config(approval.thread_id))
            if approval.interrupt_id not in {i.id for i in snapshot.interrupts}:
                return RunResult(task.id, task.status, detail="approval already resumed")

            if approval.status is ApprovalStatus.PENDING:
                approval.status = _DECISION_STATUS[decision.action]
            approval.decided_at = approval.decided_at or datetime.now(UTC)
            draft = str(approval.payload.get("draft", ""))
            edited = decision.final_output
            # The review API has already recorded review minutes and whether the edit
            # was material (a disclosure label alone is not). Fall back only when a
            # decision arrived some other way.
            if task.material_edit is None and decision.action != "reject":
                task.material_edit = edited is not None and edited.strip() != draft.strip()
            material = bool(task.material_edit)
            review = blueprint.node(approval.node_id).purpose == "review"
            # The human's own text, without a disclosure label the API may have added.
            human_edit = (task.output_data or {}).get("human_edit")
            corrected = human_edit if isinstance(human_edit, str) else edited
            origin, task_type = origin_of(task.id, task.input_data), task.task_type
            thread_id, interrupt_id, task_id = approval.thread_id, approval.interrupt_id, task.id
            task.status = TaskStatus.RUNNING
            await session.commit()

        if material and review and corrected is not None:
            await self._record_correction(
                policy,
                task_id=task_id,
                origin_task_id=origin,
                task_type=task_type,
                draft=draft,
                corrected=corrected,
                note=decision.note,
            )
        command: Command[Any] = Command(resume={interrupt_id: decision.model_dump(mode="json")})
        return await self._advance(task_id, thread_id, blueprint, policy, command, {})

    async def _record_correction(
        self,
        policy: EngagementPolicy,
        *,
        task_id: uuid.UUID,
        origin_task_id: uuid.UUID,
        task_type: str | None,
        draft: str,
        corrected: str,
        note: str | None,
    ) -> None:
        """Record the correction as lesson candidates; retain only corroborated lessons.

        A single edit never reaches memory (see ``chimera.execution_env.lessons``).
        Failures here never stop the run.
        """
        try:
            async with self._sessions() as session:
                keys = await record_candidates(
                    session,
                    workload_id=policy.workload_id,
                    task_id=task_id,
                    origin_task_id=origin_task_id,
                    task_type=task_type,
                    draft=draft,
                    corrected=corrected,
                    note=note,
                    settings=self._execution,
                )
                await session.commit()
                if keys and self._memory is not None:
                    await promote_lessons(session, self._memory, policy, keys, self._execution)
        except (DataPolicyError, ExternalToolError, SQLAlchemyError) as exc:
            logger.warning("swarm: correction for task %s not recorded: %s", task_id, exc)

    # ---------------------------------------------------------------- advance
    async def _advance(
        self,
        task_id: uuid.UUID,
        thread_id: str,
        blueprint: SwarmBlueprint,
        policy: EngagementPolicy,
        payload: SwarmState | Command[Any],
        features: dict[str, Any],
    ) -> RunResult:
        run_config = self._run_config(thread_id)
        try:
            graph = self._graph(blueprint, policy)
            await graph.ainvoke(payload, run_config, version="v2")
            snapshot = await graph.aget_state(run_config)
        except Exception as exc:
            logger.exception("swarm: task %s failed", task_id)
            return await self._fail(task_id, f"{type(exc).__name__}: {exc}")
        state = as_state(snapshot.values)
        async with self._sessions() as session:
            task = await session.get(TaskQueue, task_id, with_for_update=True)
            assert task is not None
            task.output_data = summarize_state(state)
            task.confidence_score = state.get("confidence")
            task.calibration_features = {
                **(task.calibration_features or {}),
                **features,
                "self_confidence": state.get("confidence"),
                "verifier_verdict": state.get("verdict"),
                "revisions": sum(state.get("visits", {}).values()),
            }
            if snapshot.interrupts:
                approvals = await self._store_interrupts(session, task, thread_id, snapshot)
                # Fail safe: every draft starts flagged for full review. The calibrated
                # review gate (chimera.execution.route_draft, queued by the swarm jobs)
                # may then mark it ready for review; it never skips the approval.
                task.status = TaskStatus.NEEDS_HUMAN
                await session.commit()
                return RunResult(task.id, task.status, [a.id for a in approvals])
            self._finish(task, state)
            await session.commit()
            return RunResult(task.id, task.status, detail=state.get("outcome", ""))

    async def _store_interrupts(
        self, session: AsyncSession, task: TaskQueue, thread_id: str, snapshot: Any
    ) -> list[Approval]:
        approvals = []
        for intr in snapshot.interrupts:
            existing = await session.scalar(
                select(Approval).where(Approval.interrupt_id == intr.id)
            )
            if existing is None:
                existing = Approval(
                    task_id=task.id,
                    thread_id=thread_id,
                    interrupt_id=intr.id,
                    node_id=str(intr.value["node_id"]),
                    payload=intr.value,
                    status=ApprovalStatus.PENDING,
                )
                session.add(existing)
                await session.flush()
            approvals.append(existing)
        return approvals

    @staticmethod
    def _finish(task: TaskQueue, state: SwarmState) -> None:
        outcome = state.get("outcome")
        if outcome == "approved":
            task.human_approved = True
            task.approved_at = datetime.now(UTC)
            delivered = any(e.get("external_write") for e in state.get("effects", {}).values())
            task.status = TaskStatus.EXECUTED if delivered else TaskStatus.APPROVED
        elif outcome in ("rejected", "needs_clarification"):
            task.status = TaskStatus.REJECTED
        else:
            task.status = TaskStatus.FAILED

    async def _fail(self, task_id: uuid.UUID, error: str) -> RunResult:
        async with self._sessions() as session:
            task = await session.get(TaskQueue, task_id, with_for_update=True)
            assert task is not None
            task.status = TaskStatus.FAILED
            task.output_data = {**(task.output_data or {}), "error": error[:2000]}
            await session.commit()
            return RunResult(task.id, task.status, detail=error)


@asynccontextmanager
async def open_runtime(
    *,
    settings: Settings | None = None,
    models: ModelRegistry | None = None,
    tools: ToolRegistry | None = None,
    memory: SwarmMemory | None = None,
) -> AsyncIterator[SwarmRuntime]:
    """A runtime with its own engine and Postgres checkpointer (one per worker job)."""
    settings = settings or get_settings()
    swarm = get_swarm_settings()
    engine = create_async_engine(settings.database_url, poolclass=NullPool)
    try:
        async with open_checkpointer(
            settings.database_url, key=swarm.swarm_checkpoint_key
        ) as saver:
            yield SwarmRuntime(
                sessionmaker=async_sessionmaker(engine, expire_on_commit=False),
                checkpointer=saver,
                models=models or default_model_registry(settings),
                tools=tools or process_tool_registry(),
                memory=memory,
                settings=settings,
                swarm_settings=swarm,
            )
    finally:
        await engine.dispose()
