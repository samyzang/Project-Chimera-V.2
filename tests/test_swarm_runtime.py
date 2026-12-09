"""Runtime tests against PostgreSQL with the real ``AsyncPostgresSaver``."""

import base64
import json
import os
import uuid
from collections.abc import AsyncIterator
from typing import Any

import pytest
from pydantic import SecretStr
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from chimera.core.enums import AIUsePolicy, ApprovalStatus, TaskStatus, WorkloadStatus
from chimera.db.models import (
    Approval,
    LessonCandidate,
    SwarmConfig,
    TaskQueue,
    WorkloadProfile,
)
from chimera.swarm_architect.checkpoint import open_checkpointer, psycopg_conninfo
from chimera.swarm_architect.dry_run import dry_run
from chimera.swarm_architect.meta_agent import MetaAgent
from chimera.swarm_architect.registry import ModelRegistry, default_tool_registry
from chimera.swarm_architect.runtime import SwarmRuntime
from chimera.swarm_architect.versions import (
    approve_blueprint,
    recompile_workload,
    store_blueprint,
)
from test_swarm_support import FakeLLM, FakeMemory, ToolRecorder, template_blueprint

pytestmark = pytest.mark.postgres

KEY = SecretStr(base64.b64encode(b"k" * 32).decode())
SECRET_TEXT = "the quarterly numbers are 42"


def test_conninfo() -> None:
    assert psycopg_conninfo("postgresql+asyncpg://u:p@h:5432/d") == "postgresql://u:p@h:5432/d"


async def make_workload(session: AsyncSession, **kw: Any) -> WorkloadProfile:
    workload = WorkloadProfile(
        company="Acme",
        role="Engineer",
        employment_type="CONTRACT",
        status=WorkloadStatus.ACTIVE,
        ai_use_policy=AIUsePolicy.ALLOWED,
        allow_cloud_llm=True,
        **kw,
    )
    session.add(workload)
    await session.commit()
    return workload


async def store(
    session: AsyncSession, workload: WorkloadProfile, template_id: str, **params: Any
) -> SwarmConfig:
    bp = template_blueprint(template_id, **params)
    config = await store_blueprint(
        session,
        workload_id=workload.id,
        blueprint=bp,
        template_id=template_id,
        template_version=1,
        parameters=params,
        rationale="test",
        report=await dry_run(bp),
    )
    await session.commit()
    return config


async def make_task(
    session: AsyncSession, workload: WorkloadProfile, **input_data: Any
) -> uuid.UUID:
    task = TaskQueue(
        workload_id=workload.id,
        source="slack",
        input_data={"text": f"Status? ({SECRET_TEXT})", "reply_to": "slack:C1:t1", **input_data},
    )
    session.add(task)
    await session.commit()
    return task.id


class Env:
    def __init__(
        self,
        sessions: async_sessionmaker[AsyncSession],
        runtime: SwarmRuntime,
        recorder: ToolRecorder,
        llm: FakeLLM,
        memory: FakeMemory,
    ) -> None:
        self.sessions, self.runtime, self.recorder = sessions, runtime, recorder
        self.llm, self.memory = llm, memory

    async def decide(self, approval_id: uuid.UUID, decision: dict[str, Any]) -> None:
        """Record the decision exactly as the review API does."""
        from chimera.core.hitl import ApprovalDecision
        from chimera.execution_env.approvals import record_decision
        from chimera.execution_env.settings import ExecutionSettings

        async with self.sessions() as s:
            await record_decision(
                s, approval_id, ApprovalDecision.model_validate(decision), ExecutionSettings()
            )
            await s.commit()

    async def task(self, task_id: uuid.UUID) -> TaskQueue:
        async with self.sessions() as s:
            task = await s.get(TaskQueue, task_id)
            assert task is not None
            return task


@pytest.fixture
async def env(
    db_sessionmaker: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[Env]:
    monkeypatch.setenv("SLACK_BOT_TOKEN", "xoxb-test")
    recorder = ToolRecorder()
    tools = default_tool_registry().with_runner("slack_post", recorder)
    llm = FakeLLM()
    memory = FakeMemory(lessons=["Keep replies under 50 words."])
    async with open_checkpointer(os.environ["CHIMERA_DATABASE_URL"], key=KEY) as saver:
        runtime = SwarmRuntime(
            sessionmaker=db_sessionmaker,
            checkpointer=saver,
            models=ModelRegistry({"default": llm}),
            tools=tools,
            memory=memory,  # type: ignore[arg-type]
        )
        yield Env(db_sessionmaker, runtime, recorder, llm, memory)


async def test_start_edit_resume_delivers_once(env: Env) -> None:
    async with env.sessions() as s:
        workload = await make_workload(s)
        config = await store(s, workload, "single_agent", deliver_tool="slack_post")
        assert config.is_active and config.blueprint_approved
        task_id = await make_task(s, workload)

    result = await env.runtime.start(task_id)
    assert result.status is TaskStatus.NEEDS_HUMAN
    (approval_id,) = result.approval_ids
    task = await env.task(task_id)
    assert task.thread_id == f"swarm:{config.id}:{task_id}"
    assert task.confidence_score == pytest.approx(0.95)
    assert task.calibration_features is not None
    assert task.calibration_features["lessons_found"] == 1
    assert "Keep replies under 50 words." in env.llm.calls[0]["user"]

    async with env.sessions() as s:
        approval = await s.get(Approval, approval_id)
        assert approval is not None
        assert (approval.node_id, approval.status) == ("review", ApprovalStatus.PENDING)
        assert approval.payload["recipient"] == "slack:C1:t1"
        assert approval.payload["task_id"] == str(task_id)
        # Checkpoints are encrypted at rest.
        blobs = (await s.execute(text("SELECT type, blob FROM checkpoint_blobs"))).all()
        assert blobs and all(t.endswith("+aesgcm") for t, _ in blobs if t != "empty")
        assert not any(SECRET_TEXT.encode() in bytes(b) for _, b in blobs if b)

    assert env.recorder.calls == []
    await env.decide(
        approval_id, {"action": "edit", "edited_output": "Shipping Friday.", "minutes_spent": 2}
    )
    result = await env.runtime.resume(approval_id)
    assert result.status is TaskStatus.EXECUTED

    task = await env.task(task_id)
    assert task.human_approved and task.approved_at is not None
    assert task.material_edit is True
    assert task.human_minutes_spent == 2
    assert task.output_data is not None and task.output_data["final_output"] == "Shipping Friday."
    (call,) = env.recorder.calls
    assert (call.input, call.recipient, call.task_id) == (
        "Shipping Friday.",
        "slack:C1:t1",
        task_id,
    )
    # One edit is only a candidate: nothing reaches memory until corroborated.
    assert env.memory.retained == []
    async with env.sessions() as s:
        (candidate,) = (await s.scalars(select(LessonCandidate))).all()
        assert (candidate.task_id, candidate.origin_task_id) == (task_id, task_id)
        assert (candidate.removed, candidate.added) == ("draft output", "shipping friday .")
        assert candidate.promoted_at is None
    async with env.sessions() as s:
        approval = await s.get(Approval, approval_id)
        assert approval is not None and approval.status is ApprovalStatus.EDITED

    # A duplicate resume (e.g. a retried Celery job) changes nothing.
    again = await env.runtime.resume(approval_id)
    assert again.status is TaskStatus.EXECUTED
    assert len(env.recorder.calls) == 1


async def test_correction_policy_error_does_not_break_the_run(env: Env) -> None:
    env.memory.fail = True
    async with env.sessions() as s:
        workload = await make_workload(s)
        await store(s, workload, "single_agent", deliver_tool=None)
        task_id = await make_task(s, workload)
    (approval_id,) = (await env.runtime.start(task_id)).approval_ids
    await env.decide(approval_id, {"action": "edit", "edited_output": "Better."})
    result = await env.runtime.resume(approval_id)
    assert result.status is TaskStatus.APPROVED
    assert env.memory.retained == []


async def test_reject_and_needs_human(env: Env) -> None:
    env.llm.script["draft"] = {"output": "maybe", "self_confidence": 0.3}
    async with env.sessions() as s:
        workload = await make_workload(s)
        await store(s, workload, "single_agent", deliver_tool="slack_post")
        task_id = await make_task(s, workload)
    result = await env.runtime.start(task_id)
    assert result.status is TaskStatus.NEEDS_HUMAN
    await env.decide(result.approval_ids[0], {"action": "reject"})
    result = await env.runtime.resume(result.approval_ids[0])
    assert result.status is TaskStatus.REJECTED
    assert env.recorder.calls == []
    task = await env.task(task_id)
    assert task.human_approved is False


async def test_policy_error_fails_the_task(env: Env) -> None:
    async with env.sessions() as s:
        workload = await make_workload(s)
        workload.ai_use_policy = AIUsePolicy.PROHIBITED
        await s.commit()
        await store(s, workload, "single_agent")
        task_id = await make_task(s, workload)
    result = await env.runtime.start(task_id)
    assert result.status is TaskStatus.FAILED
    assert "DataPolicyError" in result.detail
    assert env.llm.calls == []


async def test_free_form_blueprint_waits_for_approval(env: Env) -> None:
    bp = template_blueprint("draft_critic")
    async with env.sessions() as s:
        workload = await make_workload(s)
        config = await store_blueprint(
            s,
            workload_id=workload.id,
            blueprint=bp,
            template_id=None,
            template_version=None,
            parameters=None,
            rationale="no template fits",
            report=await dry_run(bp),
        )
        await s.commit()
        assert not config.blueprint_approved and not config.is_active
        task_id = await make_task(s, workload)

    result = await env.runtime.start(task_id)
    assert result.status is TaskStatus.PENDING
    assert result.detail == "no active swarm"

    async with env.sessions() as s:
        await approve_blueprint(s, config.id)
        await s.commit()
    result = await env.runtime.start(task_id)
    assert result.status is TaskStatus.NEEDS_HUMAN


async def test_in_flight_threads_keep_their_version(env: Env) -> None:
    async with env.sessions() as s:
        workload = await make_workload(s)
        v1 = await store(s, workload, "single_agent", deliver_tool=None)
        first = await make_task(s, workload)
    (approval_id,) = (await env.runtime.start(first)).approval_ids

    async with env.sessions() as s:
        v2 = await store(s, workload, "plan_execute", deliver_tool=None)
        rows = (
            await s.scalars(select(SwarmConfig).where(SwarmConfig.workload_id == workload.id))
        ).all()
        assert {(c.version, c.is_active) for c in rows} == {(1, False), (2, True)}
        second = await make_task(s, workload)

    await env.decide(approval_id, {"action": "approve"})
    assert (await env.runtime.resume(approval_id)).status is TaskStatus.APPROVED
    assert (await env.task(first)).thread_id == f"swarm:{v1.id}:{first}"

    result = await env.runtime.start(second)
    assert result.status is TaskStatus.NEEDS_HUMAN
    task = await env.task(second)
    assert task.thread_id == f"swarm:{v2.id}:{second}"
    assert task.output_data is not None and task.output_data["trace"][0] == "plan"


async def test_recompile_stores_new_active_version(
    db_sessionmaker: async_sessionmaker[AsyncSession],
) -> None:
    params = {
        "swarm_name": "Acme replies",
        "summary": "Answers client questions.",
        "drafter_persona": "Writes crisp replies.",
        "critic_rubric": "Accurate and polite.",
    }
    llm = FakeLLM(
        queue=[
            {
                "use_template": True,
                "template_id": "draft_critic",
                "template_version": 1,
                "parameters_json": json.dumps(params),
                "rationale": "writing work",
            }
        ]
    )
    tools = default_tool_registry()
    async with db_sessionmaker() as s:
        workload = await make_workload(s)
        config = await recompile_workload(
            s, workload.id, meta_agent=MetaAgent(llm, tools=tools), tools=tools
        )
        await s.commit()
        assert (config.version, config.is_active, config.blueprint_approved) == (1, True, True)
        assert config.template_id == "draft_critic"
        assert config.tools_config["dry_run"]["uncovered"] == []
        assert config.tools_config["mermaid"].startswith("flowchart TD")


async def test_review_gate_keeps_hard_flags(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    """A swarm pause goes through the calibrated gate; a graph flag is never cleared."""
    from chimera.execution_env.review_gate import route_task
    from chimera.execution_env.settings import ExecutionSettings

    env.llm.script["draft"] = {
        "output": "",
        "self_confidence": 0.99,
        "needs_clarification": True,
        "question": "Which release branch?",
    }
    async with env.sessions() as s:
        workload = await make_workload(s)
        await store(s, workload, "single_agent", deliver_tool="slack_post")
        task_id = await make_task(s, workload)
    result = await env.runtime.start(task_id)
    assert result.status is TaskStatus.NEEDS_HUMAN
    # Even a gate that marks everything ready cannot clear the graph's flag.
    from chimera.execution_env import review_gate

    def always_ready(*_: Any, **__: Any) -> review_gate.RouteDecision:
        return review_gate.RouteDecision(
            route=review_gate.Route.READY_FOR_REVIEW,
            raw_score=1.0,
            calibrated=1.0,
            threshold=0.5,
            error_bound=0.01,
            n_labels=500,
            reason="",
        )

    monkeypatch.setattr(review_gate, "decide", always_ready)
    settings = ExecutionSettings()
    async with env.sessions() as s:
        task = await s.get(TaskQueue, task_id)
        assert task is not None
        await route_task(s, task, settings)
        await s.commit()
        assert task.status is TaskStatus.NEEDS_HUMAN
        approval = await s.get(Approval, result.approval_ids[0])
        assert approval is not None
        assert approval.payload["needs_human"] is True
        assert approval.payload["graph_needs_human"] is True
