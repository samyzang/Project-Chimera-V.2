"""Module 2 API: drafts are queued, submissions are only recorded with user confirmation."""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from chimera.core.enums import ApplicationStatus, EmploymentType
from chimera.db.models import ApplicationLog, Opportunity, WorkloadProfile

pytestmark = pytest.mark.postgres


@pytest.fixture
def sent(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, list[str]]]:
    calls: list[tuple[str, list[str]]] = []

    def fake(name: str, args: list[str], **_: Any) -> None:
        calls.append((name, args))

    monkeypatch.setattr("chimera.api.deps.celery_app.send_task", fake)
    return calls


async def test_queue_draft(
    api_client: AsyncClient, session: AsyncSession, sent: list[tuple[str, list[str]]]
) -> None:
    w = WorkloadProfile(company="Acme", role="QA", employment_type=EmploymentType.CONTRACT)
    o = Opportunity(
        source="greenhouse",
        external_id="1",
        title="QA",
        employment_type=EmploymentType.CONTRACT,
        original_text="Write tests",
    )
    session.add_all([w, o])
    await session.commit()
    body = {"workload_id": str(w.id), "opportunity_id": str(o.id)}
    response = await api_client.post("/applications/draft", json=body)
    assert response.status_code == 202
    assert sent == [("chimera.application.draft_application", [str(w.id), str(o.id)])]
    missing = {"workload_id": str(w.id), "opportunity_id": str(uuid.uuid4())}
    assert (await api_client.post("/applications/draft", json=missing)).status_code == 404


async def test_submission_needs_confirmation(
    api_client: AsyncClient, session: AsyncSession
) -> None:
    w = WorkloadProfile(company="Acme", role="QA", employment_type=EmploymentType.CONTRACT)
    session.add(w)
    await session.commit()
    log = ApplicationLog(workload_id=w.id, status=ApplicationStatus.AWAITING_REVIEW)
    session.add(log)
    await session.commit()
    url = f"/applications/{log.id}/submitted"
    assert (await api_client.post(url, json={"confirmed": False})).status_code == 422
    response = await api_client.post(url, json={"confirmed": True})
    assert response.status_code == 200
    assert response.json()["status"] == "SUBMITTED"
    assert (await api_client.post(url, json={"confirmed": True})).status_code == 409
    missing = f"/applications/{uuid.uuid4()}/submitted"
    assert (await api_client.post(missing, json={"confirmed": True})).status_code == 404
