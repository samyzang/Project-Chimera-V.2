from chimera.core.hitl import RESUME_TASK, START_TASK
from chimera.swarm_architect import jobs


def test_jobs_use_the_hitl_contract_names() -> None:
    assert jobs.start_swarm_job.name == START_TASK
    assert jobs.resume_swarm_job.name == RESUME_TASK
    assert jobs.RECOMPILE_TASK == "chimera.swarm.recompile"


def test_paused_runs_go_to_the_review_gate(monkeypatch: object) -> None:
    import pytest

    sent: list[tuple[str, list[str]]] = []

    def fake(name: str, args: list[str], **_: object) -> None:
        sent.append((name, args))

    mp = pytest.MonkeyPatch()
    mp.setattr(jobs.celery_app, "send_task", fake)
    try:
        jobs._route_if_paused({"task_id": "t1", "status": "NEEDS_HUMAN"})
        jobs._route_if_paused({"task_id": "t2", "status": "EXECUTED"})
    finally:
        mp.undo()
    assert sent == [("chimera.execution.route_draft", ["t1"])]


def test_swarms_run_without_memory_when_hindsight_is_off() -> None:
    from chimera.core.config import Settings
    from chimera.integrations.hindsight_memory import SwarmMemory

    assert jobs._memory(Settings(hindsight_enabled=False)) is None
    on = jobs._memory(Settings(hindsight_enabled=True))
    assert isinstance(on, SwarmMemory)
