"""API endpoints and database constraints against a real PostgreSQL."""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from chimera.core.enums import (
    ApplicationStatus,
    DataClass,
    EmploymentType,
    TaskStatus,
    WorkloadStatus,
)
from chimera.db.models import (
    ApplicationLog,
    LLCComplianceProfile,
    SwarmConfig,
    TaskQueue,
    TimeEntry,
    WorkloadProfile,
)


async def test_health(api_client: AsyncClient) -> None:
    response = await api_client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


pytestmark = pytest.mark.postgres


async def make_workload(session: AsyncSession, **kw: Any) -> WorkloadProfile:
    defaults: dict[str, Any] = {
        "company": "Acme",
        "role": "QA Engineer",
        "employment_type": EmploymentType.CONTRACT,
        "status": WorkloadStatus.ACTIVE,
    }
    workload = WorkloadProfile(**{**defaults, **kw})
    session.add(workload)
    await session.commit()
    return workload


async def test_portfolio_roi_and_health(api_client: AsyncClient, session: AsyncSession) -> None:
    w = await make_workload(session)
    await make_workload(session, company="Old", status=WorkloadStatus.ENDED)
    session.add(SwarmConfig(workload_id=w.id, langgraph_json={}))
    for status, minutes in [
        (TaskStatus.EXECUTED, 30),
        (TaskStatus.APPROVED, 30),
        (TaskStatus.PENDING, 0),
    ]:
        session.add(
            TaskQueue(
                workload_id=w.id,
                input_data={},
                status=status,
                human_approved=True,
                human_minutes_spent=minutes,
            )
        )
    await session.commit()

    body = (await api_client.get("/dashboard/portfolio")).json()
    assert [item["company"] for item in body["workloads"]] == ["Acme"]
    item = body["workloads"][0]
    assert item["tasks_handled"] == 2
    assert item["human_hours"] == 1.0
    assert item["automation_roi"] == 2.0
    assert item["swarm_health"] == "healthy"


async def test_unified_inbox(api_client: AsyncClient, session: AsyncSession) -> None:
    w = await make_workload(session)
    session.add_all(
        [
            TaskQueue(workload_id=w.id, source="slack", input_data={"text": "hi"}),
            TaskQueue(workload_id=w.id, source="manual", input_data={}),
        ]
    )
    await session.commit()
    items = (await api_client.get("/inbox/unified")).json()["items"]
    assert len(items) == 1
    assert items[0]["source"] == "slack"
    assert items[0]["employment_type"] == "CONTRACT"


async def test_approve_flow(
    api_client: AsyncClient, session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    queued: list[tuple[str, list[str]]] = []
    monkeypatch.setattr(
        "chimera.api.deps.celery_app.send_task",
        lambda name, args: queued.append((name, args)),
    )
    w = await make_workload(session)
    task = TaskQueue(
        workload_id=w.id,
        input_data={},
        status=TaskStatus.AWAITING_APPROVAL,
        output_data={"draft": "x"},
    )
    session.add(task)
    await session.commit()

    response = await api_client.post(
        f"/approve/{task.id}", json={"review_minutes": 4, "edited_output": {"draft": "y"}}
    )
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "APPROVED"
    assert queued == [("chimera.execution.execute_approved", [str(task.id)])]

    await session.refresh(task)
    assert task.human_approved
    assert task.output_data == {"draft": "x", "human_edit": {"draft": "y"}}

    again = await api_client.post(f"/approve/{task.id}", json={})
    assert again.status_code == 409
    missing = await api_client.post(f"/approve/{uuid.uuid4()}", json={})
    assert missing.status_code == 404


async def test_recompile_queues_job(
    api_client: AsyncClient, session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    class Job:
        id = "job-1"

    sent: list[tuple[str, list[str]]] = []

    def fake_send(name: str, args: list[str]) -> Job:
        sent.append((name, args))
        return Job()

    monkeypatch.setattr("chimera.api.deps.celery_app.send_task", fake_send)
    w = await make_workload(session)
    response = await api_client.post(f"/swarm/{w.id}/recompile")
    assert response.status_code == 202
    assert response.json() == {"workload_id": str(w.id), "job_id": "job-1", "status": "queued"}
    assert sent == [("chimera.swarm.recompile", [str(w.id)])]
    assert (await api_client.post(f"/swarm/{uuid.uuid4()}/recompile")).status_code == 404


async def test_govcon_workload_requires_llc(session: AsyncSession) -> None:
    session.add(
        WorkloadProfile(
            company="Agency",
            role="Data",
            employment_type=EmploymentType.GOVCON,
            data_class=DataClass.FCI,
        )
    )
    with pytest.raises(IntegrityError, match="govcon_requires_llc"):
        await session.commit()


async def test_govcon_data_is_never_public(session: AsyncSession) -> None:
    llc = LLCComplianceProfile(
        entity_name="Acme LLC",
        uei="ABCDEFGHJKLM",
        cage_code="1A2B3",
        sam_expiration_date=date(2027, 6, 1),
    )
    session.add(llc)
    await session.commit()
    session.add(
        WorkloadProfile(
            company="Agency",
            role="Data",
            employment_type=EmploymentType.GOVCON,
            llc_profile_id=llc.id,
        )
    )
    with pytest.raises(IntegrityError, match="govcon_data_is_fci_or_cui"):
        await session.commit()


async def test_cui_never_allowed_on_cloud_llm(session: AsyncSession) -> None:
    session.add(
        WorkloadProfile(
            company="Acme",
            role="QA",
            employment_type=EmploymentType.CONTRACT,
            data_class=DataClass.CUI,
            allow_cloud_llm=True,
        )
    )
    with pytest.raises(IntegrityError, match="cui_never_on_commercial_llm"):
        await session.commit()


async def test_billable_time_never_overlaps(session: AsyncSession) -> None:
    a = (await make_workload(session)).id
    b = (await make_workload(session, company="Beta")).id
    start = datetime(2026, 12, 1, 9, tzinfo=UTC)
    session.add(
        TimeEntry(
            workload_id=a, started_at=start, ended_at=start + timedelta(hours=2), billable=True
        )
    )
    # Non-billable time may overlap; it is not certified to anyone.
    session.add(
        TimeEntry(
            workload_id=b, started_at=start, ended_at=start + timedelta(hours=1), billable=False
        )
    )
    # Back-to-back billable blocks are fine ([) ranges).
    session.add(
        TimeEntry(
            workload_id=b,
            started_at=start + timedelta(hours=2),
            ended_at=start + timedelta(hours=3),
            billable=True,
        )
    )
    await session.commit()
    session.add(
        TimeEntry(
            workload_id=b,
            started_at=start + timedelta(hours=1),
            ended_at=start + timedelta(hours=2, minutes=30),
            billable=True,
        )
    )
    with pytest.raises(IntegrityError, match="no_overlapping_billable_time"):
        await session.commit()


async def test_submission_requires_user_verification(session: AsyncSession) -> None:
    workload_id = (await make_workload(session)).id  # rollback below expires ORM objects
    session.add(ApplicationLog(workload_id=workload_id, status=ApplicationStatus.SUBMITTED))
    with pytest.raises(IntegrityError, match="submission_requires_user_verification"):
        await session.commit()
    await session.rollback()
    session.add(
        ApplicationLog(
            workload_id=workload_id,
            status=ApplicationStatus.SUBMITTED,
            user_verified_submission=True,
            submitted_at=datetime.now(UTC),
        )
    )
    await session.commit()


async def test_execution_requires_approval(session: AsyncSession) -> None:
    w = await make_workload(session)
    session.add(TaskQueue(workload_id=w.id, input_data={}, status=TaskStatus.EXECUTED))
    with pytest.raises(IntegrityError, match="execution_requires_approval"):
        await session.commit()


async def test_llc_profile_round_trip(session: AsyncSession) -> None:
    from chimera.acquisition.compliance import load_credentials

    profile = LLCComplianceProfile(
        entity_name="Example LLC",
        uei="ABCDEF123456",
        cage_code="1AB23",
        sam_expiration_date=date(2027, 6, 1),
        naics_codes=["541511"],
        active_clearances={"SECRET": {"verified": True}},
        verified_set_asides=["SDVOSB"],
    )
    session.add(profile)
    await session.commit()
    creds = await load_credentials(session, profile.id)
    assert creds.naics_codes == {"541511"}
    assert creds.credentials["SECRET"].verified
