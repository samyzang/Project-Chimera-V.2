"""Answering a swarm's clarification question re-runs the task with the answer."""

from __future__ import annotations

import os
import uuid
from collections.abc import AsyncIterator
from datetime import datetime
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from chimera.core.enums import (
    AIUsePolicy,
    ApprovalStatus,
    EmploymentType,
    TaskStatus,
    WorkloadStatus,
)
from chimera.core.hitl import START_TASK
from chimera.db.models import Approval, TaskQueue, WorkloadProfile
from chimera.execution_env.approvals import InvalidDecisionError, record_answer
from chimera.execution_env.review_gate import route_task
from chimera.execution_env.settings import ExecutionSettings
from chimera.swarm_architect.checkpoint import open_checkpointer
from chimera.swarm_architect.registry import ModelRegistry, default_tool_registry
from chimera.swarm_architect.runtime import SwarmRuntime
from test_swarm_runtime import KEY, make_task, store
from test_swarm_runtime import make_workload as make_swarm_workload
from test_swarm_support import FakeLLM, FakeMemory, ToolRecorder

pytestmark = pytest.mark.postgres

Sent = list[tuple[str, list[str]]]
QUESTION = "Which release branch should the fix go to?"


@pytest.fixture
def sent(monkeypatch: pytest.MonkeyPatch) -> Sent:
    calls: Sent = []

    class Job:
        id = "job-1"

    def fake(name: str, args: list[str]) -> Job:
        calls.append((name, args))
        return Job()

    monkeypatch.setattr("chimera.api.deps.celery_app.send_task", fake)
    return calls


async def make_question(
    session: AsyncSession, *, purpose: str = "clarification", **input_data: Any
) -> tuple[TaskQueue, Approval]:
    workload = WorkloadProfile(
        company="Acme",
        role="QA",
        employment_type=EmploymentType.CONTRACT,
        status=WorkloadStatus.ACTIVE,
        ai_use_policy=AIUsePolicy.ALLOWED,
    )
    session.add(workload)
    await session.flush()
    task = TaskQueue(
        workload_id=workload.id,
        source="slack",
        task_type="slack_reply",
        status=TaskStatus.NEEDS_HUMAN,
        input_data={
            "text": "Please fix the login bug.",
            "external_id": "C1:1.1",
            "reply_to": "C1:1.1",
            "untrusted": True,
            **input_data,
        },
    )
    session.add(task)
    await session.flush()
    approval = Approval(
        task_id=task.id,
        thread_id=f"thread-{task.id}",
        interrupt_id=f"int-{task.id}",
        node_id="clarify",
        payload={
            "draft": QUESTION,
            "recipient": None,
            "action": "answer the agent's question (nothing is sent)",
            "needs_human": True,
            "reason": "the agent asked for clarification",
            "purpose": purpose,
        },
    )
    session.add(approval)
    await session.commit()
    return task, approval


async def test_answer_records_audit_and_queues_rerun(
    api_client: AsyncClient, session: AsyncSession, sent: Sent
) -> None:
    task, approval = await make_question(session)
    (item,) = (await api_client.get("/approvals")).json()["items"]
    assert item["purpose"] == "clarification" and item["draft"] == QUESTION

    response = await api_client.post(
        f"/approvals/{approval.id}/answer",
        json={"answer": "  release/2.4  ", "answered_by": "sam", "minutes_spent": 1.5},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    rerun_id = uuid.UUID(body["rerun_task_id"])
    assert (body["status"], body["task_status"], body["rerun_queued"]) == (
        "APPROVED",
        "REJECTED",
        True,
    )
    assert sent == [(START_TASK, [str(rerun_id)])]

    await session.refresh(approval)
    await session.refresh(task)
    assert approval.status is ApprovalStatus.APPROVED and approval.decided_at is not None
    assert approval.decision is not None
    assert approval.decision["note"] == "release/2.4"
    assert approval.decision["answered_by"] == "sam"
    assert task.status is TaskStatus.REJECTED and not task.human_approved
    assert task.human_minutes_spent == 1.5
    assert task.output_data is not None
    audit = task.output_data["clarification"]
    assert audit["question"] == QUESTION and audit["answer"] == "release/2.4"
    assert audit["answered_by"] == "sam"
    answered_at = datetime.fromisoformat(body["answered_at"].replace("Z", "+00:00"))
    assert datetime.fromisoformat(audit["answered_at"]) == answered_at
    assert audit["rerun_task_id"] == str(rerun_id)

    rerun = await session.get(TaskQueue, rerun_id)
    assert rerun is not None
    assert rerun.status is TaskStatus.PENDING
    assert (rerun.workload_id, rerun.source, rerun.task_type) == (
        task.workload_id,
        "slack",
        "slack_reply",
    )
    data = rerun.input_data
    # Same inbound message and the reply target fixed at ingest; the answer cannot move it.
    assert data["text"] == "Please fix the login bug." and data["reply_to"] == "C1:1.1"
    assert data["untrusted"] is True
    assert "external_id" not in data and data["origin_external_id"] == "C1:1.1"
    assert data["origin_task_id"] == str(task.id) and data["rerun_of"] == str(task.id)
    ((qa),) = data["clarifications"]
    assert (qa["question"], qa["answer"], qa["answered_by"]) == (QUESTION, "release/2.4", "sam")

    again = await api_client.post(f"/approvals/{approval.id}/answer", json={"answer": "x"})
    assert again.status_code == 409


async def test_answer_refuses_reviews_empty_answers_and_unknown_ids(
    api_client: AsyncClient, session: AsyncSession, sent: Sent
) -> None:
    _, review = await make_question(session, purpose="review")
    response = await api_client.post(f"/approvals/{review.id}/answer", json={"answer": "yes"})
    assert response.status_code == 422 and "not a question" in response.text
    _, question = await make_question(session)
    blank = await api_client.post(f"/approvals/{question.id}/answer", json={"answer": "   "})
    assert blank.status_code == 422
    missing = await api_client.post(f"/approvals/{uuid.uuid4()}/answer", json={"answer": "x"})
    assert missing.status_code == 404
    assert sent == []
    rows = (await session.scalars(select(TaskQueue))).all()
    assert len(rows) == 2  # no re-run was created


async def test_answer_rounds_are_capped(session: AsyncSession) -> None:
    earlier = [{"question": "q", "answer": "a"}] * 2
    _, approval = await make_question(session, clarifications=earlier, origin_task_id="o-1")
    settings = ExecutionSettings(clarification_max_rounds=3)
    result = await record_answer(
        session, approval.id, answer="third", answered_by="owner", settings=settings
    )
    assert len(result.rerun.input_data["clarifications"]) == 3
    assert result.rerun.input_data["origin_task_id"] == "o-1"
    await session.commit()

    _, capped = await make_question(session, clarifications=earlier * 2)
    with pytest.raises(InvalidDecisionError, match="limit 3"):
        await record_answer(
            session, capped.id, answer="again", answered_by="owner", settings=settings
        )


# --- end to end with the swarm runtime --------------------------------------------


@pytest.fixture
async def runtime(
    db_sessionmaker: async_sessionmaker[AsyncSession],
) -> AsyncIterator[tuple[SwarmRuntime, FakeLLM]]:
    def responder(node: str, user: str, _schema: Any) -> dict[str, Any] | None:
        if node != "draft":
            return None
        if "release/2.4" in user:
            return {"output": "Fixed on release/2.4.", "self_confidence": 0.99}
        return {
            "output": "",
            "self_confidence": 0.99,
            "needs_clarification": True,
            "question": QUESTION,
        }

    llm = FakeLLM(responder=responder)
    tools = default_tool_registry().with_runner("slack_post", ToolRecorder())
    async with open_checkpointer(os.environ["CHIMERA_DATABASE_URL"], key=KEY) as saver:
        yield (
            SwarmRuntime(
                sessionmaker=db_sessionmaker,
                checkpointer=saver,
                models=ModelRegistry({"default": llm}),
                tools=tools,
                memory=FakeMemory(),  # type: ignore[arg-type]
            ),
            llm,
        )


async def test_rerun_draft_starts_needs_human_and_is_gated_again(
    db_sessionmaker: async_sessionmaker[AsyncSession],
    runtime: tuple[SwarmRuntime, FakeLLM],
) -> None:
    rt, llm = runtime
    async with db_sessionmaker() as s:
        workload = await make_swarm_workload(s)
        await store(s, workload, "single_agent", deliver_tool="slack_post")
        task_id = await make_task(s, workload)

    first = await rt.start(task_id)
    assert first.status is TaskStatus.NEEDS_HUMAN
    (question_id,) = first.approval_ids
    async with db_sessionmaker() as s:
        question = await s.get(Approval, question_id)
        assert question is not None and question.payload["purpose"] == "clarification"
        result = await record_answer(
            s, question_id, answer="release/2.4", answered_by="owner", settings=ExecutionSettings()
        )
        await s.commit()
        rerun_id = result.rerun.id

    second = await rt.start(rerun_id)
    assert second.status is TaskStatus.NEEDS_HUMAN
    (review_id,) = second.approval_ids
    # The re-run saw the question and the answer in its task input.
    assert "release/2.4" in llm.calls_for("draft")[-1]["user"]
    async with db_sessionmaker() as s:
        review = await s.get(Approval, review_id)
        assert review is not None
        assert review.payload["purpose"] == "review"
        assert review.payload["draft"] == "Fixed on release/2.4."
        assert review.payload["recipient"] == "slack:C1:t1"  # fixed at ingest
        rerun = await s.get(TaskQueue, rerun_id)
        assert rerun is not None
        # The review gate routes the fresh draft again and starts strict.
        decision = await route_task(s, rerun, ExecutionSettings())
        await s.commit()
        assert decision is not None and rerun.status is TaskStatus.NEEDS_HUMAN
        original = await s.get(TaskQueue, task_id)
        assert original is not None and original.status is TaskStatus.REJECTED
