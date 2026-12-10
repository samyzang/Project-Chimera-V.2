"""Corroborated lessons: one reviewer edit never becomes memory."""

from __future__ import annotations

import os
import uuid
from collections.abc import AsyncIterator
from typing import Any

import pytest
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from chimera.core.config import Settings
from chimera.core.enums import AIUsePolicy, TaskStatus
from chimera.core.errors import DataPolicyError, ExternalToolError
from chimera.core.policy import EngagementPolicy
from chimera.db.models import LessonCandidate, TaskQueue, WorkloadProfile
from chimera.execution_env.lessons import (
    Change,
    correction_changes,
    lesson_text,
    origin_of,
    promote_lessons,
    record_candidates,
)
from chimera.execution_env.settings import ExecutionSettings
from chimera.integrations.hindsight_memory import SwarmMemory, bank_id_for
from chimera.swarm_architect.checkpoint import open_checkpointer
from chimera.swarm_architect.registry import ModelRegistry, default_tool_registry
from chimera.swarm_architect.runtime import SwarmRuntime
from test_swarm_runtime import KEY, make_task, store
from test_swarm_runtime import make_workload as make_swarm_workload
from test_swarm_support import FakeLLM, FakeMemory, ToolRecorder

SETTINGS = ExecutionSettings()
DRAFT = "Hi team, the build is green and we ship Friday."
EDITED = "Hello team, the build is green and we ship Friday."

# --- normalisation (no database) ----------------------------------------------


def test_changes_are_normalised() -> None:
    (change,) = correction_changes(DRAFT, EDITED, None, max_chars=500)
    assert (change.kind, change.removed, change.added) == ("edit", "hi", "hello")
    # The same change in another task, with different case and spacing, agrees.
    (other,) = correction_changes("HI   all, done.", "hello all, done.", None, max_chars=500)
    assert other.key == change.key


def test_case_whitespace_punctuation_and_rewrites_are_not_lessons() -> None:
    assert correction_changes(DRAFT, DRAFT.upper() + "  ", None, max_chars=500) == []
    assert correction_changes("Done.", "Done!", None, max_chars=500) == []
    rewrite = "A completely different and much longer reply. " * 20
    assert correction_changes("ok", rewrite, None, max_chars=500) == []


def test_notes_are_candidates_too() -> None:
    a = correction_changes("x", "x", "Too formal!", max_chars=500)
    b = correction_changes("y", "y", "  too   FORMAL !", max_chars=500)
    assert [c.kind for c in a] == ["note"] and a[0].key == b[0].key


def test_lesson_text_holds_only_the_change() -> None:
    assert lesson_text(Change("edit", "hi", "hello"), 3).endswith('replace "hi" with "hello".')
    assert lesson_text(Change("edit", "", "thanks !"), 3).endswith('add "thanks !".')
    assert lesson_text(Change("edit", "asap", ""), 4).endswith('remove "asap".')
    assert "3 independent" in lesson_text(Change("note", "", "too formal !"), 3)


def test_origin_of() -> None:
    task, origin = uuid.uuid4(), uuid.uuid4()
    assert origin_of(task, {"origin_task_id": str(origin)}) == origin
    assert origin_of(task, {"origin_task_id": "not-a-uuid"}) == task
    assert origin_of(task, None) == task


def test_corroboration_can_never_be_one() -> None:
    with pytest.raises(ValidationError):
        ExecutionSettings(lesson_min_corroborations=1)
    assert ExecutionSettings().lesson_min_corroborations == 3


# --- candidates and promotion (PostgreSQL) -------------------------------------------


class Memory:
    def __init__(self, error: Exception | None = None) -> None:
        self.error = error
        self.retained: list[dict[str, Any]] = []

    async def record_lesson(self, policy: EngagementPolicy, **kwargs: Any) -> None:
        if self.error is not None:
            raise self.error
        self.retained.append({"workload_id": policy.workload_id, **kwargs})


async def _workload(session: AsyncSession) -> tuple[uuid.UUID, EngagementPolicy]:
    workload = WorkloadProfile(
        company="Acme",
        role="Eng",
        employment_type="CONTRACT",
        ai_use_policy=AIUsePolicy.ALLOWED,
        allow_cloud_llm=True,
    )
    session.add(workload)
    await session.commit()
    # Plain values: promotion rolls back to release its locks, which expires ORM objects.
    return workload.id, EngagementPolicy.from_workload(workload)


async def _correct(
    session: AsyncSession,
    workload_id: uuid.UUID,
    *,
    origin: uuid.UUID | None = None,
    draft: str = DRAFT,
    edited: str = EDITED,
    note: str | None = None,
) -> list[str]:
    task_id = uuid.uuid4()
    session.add(TaskQueue(id=task_id, workload_id=workload_id, input_data={}))
    await session.flush()
    keys = await record_candidates(
        session,
        workload_id=workload_id,
        task_id=task_id,
        origin_task_id=origin or task_id,
        task_type="slack_reply",
        draft=draft,
        corrected=edited,
        note=note,
        settings=SETTINGS,
    )
    await session.commit()
    return keys


@pytest.mark.postgres
async def test_single_uncorroborated_edit_is_not_retained(session: AsyncSession) -> None:
    workload, policy = await _workload(session)
    memory = Memory()
    keys = await _correct(session, workload, note="Greet warmly")
    assert keys == []
    assert await promote_lessons(session, memory, policy, keys, SETTINGS) == []
    assert memory.retained == []
    rows = (await session.scalars(select(LessonCandidate))).all()
    assert {r.kind for r in rows} == {"edit", "note"}
    assert all(r.promoted_at is None for r in rows)


@pytest.mark.postgres
async def test_lesson_needs_three_distinct_tasks(session: AsyncSession) -> None:
    workload, policy = await _workload(session)
    memory = Memory()
    assert await _correct(session, workload) == []
    assert await _correct(session, workload) == []
    keys = await _correct(session, workload)
    assert len(keys) == 1
    assert await promote_lessons(session, memory, policy, keys, SETTINGS) == keys
    (lesson,) = memory.retained
    assert lesson["support"] == 3 and lesson["lesson_key"] == keys[0]
    assert lesson["content"].endswith('replace "hi" with "hello".')
    assert "build is green" not in lesson["content"]  # no task text is retained
    # A fourth agreeing correction does not retain it again.
    assert await _correct(session, workload) == []
    assert await promote_lessons(session, memory, policy, keys, SETTINGS) == []
    assert len(memory.retained) == 1


@pytest.mark.postgres
async def test_reruns_of_one_item_count_once(session: AsyncSession) -> None:
    workload, _ = await _workload(session)
    first = uuid.uuid4()
    session.add(TaskQueue(id=first, workload_id=workload, input_data={}))
    await session.commit()
    for _ in range(4):
        assert await _correct(session, workload, origin=first) == []
    assert len((await session.scalars(select(LessonCandidate))).all()) == 1


@pytest.mark.postgres
async def test_other_workloads_do_not_corroborate(session: AsyncSession) -> None:
    a, _ = await _workload(session)
    b, _ = await _workload(session)
    await _correct(session, a)
    await _correct(session, a)
    assert await _correct(session, b) == []


@pytest.mark.postgres
@pytest.mark.parametrize("error", [DataPolicyError("no"), ExternalToolError("down")])
async def test_refused_retain_stays_a_candidate(session: AsyncSession, error: Exception) -> None:
    workload, policy = await _workload(session)
    for _ in range(2):
        await _correct(session, workload)
    keys = await _correct(session, workload)
    assert await promote_lessons(session, Memory(error), policy, keys, SETTINGS) == []
    rows = (await session.scalars(select(LessonCandidate))).all()
    assert all(r.promoted_at is None for r in rows)
    # Retried at the next corroboration, once memory accepts it.
    keys = await _correct(session, workload)
    memory = Memory()
    assert await promote_lessons(session, memory, policy, keys, SETTINGS) == keys
    assert len(memory.retained) == 1


class FakeHindsight:
    def __init__(self) -> None:
        self.retained: list[tuple[str, str, dict[str, Any]]] = []

    async def aretain(self, bank: str, content: str, **kw: Any) -> None:
        self.retained.append((bank, content, kw))


@pytest.mark.postgres
async def test_promotion_goes_through_the_policy_check(session: AsyncSession) -> None:
    workload, allowed = await _workload(session)
    fake = FakeHindsight()
    memory = SwarmMemory(Settings(), client=fake)  # type: ignore[arg-type]
    for _ in range(2):
        await _correct(session, workload)
    keys = await _correct(session, workload)
    unknown = allowed.model_copy(update={"ai_use_policy": AIUsePolicy.UNKNOWN})
    assert await promote_lessons(session, memory, unknown, keys, SETTINGS) == []
    assert fake.retained == []

    assert await promote_lessons(session, memory, allowed, keys, SETTINGS) == keys
    ((bank, content, kw),) = fake.retained
    assert bank == bank_id_for(workload) and "hello" in content
    assert kw["document_id"] == f"lesson-{keys[0]}" and kw["tags"] == ["hitl_lesson"]


# --- through the swarm runtime ------------------------------------------------------


@pytest.fixture
async def runtime(
    db_sessionmaker: async_sessionmaker[AsyncSession],
) -> AsyncIterator[tuple[SwarmRuntime, FakeMemory]]:
    memory = FakeMemory()
    tools = default_tool_registry().with_runner("slack_post", ToolRecorder())
    async with open_checkpointer(os.environ["CHIMERA_DATABASE_URL"], key=KEY) as saver:
        yield (
            SwarmRuntime(
                sessionmaker=db_sessionmaker,
                checkpointer=saver,
                models=ModelRegistry({"default": FakeLLM()}),
                tools=tools,
                memory=memory,  # type: ignore[arg-type]
            ),
            memory,
        )


@pytest.mark.postgres
async def test_runtime_retains_only_corroborated_edits(
    db_sessionmaker: async_sessionmaker[AsyncSession],
    runtime: tuple[SwarmRuntime, FakeMemory],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from chimera.core.hitl import ApprovalDecision
    from chimera.execution_env.approvals import record_decision

    monkeypatch.setenv("SLACK_BOT_TOKEN", "xoxb-test")
    rt, memory = runtime
    async with db_sessionmaker() as s:
        workload = await make_swarm_workload(s, disclosure_required=True)
        await store(s, workload, "single_agent", deliver_tool="slack_post")
    for i in range(3):
        async with db_sessionmaker() as s:
            task_id = await make_task(s, workload, external_id=f"C1:{i}")
        (approval_id,) = (await rt.start(task_id)).approval_ids
        async with db_sessionmaker() as s:
            await record_decision(
                s,
                approval_id,
                ApprovalDecision(action="edit", edited_output="Draft output. Thanks, Sam!"),
                SETTINGS,
            )
            await s.commit()
        assert (await rt.resume(approval_id)).status is TaskStatus.EXECUTED
        if i < 2:
            assert memory.retained == [], "an uncorroborated edit reached memory"
    (lesson,) = memory.retained
    assert lesson["support"] == 3
    assert lesson["content"].endswith('add ". thanks , sam !".')
    # The disclosure label the API appended is not part of the human's correction.
    assert "drafted with ai" not in lesson["content"].casefold()
