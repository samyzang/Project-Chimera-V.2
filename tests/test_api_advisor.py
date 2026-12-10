"""Module 7 API: topics, runs, findings, proposals, the advisor chat and the budget."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from advisor_support import (
    FakeResearchLLM,
    FakeStructuredLLM,
    advisor_settings,
    advisories_handler,
    end_step,
    finding_input,
    github_runner,
    make_run,
    make_topic,
    record,
    tiny_repo,
    tool_step,
)
from chimera.advisor.agent import execute_run
from chimera.advisor.enums import RunStatus
from chimera.advisor.schemas import AdvisorAnswer, Citation, ResearchRequest
from chimera.advisor.settings import AdvisorSettings, get_advisor_settings
from chimera.api import advisor as advisor_api
from chimera.core.config import Settings, get_settings
from chimera.core.db import get_session
from chimera.db.models import AdvisorFinding, AdvisorMessage, AdvisorRun, AdvisorTopic

pytestmark = pytest.mark.postgres


@dataclass
class Harness:
    client: AsyncClient
    sent: list[tuple[str, list[str]]]
    llm: FakeStructuredLLM
    settings: AdvisorSettings


@pytest.fixture
async def harness(
    db_sessionmaker: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> AsyncIterator[Harness]:
    from chimera.api.app import create_app

    sent: list[tuple[str, list[str]]] = []
    monkeypatch.setattr(
        "chimera.api.deps.celery_app.send_task",
        lambda name, args=None, **_: sent.append((name, list(args or []))),
    )
    app = create_app()

    async def _session() -> AsyncIterator[AsyncSession]:
        async with db_sessionmaker() as s:
            yield s

    llm = FakeStructuredLLM(AdvisorAnswer(answer="No.", citations=[], start_research=None))
    settings = advisor_settings()
    repo = tiny_repo(tmp_path / "repo")
    app.dependency_overrides[get_session] = _session
    app.dependency_overrides[advisor_api.get_advisor_llm] = lambda: llm
    app.dependency_overrides[get_advisor_settings] = lambda: h.settings
    app.dependency_overrides[advisor_api.get_repo_reader] = lambda: repo
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        h = Harness(client, sent, llm, settings)
        yield h


async def _research(session: AsyncSession, tmp_path: Path, *findings: dict[str, Any]) -> AdvisorRun:
    topic = await make_topic(session, slug=f"t-{uuid.uuid4().hex[:6]}")
    run = await make_run(session, topic)
    github, _ = github_runner(advisories_handler)
    return await execute_run(
        session,
        run.id,
        llm=FakeResearchLLM([tool_step(record(*findings)), end_step()]),
        github=github,
        settings=advisor_settings(),
        repo=tiny_repo(tmp_path / uuid.uuid4().hex),
    )


# --------------------------------------------------------------------------- auth


async def test_advisor_endpoints_need_the_token() -> None:
    from chimera.api.app import create_app

    app = create_app()
    settings = Settings(api_host="0.0.0.0", api_token="s3cret-token")  # type: ignore[arg-type]
    app.dependency_overrides[get_settings] = lambda: settings
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        for method, path in [
            ("GET", "/advisor/topics"),
            ("POST", "/advisor/runs"),
            ("GET", "/advisor/findings"),
            ("POST", "/advisor/ask"),
            ("GET", "/advisor/budget"),
        ]:
            assert (await c.request(method, path)).status_code == 401, path


# --------------------------------------------------------------------------- topics


async def test_topics_crud_and_public_only(harness: Harness) -> None:
    c = harness.client
    listed = (await c.get("/advisor/topics")).json()
    assert {t["slug"] for t in listed} >= {
        "dependency-security-watch",
        "regulatory-fact-watch",
        "new-tools-and-techniques",
        "research-note-gaps",
    }

    created = await c.post(
        "/advisor/topics",
        json={
            "title": "FastAPI streaming changes",
            "description": "Track FastAPI releases that change streaming responses.",
            "cadence_hours": 72,
        },
    )
    assert created.status_code == 201
    topic = created.json()
    assert topic["slug"] == "fastapi-streaming-changes" and topic["kind"] == "CUSTOM"

    private = await c.post(
        "/advisor/topics",
        json={
            "title": "Our client",
            "description": "Research what jane.doe@client-corp.example thinks of EIN 12-3456789.",
        },
    )
    assert private.status_code == 422 and "public material" in private.json()["detail"]

    patched = await c.patch(
        f"/advisor/topics/{topic['id']}", json={"enabled": False, "cadence_hours": None}
    )
    assert patched.status_code == 200
    assert patched.json()["enabled"] is False and patched.json()["cadence_hours"] is None
    assert (await c.get(f"/advisor/topics/{topic['id']}")).json()["title"] == topic["title"]
    assert (await c.delete(f"/advisor/topics/{topic['id']}")).status_code == 204
    assert (await c.get(f"/advisor/topics/{topic['id']}")).status_code == 404


# --------------------------------------------------------------------------- runs


async def test_start_run_queues_a_task_within_caps(harness: Harness) -> None:
    c = harness.client
    topic = (await c.get("/advisor/topics")).json()[0]

    harness.settings = advisor_settings(enabled=False)
    off = await c.post("/advisor/runs", json={"topic_id": topic["id"]})
    assert off.status_code == 503 and harness.sent == []

    harness.settings = advisor_settings(max_runs_per_day=1)
    started = await c.post("/advisor/runs", json={"topic_id": topic["id"], "requested_by": "Jo"})
    assert started.status_code == 202
    run = started.json()
    assert run["status"] == "QUEUED" and run["trigger"] == "MANUAL" and run["requested_by"] == "Jo"
    assert harness.sent == [("chimera.advisor.run_topic", [topic["id"], run["id"]])]

    capped = await c.post("/advisor/runs", json={"topic_id": topic["id"]})
    assert capped.status_code == 409 and len(harness.sent) == 1
    missing = await c.post("/advisor/runs", json={"topic_id": str(uuid.uuid4())})
    assert missing.status_code == 404

    listed = (await c.get("/advisor/runs", params={"status": "QUEUED"})).json()
    assert [r["id"] for r in listed] == [run["id"]]

    budget = (await c.get("/advisor/budget")).json()
    assert budget["enabled"] is True and budget["queued"] == 1
    assert budget["max_runs_per_day"] == 1 and budget["runs_today"] == 0


# --------------------------------------------------------------------------- findings


async def test_run_detail_findings_filters_and_promotion(
    harness: Harness, session: AsyncSession, tmp_path: Path
) -> None:
    c = harness.client
    run = await _research(
        session,
        tmp_path,
        finding_input(),
        finding_input(
            title="Pydantic 3 renames model_dump",
            kind="deprecation",
            confidence=0.4,
            sources=["https://docs.pydantic.dev/changes"],
        ),
    )
    detail = (await c.get(f"/advisor/runs/{run.id}")).json()
    assert detail["status"] == "COMPLETED" and detail["brief"]
    assert len(detail["findings"]) == 2

    security = (await c.get("/advisor/findings", params={"kind": "SECURITY"})).json()
    assert len(security) == 1 and security[0]["proposal_status"] == "NEW"
    unpromoted = (await c.get("/advisor/findings", params={"promoted": "false"})).json()
    assert [f["title"] for f in unpromoted] == ["Pydantic 3 renames model_dump"]
    assert (await c.get("/advisor/findings", params={"min_confidence": 0.5})).json()[0][
        "kind"
    ] == "SECURITY"
    assert len((await c.get("/advisor/findings", params={"q": "pydantic"})).json()) == 1
    assert len((await c.get("/advisor/findings", params={"run_id": str(run.id)})).json()) == 2

    fid = unpromoted[0]["id"]
    first = await c.post(f"/advisor/findings/{fid}/promote", json={"promoted_by": "Jo"})
    assert first.status_code == 201 and first.json()["origin"] == "USER"
    again = await c.post(f"/advisor/findings/{fid}/promote", json={"promoted_by": "Jo"})
    assert again.status_code == 200 and again.json()["id"] == first.json()["id"]
    assert (
        await c.post(f"/advisor/findings/{uuid.uuid4()}/promote", json={"promoted_by": "Jo"})
    ).status_code == 404
    assert (await c.get(f"/advisor/findings/{fid}")).json()["proposal_id"] == first.json()["id"]


# --------------------------------------------------------------------------- proposals


async def test_decision_flow_and_brief(
    harness: Harness, session: AsyncSession, tmp_path: Path
) -> None:
    c = harness.client
    await _research(
        session,
        tmp_path,
        finding_input(
            title="Let the GovCon gate allow unknown set-asides",
            kind="improvement",
            confidence=0.5,
            affected=["src/chimera/acquisition/compliance.py"],
        ),
    )
    finding = (await c.get("/advisor/findings")).json()[0]
    assert finding["touches_invariant"] and "govcon_gate_fails_closed" in finding["invariant_refs"]
    pid = (
        await c.post(f"/advisor/findings/{finding['id']}/promote", json={"promoted_by": "Jo"})
    ).json()["id"]

    proposals = (await c.get("/advisor/proposals", params={"touches_invariant": "true"})).json()
    assert [p["id"] for p in proposals] == [pid] and proposals[0]["finding"]["id"] == finding["id"]
    assert (await c.get(f"/advisor/proposals/{pid}/brief")).status_code == 409

    url = f"/advisor/proposals/{pid}/decision"
    unacknowledged = await c.post(url, json={"decision": "ACCEPTED", "decided_by": "Jo"})
    assert unacknowledged.status_code == 422
    assert "acknowledge_invariants" in unacknowledged.json()["detail"]
    assert (await c.post(url, json={"decision": "ACCEPTED", "decided_by": ""})).status_code == 422
    past = (datetime.now(UTC) - timedelta(days=1)).isoformat()
    snooze = {"decision": "SNOOZED", "decided_by": "Jo", "snoozed_until": past}
    assert (await c.post(url, json=snooze)).status_code == 422

    accepted = await c.post(
        url,
        json={
            "decision": "ACCEPTED",
            "decided_by": "Jo",
            "note": "Only if the gate still fails closed.",
            "acknowledge_invariants": True,
        },
    )
    assert accepted.status_code == 200
    assert accepted.json()["status"] == "ACCEPTED" and accepted.json()["has_brief"]
    brief = await c.get(f"/advisor/proposals/{pid}/brief")
    assert brief.status_code == 200 and brief.headers["content-type"].startswith("text/markdown")
    assert brief.text.startswith("# Implementation brief: Let the GovCon gate")
    assert "Only if the gate still fails closed." in brief.text

    done = await c.post(url, json={"decision": "DONE", "decided_by": "Jo"})
    assert done.json()["status"] == "DONE"
    assert (await c.post(url, json={"decision": "NEW", "decided_by": "Jo"})).status_code == 422
    assert (await c.get(f"/advisor/proposals/{uuid.uuid4()}")).status_code == 404
    assert harness.sent == []  # deciding never queues anything


# --------------------------------------------------------------------------- chat


async def test_ask_answers_with_valid_citations_only(
    harness: Harness, session: AsyncSession, tmp_path: Path
) -> None:
    await _research(session, tmp_path, finding_input())
    finding = await session.scalar(select(AdvisorFinding))
    assert finding is not None
    harness.llm.answer = AdvisorAnswer(
        answer="Upgrade langgraph first.",
        citations=[
            Citation(kind="finding", ref=str(finding.id)),
            Citation(kind="finding", ref=str(uuid.uuid4())),  # invented: dropped
            Citation(kind="doc", ref="CLAUDE.md"),
            Citation(kind="doc", ref="vault/professional_history.json"),  # not allowlisted
        ],
        start_research=None,
    )
    response = await harness.client.post(
        "/advisor/ask", json={"question": "What should I upgrade first?"}
    )
    assert response.status_code == 200
    body = response.json()
    assert body["answer"]["content"] == "Upgrade langgraph first."
    assert body["answer"]["citations"] == [
        {"kind": "finding", "ref": str(finding.id)},
        {"kind": "doc", "ref": "CLAUDE.md"},
    ]
    assert body["research_run_id"] is None and harness.sent == []
    (call,) = harness.llm.calls
    assert call["policy"] is None and "langgraph 9.9.9" in call["user"]
    assert "VAULT-MARKER" not in call["user"] and "SECRET_CODE" not in call["user"]

    thread = (await harness.client.get(f"/advisor/threads/{body['thread_id']}")).json()
    assert [m["role"] for m in thread["messages"]] == ["USER", "ASSISTANT"]
    threads = (await harness.client.get("/advisor/threads")).json()
    assert [t["id"] for t in threads] == [body["thread_id"]]

    follow = await harness.client.post(
        "/advisor/ask", json={"question": "And after that?", "thread_id": body["thread_id"]}
    )
    assert follow.status_code == 200
    assert "What should I upgrade first?" in harness.llm.calls[1]["user"]  # history


async def test_ask_can_start_public_research_only(harness: Harness, session: AsyncSession) -> None:
    harness.llm.answer = AdvisorAnswer(
        answer="I will look into it.",
        citations=[],
        start_research=ResearchRequest(
            title="Celery 6 migration notes", brief="Find the Celery 6 upgrade guide."
        ),
    )
    body = (
        await harness.client.post("/advisor/ask", json={"question": "Research Celery 6"})
    ).json()
    assert body["research_queued"] and body["research_run_id"]
    run = await session.get(AdvisorRun, uuid.UUID(body["research_run_id"]))
    assert run is not None and run.status is RunStatus.QUEUED
    topic = await session.get(AdvisorTopic, run.topic_id)
    assert topic is not None and topic.slug.startswith("adhoc-") and topic.cadence_hours is None
    assert harness.sent == [("chimera.advisor.run_topic", [str(topic.id), str(run.id)])]

    harness.llm.answer = AdvisorAnswer(
        answer="Sure.",
        citations=[],
        start_research=ResearchRequest(
            title="Our client", brief="Search for jane.doe@client-corp.example online."
        ),
    )
    body = (await harness.client.post("/advisor/ask", json={"question": "Look her up"})).json()
    assert body["research_run_id"] is None and body["research_refused"]
    assert "Research was not started" in body["answer"]["content"]
    assert len(harness.sent) == 1
    messages = (await session.scalars(select(AdvisorMessage))).all()
    assert len(messages) == 4


async def test_ask_refused_while_disabled_and_unknown_thread(harness: Harness) -> None:
    harness.settings = advisor_settings(enabled=False)
    off = await harness.client.post("/advisor/ask", json={"question": "Anything new?"})
    assert off.status_code == 503 and harness.llm.calls == []
    harness.settings = advisor_settings()
    missing = await harness.client.post(
        "/advisor/ask", json={"question": "Anything new?", "thread_id": str(uuid.uuid4())}
    )
    assert missing.status_code == 404
    assert (await harness.client.get(f"/advisor/threads/{uuid.uuid4()}")).status_code == 404
