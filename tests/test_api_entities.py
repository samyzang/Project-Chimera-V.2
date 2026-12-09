"""Module 6 API: the register, plans, actions and their checklists, treasury endpoints."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from chimera.db.models import Payee
from chimera.entities.actions import submit_action
from chimera.entities.providers import ManualFormationProvider
from chimera.treasury.enums import AccountPurpose
from m6_support import make_account, make_entity, make_opportunity

pytestmark = pytest.mark.postgres


@pytest.fixture
def sent(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[tuple[str, Any]]]:
    calls: list[tuple[str, Any]] = []

    def fake(name: str, args: Any = None, **kwargs: Any) -> None:
        calls.append((name, args if args is not None else kwargs.get("kwargs")))

    monkeypatch.setattr("chimera.api.deps.celery_app.send_task", fake)
    yield calls


# --------------------------------------------------------------------------- register


async def test_register_existing_entity_and_verify_its_ein(
    api_client: AsyncClient, sent: list[tuple[str, Any]]
) -> None:
    body = {"legal_name": "Acme LLC", "formation_state": "WY", "formed_on": "2024-05-02"}
    created = await api_client.post("/entities", json=body)
    assert created.status_code == 201
    entity = created.json()
    assert entity["origin"] == "EXTERNAL" and entity["status"] == "ACTIVE"

    deadlines = await api_client.get("/entities/deadlines", params={"entity_id": entity["id"]})
    kinds = {d["kind"] for d in deadlines.json()}
    assert {"ANNUAL_REPORT", "FEDERAL_RETURN", "REGISTERED_AGENT_RENEWAL"} <= kinds

    standing = (await api_client.get(f"/entities/{entity['id']}/standing")).json()
    assert standing["in_good_standing"] is False

    conflict = await api_client.post(
        f"/entities/{entity['id']}/ein/verify", json={"verified_by": "Jo"}
    )
    assert conflict.status_code == 409
    bad = await api_client.post(
        f"/entities/{entity['id']}/ein", json={"ein": "123456789", "recorded_by": "Jo"}
    )
    assert bad.status_code == 422
    await api_client.post(
        f"/entities/{entity['id']}/ein", json={"ein": "12-3456789", "recorded_by": "Jo"}
    )
    verified = await api_client.post(
        f"/entities/{entity['id']}/ein/verify", json={"verified_by": "Jo"}
    )
    assert verified.json()["ein_verified_by"] == "Jo"
    standing = (await api_client.get(f"/entities/{entity['id']}/standing")).json()
    assert standing == {"entity_id": entity["id"], "in_good_standing": True, "reasons": []}


async def test_register_rejects_bad_input(api_client: AsyncClient) -> None:
    proposed = {"legal_name": "X LLC", "formation_state": "WY", "status": "PROPOSED"}
    assert (await api_client.post("/entities", json=proposed)).status_code == 422
    bad_state = {"legal_name": "X LLC", "formation_state": "Wyoming"}
    assert (await api_client.post("/entities", json=bad_state)).status_code == 422
    missing = {
        "legal_name": "X LLC",
        "formation_state": "WY",
        "llc_profile_id": "00000000-0000-0000-0000-000000000000",
    }
    assert (await api_client.post("/entities", json=missing)).status_code == 404
    assert (
        await api_client.get("/entities/00000000-0000-0000-0000-000000000000")
    ).status_code == 404


async def test_size_figures_and_register_review_feed_the_aggregate(
    api_client: AsyncClient, session: AsyncSession
) -> None:
    entity = await make_entity(session)
    unavailable = (await api_client.get("/entities/size/aggregate")).json()
    assert unavailable["available"] is False and unavailable["blockers"]
    await api_client.post(
        f"/entities/{entity.id}/size",
        json={
            "annual_receipts": "120000.00",
            "employee_count": 1,
            "as_of": datetime.now(UTC).date().isoformat(),
            "verified_by": "Jo",
        },
    )
    await api_client.post("/entities/register-review", json={"reviewed_by": "Jo"})
    available = (await api_client.get("/entities/size/aggregate")).json()
    assert available["available"] is True
    assert Decimal(available["size"]["annual_receipts"]) == Decimal("120000.00")


# --------------------------------------------------------------------------- plans and actions


async def test_forbidden_reason_proposes_nothing(
    api_client: AsyncClient, session: AsyncSession
) -> None:
    await make_entity(session)
    opportunity = await make_opportunity(session)
    response = await api_client.post(
        f"/entities/plan/{opportunity.id}", json={"reason": "SET_ASIDE_ELIGIBILITY"}
    )
    assert response.status_code == 200
    assert response.json()["plan"]["decision"] == "BLOCKED" and response.json()["actions"] == []
    viewed = await api_client.get(f"/entities/plan/{opportunity.id}")
    assert viewed.json()["decision"] == "REUSE"
    missing = await api_client.get("/entities/plan/00000000-0000-0000-0000-000000000000")
    assert missing.status_code == 404


async def test_human_steps_are_completed_only_through_the_confirm_endpoint(
    api_client: AsyncClient,
    session: AsyncSession,
    sent: list[tuple[str, Any]],
) -> None:
    opportunity = await make_opportunity(session, location="Cheyenne, WY")
    proposed = (await api_client.post(f"/entities/plan/{opportunity.id}", json={})).json()
    assert proposed["plan"]["decision"] == "NEW_ENTITY"
    (form,) = proposed["actions"]
    assert form["kind"] == "FORM" and form["status"] == "PROPOSED"
    action_url = f"/entities/actions/{form['id']}"

    # Steps cannot be confirmed before the action is approved and submitted.
    step_id = form["human_steps"][0]["id"]
    early = await api_client.post(
        f"{action_url}/steps/{step_id}/confirm", json={"confirmed_by": "Jo"}
    )
    assert early.status_code == 409

    no_name = await api_client.post(f"{action_url}/approve", json={"approved_by": "Jo"})
    assert no_name.status_code == 422
    approved = await api_client.post(
        f"{action_url}/approve", json={"approved_by": "Jo", "legal_name": "Acme Widgets LLC"}
    )
    assert approved.status_code == 200 and approved.json()["submit_queued"] is True
    assert sent == [("chimera.entities.submit_action", [form["id"]])]
    again = await api_client.post(f"{action_url}/approve", json={"approved_by": "Jo"})
    assert again.status_code == 409

    # The worker submits it; nothing marks a step done but the human's confirmation.
    await submit_action(session, uuid.UUID(form["id"]), ManualFormationProvider())
    await session.commit()
    action = (await api_client.get(action_url)).json()
    assert action["status"] == "WAITING_ON_HUMAN_STEP"
    assert all(step["done_at"] is None for step in action["human_steps"])

    unknown = await api_client.post(f"{action_url}/steps/nope/confirm", json={"confirmed_by": "Jo"})
    assert unknown.status_code == 404
    for step in action["human_steps"]:
        confirmed = await api_client.post(
            f"{action_url}/steps/{step['id']}/confirm", json={"confirmed_by": "Jo"}
        )
        assert confirmed.status_code == 200
    done = (await api_client.get(action_url)).json()
    assert done["status"] == "COMPLETED"
    assert all(step["done_by"] == "Jo" for step in done["human_steps"])
    entity = (await api_client.get(f"/entities/{done['entity_id']}")).json()
    assert entity["status"] == "FORMED" and entity["legal_name"] == "Acme Widgets LLC"

    ein_actions = (
        await api_client.get(
            "/entities/actions", params={"entity_id": done["entity_id"], "status": "PROPOSED"}
        )
    ).json()
    assert [a["kind"] for a in ein_actions] == ["EIN"]
    rejected = await api_client.post(
        f"/entities/actions/{ein_actions[0]['id']}/reject", json={"rejected_by": "Jo"}
    )
    assert rejected.json()["status"] == "REJECTED"


async def test_intercompany_agreement_endpoints(
    api_client: AsyncClient, session: AsyncSession
) -> None:
    a = await make_entity(session, name="A LLC")
    b = await make_entity(session, name="B LLC")
    draft = await api_client.get(
        f"/entities/{a.id}/intercompany-agreements/draft",
        params={"counterparty_entity_id": str(b.id)},
    )
    assert "DRAFT: have it reviewed before signing" in draft.json()["markdown"]
    body = {
        "counterparty_entity_id": str(b.id),
        "signed_on": datetime.now(UTC).date().isoformat(),
        "recorded_by": "Jo",
    }
    created = await api_client.post(f"/entities/{a.id}/intercompany-agreements", json=body)
    assert created.status_code == 201
    listed = await api_client.get(f"/entities/{a.id}/intercompany-agreements")
    assert len(listed.json()) == 1


# --------------------------------------------------------------------------- treasury


async def test_bank_accounts_hold_env_var_names_not_tokens(
    api_client: AsyncClient, session: AsyncSession
) -> None:
    entity = await make_entity(session)
    body = {
        "entity_id": str(entity.id),
        "provider": "MERCURY",
        "purpose": "OPERATING",
        "external_account_id": "acct-1",
        "token_env": "secret-token:abc123",
    }
    assert (await api_client.post("/treasury/accounts", json=body)).status_code == 422
    body["token_env"] = "MERCURY_TOKEN_ACME"
    created = await api_client.post("/treasury/accounts", json=body)
    assert created.status_code == 201 and created.json()["verified_at"] is None
    account_id = created.json()["id"]
    duplicate = await api_client.post("/treasury/accounts", json=body)
    assert duplicate.status_code == 422
    verified = await api_client.post(
        f"/treasury/accounts/{account_id}/verify", json={"verified_by": "Jo"}
    )
    assert verified.json()["verified_by"] == "Jo"
    listed = await api_client.get("/treasury/accounts", params={"entity_id": str(entity.id)})
    assert [a["id"] for a in listed.json()] == [account_id]


async def test_rules_and_transfers_through_the_api(
    api_client: AsyncClient, session: AsyncSession, sent: list[tuple[str, Any]]
) -> None:
    entity = await make_entity(session)
    ops = await make_account(session, entity, external_id="ops")
    tax = await make_account(session, entity, AccountPurpose.TAX_RESERVE, external_id="tax")
    rule = await api_client.post(
        "/treasury/rules",
        json={
            "entity_id": str(entity.id),
            "from_account_id": str(ops.id),
            "to_account_id": str(tax.id),
            "kind": "PERCENT_OF_DEPOSIT",
            "parameters": {"percent": "30"},
            "per_transfer_cap": "5000",
            "monthly_cap": "10000",
        },
    )
    assert rule.status_code == 201 and rule.json()["status"] == "PROPOSED"
    bad = await api_client.post(
        "/treasury/rules",
        json={
            "entity_id": str(entity.id),
            "from_account_id": str(ops.id),
            "to_account_id": str(tax.id),
            "kind": "PERCENT_OF_DEPOSIT",
            "parameters": {"percent": "300"},
            "per_transfer_cap": "5000",
            "monthly_cap": "10000",
        },
    )
    assert bad.status_code == 422
    rule_id = rule.json()["id"]
    approved = await api_client.post(
        f"/treasury/rules/{rule_id}/approve", json={"approved_by": "Jo"}
    )
    assert approved.json()["status"] == "ACTIVE" and approved.json()["approved_by"] == "Jo"
    assert (
        await api_client.post(f"/treasury/rules/{rule_id}/approve", json={"approved_by": "Jo"})
    ).status_code == 409
    paused = await api_client.post(f"/treasury/rules/{rule_id}/pause")
    assert paused.json()["status"] == "PAUSED"

    # A payee the human created at the bank long ago, mirrored by Chimera.
    payee = Payee(
        entity_id=entity.id,
        name="Jo Doe",
        provider_recipient_id="r-owner",
        first_seen_at=datetime.now(UTC) - timedelta(days=30),
        details_fingerprint="f",
        active=True,
    )
    fresh = Payee(
        entity_id=entity.id,
        name="New Vendor",
        provider_recipient_id="r-new",
        first_seen_at=datetime.now(UTC),
        details_fingerprint="g",
        active=True,
    )
    session.add_all([payee, fresh])
    await session.commit()

    draw = await api_client.post(
        "/treasury/owner-draws",
        json={
            "entity_id": str(entity.id),
            "from_account_id": str(ops.id),
            "payee_id": str(payee.id),
            "amount": "1500.00",
            "requested_by": "Jo",
        },
    )
    assert draw.status_code == 201
    assert draw.json()["status"] == "PROPOSED" and draw.json()["character"] == "OWNER_DRAW"
    approved_draw = await api_client.post(
        f"/treasury/transfers/{draw.json()['id']}/approve", json={"approved_by": "Jo"}
    )
    assert approved_draw.status_code == 200
    assert approved_draw.json()["execution_queued"] is True
    assert sent[-1] == ("chimera.treasury.execute_transfer", [draw.json()["id"]])

    vendor = await api_client.post(
        "/treasury/transfers",
        json={
            "entity_id": str(entity.id),
            "from_account_id": str(ops.id),
            "payee_id": str(fresh.id),
            "amount": "99.99",
            "character": "THIRD_PARTY",
            "requested_by": "Jo",
        },
    )
    assert vendor.status_code == 201
    cooling = await api_client.post(
        f"/treasury/transfers/{vendor.json()['id']}/approve", json={"approved_by": "Jo"}
    )
    assert cooling.status_code == 409 and "cooling-off" in cooling.json()["detail"]
    rejected = await api_client.post(
        f"/treasury/transfers/{vendor.json()['id']}/reject", json={"rejected_by": "Jo"}
    )
    assert rejected.json()["status"] == "REJECTED"
    listed = await api_client.get("/treasury/transfers", params={"status": "APPROVED"})
    assert [t["id"] for t in listed.json()] == [draw.json()["id"]]
    assert (await api_client.get("/treasury/payees")).status_code == 200
    assert (await api_client.get("/treasury/flags")).json() == []
    missing = await api_client.post(
        "/treasury/transfers/00000000-0000-0000-0000-000000000000/approve",
        json={"approved_by": "Jo"},
    )
    assert missing.status_code == 404


async def test_converting_an_opportunity_queues_the_entity_plan(
    api_client: AsyncClient, session: AsyncSession, sent: list[tuple[str, Any]]
) -> None:
    opportunity = await make_opportunity(session)
    created = await api_client.post(
        "/workloads",
        json={
            "company": "Acme",
            "role": "Data engineer",
            "employment_type": "CONTRACT",
            "opportunity_id": str(opportunity.id),
        },
    )
    assert created.status_code == 201
    assert sent == [
        ("chimera.entities.plan_for_opportunity", {"opportunity_id": str(opportunity.id)})
    ]
