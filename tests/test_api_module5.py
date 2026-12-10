"""Module 5 API: approvals, time ledger, compliance panel, disclosures, policy profile."""

from __future__ import annotations

import json
import uuid
from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from chimera.core.enums import (
    AIUsePolicy,
    ApprovalStatus,
    DataClass,
    EmploymentType,
    PayBasis,
    TaskStatus,
    WorkloadStatus,
)
from chimera.core.hitl import RESUME_TASK
from chimera.db.models import (
    Approval,
    LLCComplianceProfile,
    TaskQueue,
    TimeEntry,
    WorkloadProfile,
)
from chimera.execution_env.settings import get_execution_settings

pytestmark = pytest.mark.postgres

Sent = list[tuple[str, list[str]]]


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


@pytest.fixture
def exec_env(monkeypatch: pytest.MonkeyPatch) -> Iterator[pytest.MonkeyPatch]:
    """Set CHIMERA_* env vars for Module 4 settings inside one test."""
    get_execution_settings.cache_clear()
    yield monkeypatch
    get_execution_settings.cache_clear()


async def make_workload(session: AsyncSession, **kw: Any) -> WorkloadProfile:
    defaults: dict[str, Any] = {
        "company": "Acme",
        "role": "QA",
        "employment_type": EmploymentType.CONTRACT,
        "status": WorkloadStatus.ACTIVE,
        "ai_use_policy": AIUsePolicy.ALLOWED,
    }
    w = WorkloadProfile(**{**defaults, **kw})
    session.add(w)
    await session.commit()
    return w


async def make_approval(
    session: AsyncSession, w: WorkloadProfile, *, draft: str, recipient: str | None = "#qa"
) -> tuple[TaskQueue, Approval]:
    task = TaskQueue(
        workload_id=w.id,
        input_data={},
        status=TaskStatus.AWAITING_APPROVAL,
        task_type="slack_reply",
        output_data={"output": draft},
    )
    session.add(task)
    await session.flush()
    approval = Approval(
        task_id=task.id,
        thread_id=f"thread-{task.id}",
        interrupt_id=f"int-{task.id}",
        node_id="review",
        payload={
            "draft": draft,
            "recipient": recipient,
            "action": "send Slack reply",
            "confidence": 0.8,
            "needs_human": True,
            "reason": "below threshold",
        },
    )
    session.add(approval)
    await session.commit()
    return task, approval


# --- approvals ----------------------------------------------------------------


async def test_listing_tells_swarm_flags_from_gate_flags(
    api_client: AsyncClient, session: AsyncSession
) -> None:
    w = await make_workload(session)
    _, approval = await make_approval(session, w, draft="Done")
    approval.payload = {
        **approval.payload,
        "graph_needs_human": True,
        "graph_reason": "needs clarification",
    }
    await session.commit()
    (item,) = (await api_client.get("/approvals")).json()["items"]
    assert item["swarm_flagged"] is True and item["swarm_reason"] == "needs clarification"


async def test_list_and_approve_with_disclosure_label(
    api_client: AsyncClient, session: AsyncSession, sent: Sent, exec_env: pytest.MonkeyPatch
) -> None:
    exec_env.setenv("CHIMERA_AI_DISCLOSURE_LABEL", "[AI-assisted]")
    w = await make_workload(session, disclosure_required=True)
    task, approval = await make_approval(session, w, draft="Merged, thanks!")

    listing = (await api_client.get("/approvals", params={"status": "PENDING"})).json()
    (item,) = listing["items"]
    assert item["draft"] == "Merged, thanks!"
    assert (item["recipient"], item["confidence"], item["company"]) == ("#qa", 0.8, "Acme")
    assert item["swarm_flagged"] is False and item["swarm_reason"] is None

    response = await api_client.post(
        f"/approvals/{approval.id}/decision", json={"action": "approve", "minutes_spent": 2}
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "APPROVED" and body["task_status"] == "APPROVED"
    assert body["material_edit"] is False and body["resume_queued"] is True
    assert sent == [(RESUME_TASK, [str(approval.id)])]

    await session.refresh(approval)
    await session.refresh(task)
    assert approval.status is ApprovalStatus.APPROVED
    assert approval.decision is not None
    assert approval.decision["edited_output"] == "Merged, thanks!\n\n[AI-assisted]"
    assert task.human_approved and task.material_edit is False
    assert task.human_minutes_spent == 2

    again = await api_client.post(f"/approvals/{approval.id}/decision", json={"action": "approve"})
    assert again.status_code == 409
    assert (await api_client.get("/approvals")).json()["items"] == []
    missing = await api_client.post(
        f"/approvals/{uuid.uuid4()}/decision", json={"action": "reject"}
    )
    assert missing.status_code == 404


async def test_edit_and_reject(api_client: AsyncClient, session: AsyncSession, sent: Sent) -> None:
    w = await make_workload(session)
    task, approval = await make_approval(session, w, draft="I can ship it on Monday.")
    bad = await api_client.post(f"/approvals/{approval.id}/decision", json={"action": "edit"})
    assert bad.status_code == 422

    edited = await api_client.post(
        f"/approvals/{approval.id}/decision",
        json={"action": "edit", "edited_output": "Not this week, sorry.", "minutes_spent": 5},
    )
    assert edited.status_code == 200, edited.text
    assert edited.json()["status"] == "EDITED"
    assert edited.json()["material_edit"] is True
    await session.refresh(task)
    assert task.material_edit is True and task.human_approved
    assert task.output_data is not None
    assert task.output_data["human_edit"] == "Not this week, sorry."

    task2, approval2 = await make_approval(session, w, draft="ok")
    rejected = await api_client.post(
        f"/approvals/{approval2.id}/decision", json={"action": "reject", "note": "wrong channel"}
    )
    assert rejected.json()["status"] == "REJECTED"
    await session.refresh(task2)
    assert task2.status is TaskStatus.REJECTED and not task2.human_approved
    assert [name for name, _ in sent] == [RESUME_TASK, RESUME_TASK]


async def test_legacy_approve_uses_pending_approval(
    api_client: AsyncClient, session: AsyncSession, sent: Sent
) -> None:
    w = await make_workload(session)
    task, approval = await make_approval(session, w, draft="Draft text here.", recipient=None)
    response = await api_client.post(
        f"/approve/{task.id}", json={"edited_output": {"draft": "Draft text here!"}}
    )
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "APPROVED"
    assert sent == [(RESUME_TASK, [str(approval.id)])]
    await session.refresh(approval)
    assert approval.status is ApprovalStatus.EDITED
    assert approval.decision is not None
    assert approval.decision["edited_output"] == "Draft text here!"


# --- time ledger --------------------------------------------------------------

T0 = datetime(2026, 12, 1, 9, tzinfo=UTC)


def entry(workload_id: uuid.UUID, start: datetime, hours: float, **kw: Any) -> dict[str, Any]:
    return {
        "workload_id": str(workload_id),
        "started_at": start.isoformat(),
        "ended_at": (start + timedelta(hours=hours)).isoformat(),
        **kw,
    }


async def test_time_entries_and_overlap(api_client: AsyncClient, session: AsyncSession) -> None:
    hourly = await make_workload(session, pay_basis=PayBasis.HOURLY)
    salaried = await make_workload(session, company="Beta")

    r = await api_client.post("/time-entries", json=entry(hourly.id, T0, 2))
    assert r.status_code == 201, r.text
    assert r.json()["billable"] is True and r.json()["hours"] == 2.0

    r = await api_client.post("/time-entries", json=entry(salaried.id, T0, 1))
    assert r.status_code == 201 and r.json()["billable"] is False

    overlap = await api_client.post(
        "/time-entries", json=entry(salaried.id, T0 + timedelta(hours=1), 2, billable=True)
    )
    assert overlap.status_code == 409
    assert "only one payer" in overlap.json()["detail"]

    forced = await api_client.post(
        "/time-entries", json=entry(hourly.id, T0 + timedelta(hours=5), 1, billable=False)
    )
    assert forced.status_code == 422
    backwards = await api_client.post("/time-entries", json=entry(hourly.id, T0, -1))
    assert backwards.status_code == 422

    listed = (
        await api_client.get(
            "/time-entries",
            params={"from": T0.isoformat(), "to": (T0 + timedelta(hours=1)).isoformat()},
        )
    ).json()
    assert len(listed["items"]) == 2 and listed["total_hours"] == 3.0


async def test_timesheet_refuses_overlapping_certified_hours(
    api_client: AsyncClient, session: AsyncSession
) -> None:
    hourly = await make_workload(session, pay_basis=PayBasis.HOURLY)
    salaried = await make_workload(session, company="Beta")
    session.add_all(
        [
            TimeEntry(
                workload_id=hourly.id,
                started_at=T0,
                ended_at=T0 + timedelta(hours=2),
                billable=True,
            ),
            TimeEntry(
                workload_id=salaried.id,
                started_at=T0 + timedelta(hours=4),
                ended_at=T0 + timedelta(hours=6),
                certified=True,
            ),
        ]
    )
    await session.commit()
    params = {"from": T0.isoformat(), "to": (T0 + timedelta(days=1)).isoformat()}
    ok = await api_client.get(f"/workloads/{salaried.id}/timesheet", params=params)
    assert ok.status_code == 200, ok.text
    assert ok.json()["total_hours"] == 2.0

    session.add(
        TimeEntry(
            workload_id=salaried.id,
            started_at=T0 + timedelta(hours=1),
            ended_at=T0 + timedelta(hours=3),
            certified=True,
        )
    )
    await session.commit()
    refused = await api_client.get(f"/workloads/{salaried.id}/timesheet", params=params)
    assert refused.status_code == 409
    assert refused.json()["detail"]["error"] == "overlapping_certified_hours"


# --- compliance panel ---------------------------------------------------------


async def test_compliance_panel(
    api_client: AsyncClient,
    session: AsyncSession,
    exec_env: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    today = datetime.now(UTC).date()
    llc = LLCComplianceProfile(
        entity_name="Acme LLC",
        uei="ABCDEFGHJKLM",
        cage_code="1A2B3",
        sam_expiration_date=today + timedelta(days=30),
    )
    session.add(llc)
    await session.commit()
    gov = await make_workload(
        session,
        company="Agency",
        employment_type=EmploymentType.GOVCON,
        data_class=DataClass.FCI,
        llc_profile_id=llc.id,
        retirement_deferral_ytd=Decimal("15000"),
    )
    de = await make_workload(
        session,
        company="Berlin GmbH",
        jurisdiction="DE-BE",
        ai_use_policy=AIUsePolicy.UNKNOWN,
        retirement_deferral_ytd=Decimal("10000"),
    )
    sub = tmp_path / "sub.json"
    sub.write_text(json.dumps({str(gov.id): {"paid_total": 1000, "paid_to_others": 420}}))
    exec_env.setenv("CHIMERA_SUBCONTRACTING_FILE", str(sub))
    exec_env.setenv("CHIMERA_EU_REFERENCE_WEEKS", "1")
    # 50 hours in the last week (non-billable, so overlap is allowed).
    start = datetime.now(UTC) - timedelta(days=6)
    for day in range(5):
        s = start + timedelta(days=day)
        session.add(TimeEntry(workload_id=de.id, started_at=s, ended_at=s + timedelta(hours=10)))
    await session.commit()

    panel = (await api_client.get("/compliance")).json()
    (sam,) = panel["sam_registrations"]
    assert sam["days_left"] == 30 and sam["alert"] is True
    (subc,) = panel["subcontracting"]
    assert subc["percent"] == 42.0 and subc["level"] == "alert"
    deferrals = panel["retirement_deferrals"]
    assert deferrals["total_ytd"] == 25000.0
    if today.year == 2026:
        assert deferrals["limit"] == 24500.0 and deferrals["level"] == "over_limit"
    eu = panel["eu_working_time"]
    assert eu["eu_workload_ids"] == [str(de.id)]
    assert eu["average_weekly_hours"] == 50.0 and eu["warning"] is True
    assert [u["company"] for u in panel["unknown_ai_policy"]] == ["Berlin GmbH"]
    assert date.fromisoformat(panel["as_of"]) == today


# --- disclosures and portfolio -------------------------------------------------


async def test_disclosures_and_portfolio_flag(
    api_client: AsyncClient, session: AsyncSession
) -> None:
    w = await make_workload(session, disclosure_required=True)
    flagged = (await api_client.get("/dashboard/portfolio")).json()["workloads"][0]
    assert flagged["disclosure_missing"] is True

    created = await api_client.post(
        "/disclosures",
        json={
            "workload_id": str(w.id),
            "kind": "OUTSIDE_WORK",
            "disclosed_to": "HR",
            "disclosed_at": T0.isoformat(),
        },
    )
    assert created.status_code == 201, created.text
    listed = (await api_client.get("/disclosures", params={"workload_id": str(w.id)})).json()
    assert [d["disclosed_to"] for d in listed["items"]] == ["HR"]
    item = (await api_client.get("/dashboard/portfolio")).json()["workloads"][0]
    assert item["disclosure_missing"] is False and item["disclosure_required"] is True

    missing = await api_client.post(
        "/disclosures",
        json={
            "workload_id": str(uuid.uuid4()),
            "kind": "AI_USE",
            "disclosed_to": "x",
            "disclosed_at": T0.isoformat(),
        },
    )
    assert missing.status_code == 404


# --- policy profile -----------------------------------------------------------


async def test_policy_patch_and_constraints(api_client: AsyncClient, session: AsyncSession) -> None:
    w = await make_workload(session)
    ok = await api_client.patch(
        f"/workloads/{w.id}/policy",
        json={
            "ai_use_policy": "APPROVED_TOOLS_ONLY",
            "approved_ai_tools": [" Anthropic ", "hindsight"],
            "pay_basis": "HOURLY",
            "jurisdiction": "US-CA",
        },
    )
    assert ok.status_code == 200, ok.text
    assert ok.json()["approved_ai_tools"] == ["anthropic", "hindsight"]
    assert ok.json()["pay_basis"] == "HOURLY"

    cui = await api_client.patch(
        f"/workloads/{w.id}/policy", json={"data_class": "CUI", "allow_cloud_llm": True}
    )
    assert cui.status_code == 422
    assert "cui_never_on_commercial_llm" in cui.json()["detail"]["constraint"]

    assert (
        await api_client.patch(f"/workloads/{w.id}/policy", json={"jurisdiction": "usa"})
    ).status_code == 422
    assert (
        await api_client.patch(f"/workloads/{w.id}/policy", json={"data_class": None})
    ).status_code == 422
    assert (await api_client.patch(f"/workloads/{uuid.uuid4()}/policy", json={})).status_code == 404


async def test_output_metrics_endpoint(api_client: AsyncClient, session: AsyncSession) -> None:
    w = await make_workload(session)
    session.add(
        TaskQueue(
            workload_id=w.id,
            input_data={},
            status=TaskStatus.APPROVED,
            human_approved=True,
            material_edit=False,
            human_minutes_spent=3,
        )
    )
    await session.commit()
    (m,) = (await api_client.get("/dashboard/metrics")).json()["items"]
    assert m["acceptance_rate"] == 1.0 and m["task_type"] == "default"
