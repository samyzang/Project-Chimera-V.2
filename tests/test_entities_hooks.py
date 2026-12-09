"""The one call other modules make into Module 6: queue entity planning by task name."""

from __future__ import annotations

import uuid
from typing import Any

import pytest

from chimera.entities import hooks


def test_queues_by_task_name_and_never_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[str, Any]] = []

    def fake(name: str, **kwargs: Any) -> None:
        calls.append((name, kwargs.get("kwargs")))

    monkeypatch.setattr(hooks.celery_app, "send_task", fake)
    opportunity_id = uuid.uuid4()
    hooks.queue_entity_plan("sam_gov", "N123")
    hooks.queue_entity_plan(opportunity_id=opportunity_id)
    hooks.queue_entity_plan()  # nothing to plan: nothing queued
    assert calls == [
        (hooks.PLAN_TASK, {"source": "sam_gov", "external_id": "N123"}),
        (hooks.PLAN_TASK, {"opportunity_id": str(opportunity_id)}),
    ]

    def broken(name: str, **kwargs: Any) -> None:
        raise ConnectionError("broker down")

    monkeypatch.setattr(hooks.celery_app, "send_task", broken)
    hooks.queue_entity_plan("sam_gov", "N124")  # logged, not raised
