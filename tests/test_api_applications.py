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


async def test_opportunities_listed_by_fit(
    api_client: AsyncClient, session: AsyncSession, sent: list[tuple[str, list[str]]]
) -> None:
    for i, score in enumerate([40.0, 90.0, None]):
        session.add(
            Opportunity(
                source="lever",
                external_id=str(i),
                title=f"Role {i}",
                employment_type=EmploymentType.CONTRACT,
                original_text="text",
                fit_score=score,
            )
        )
    await session.commit()
    rows = (await api_client.get("/opportunities")).json()
    assert [r["fit_score"] for r in rows] == [90.0, 40.0, None]
    response = await api_client.patch(
        f"/opportunities/{rows[0]['id']}", json={"status": "SHORTLISTED"}
    )
    assert response.json()["status"] == "SHORTLISTED"
    shortlisted = (await api_client.get("/opportunities?status=SHORTLISTED")).json()
    assert [r["id"] for r in shortlisted] == [rows[0]["id"]]
    assert (await api_client.post("/sourcing/run")).status_code == 202
    assert sent == [("chimera.acquisition.run_sourcing", [])]


async def test_presence_comes_only_from_reported_activity(api_client: AsyncClient) -> None:
    from datetime import UTC, datetime, timedelta

    assert (await api_client.get("/presence")).json()["status"] == "AWAY"
    future = (datetime.now(UTC) + timedelta(hours=1)).isoformat()
    bad = await api_client.post("/presence/activity", json={"occurred_at": future, "client": "x"})
    assert bad.status_code == 422
    now = datetime.now(UTC).isoformat()
    ok = await api_client.post("/presence/activity", json={"occurred_at": now, "client": "laptop"})
    assert ok.status_code == 204
    assert (await api_client.get("/presence")).json()["status"] == "ACTIVE"


async def test_compliance_reads_workload_columns(
    api_client: AsyncClient, session: AsyncSession
) -> None:
    from datetime import UTC, date, datetime
    from decimal import Decimal

    from chimera.core.enums import DataClass, WorkloadStatus
    from chimera.db.models import LLCComplianceProfile

    llc = LLCComplianceProfile(
        entity_name="Acme LLC",
        uei="ABCDEFGHJKLM",
        cage_code="1A2B3",
        sam_expiration_date=date(2027, 6, 1),
    )
    session.add(llc)
    await session.commit()
    year = datetime.now(UTC).year
    session.add_all(
        [
            WorkloadProfile(
                company="Agency",
                role="Data",
                employment_type=EmploymentType.GOVCON,
                data_class=DataClass.FCI,
                llc_profile_id=llc.id,
                status=WorkloadStatus.ACTIVE,
                subcontract_paid_total=Decimal(1000),
                subcontract_paid_to_others=Decimal(450),
            ),
            WorkloadProfile(
                company="This year",
                role="QA",
                employment_type=EmploymentType.W2,
                retirement_deferral_ytd=Decimal(10000),
                retirement_deferral_year=year,
            ),
            WorkloadProfile(
                company="Last year",
                role="QA",
                employment_type=EmploymentType.W2,
                retirement_deferral_ytd=Decimal(20000),
                retirement_deferral_year=year - 1,
            ),
        ]
    )
    await session.commit()
    panel = (await api_client.get("/compliance")).json()
    assert panel["subcontracting"][0]["percent"] == 45.0
    assert panel["subcontracting"][0]["level"] != "ok"
    assert panel["retirement_deferrals"]["total_ytd"] == 10000.0


async def test_applications_listed_and_read_with_draft(
    api_client: AsyncClient, session: AsyncSession
) -> None:
    w = WorkloadProfile(company="Acme", role="QA", employment_type=EmploymentType.CONTRACT)
    session.add(w)
    await session.commit()
    drafted = ApplicationLog(
        workload_id=w.id,
        status=ApplicationStatus.AWAITING_REVIEW,
        draft_content={"cover_letter": "Dear Acme"},
    )
    empty = ApplicationLog(workload_id=w.id, status=ApplicationStatus.DRAFTING)
    session.add_all([drafted, empty])
    await session.commit()

    listed = (await api_client.get("/applications", params={"workload_id": str(w.id)})).json()
    assert {item["id"]: item["has_draft"] for item in listed} == {
        str(drafted.id): True,
        str(empty.id): False,
    }
    assert "draft_content" not in listed[0]
    awaiting = await api_client.get("/applications", params={"status": "AWAITING_REVIEW"})
    assert [item["id"] for item in awaiting.json()] == [str(drafted.id)]

    detail = (await api_client.get(f"/applications/{drafted.id}")).json()
    assert detail["draft_content"] == {"cover_letter": "Dear Acme"}
    assert (await api_client.get(f"/applications/{uuid.uuid4()}")).status_code == 404
