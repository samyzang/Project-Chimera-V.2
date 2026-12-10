"""Module 6a unit tests: reasons, performance place, checklists, documents, CorpNet.

No database and no network: HTTP goes through httpx.MockTransport.
"""

from __future__ import annotations

import json
from datetime import date
from typing import Any

import httpx
import pytest
from pydantic import SecretStr

from chimera.db.models import LegalEntity
from chimera.entities.calendar import deadline_specs
from chimera.entities.documents import (
    DRAFT_BANNER,
    intercompany_services_agreement,
    operating_agreement,
)
from chimera.entities.enums import (
    BusinessReason,
    DeadlineKind,
    EntityActionKind,
    EntityStatus,
    TaxClassification,
)
from chimera.entities.errors import ForbiddenEntityReasonError, ProviderError
from chimera.entities.human_steps import all_done, steps_for
from chimera.entities.providers import (
    Address,
    CorpNetFormationProvider,
    FormationPacket,
    ManualFormationProvider,
    OrderState,
    build_formation_provider,
    corpnet_state,
)
from chimera.entities.reasons import FORBIDDEN_REASON_CODES, validate_new_entity_reason
from chimera.entities.settings import EntitiesSettings
from chimera.entities.states import read_performance

# --------------------------------------------------------------------------- reasons


@pytest.mark.parametrize("code", sorted(FORBIDDEN_REASON_CODES))
def test_each_forbidden_reason_code_fails_closed(code: str) -> None:
    with pytest.raises(ForbiddenEntityReasonError):
        validate_new_entity_reason(code)


@pytest.mark.parametrize(
    "text",
    [
        "so we count as a small business for this bid",
        "to qualify for the set-aside",
        "to get 8(a) certification",
        "to be eligible as WOSB",
        "a clean entity in case the old one gets debarred",
        "to get around the SAM exclusion",
        "my cousin will be a nominee owner",
        "straw owner on paper only",
        "ostensible subcontractor setup",
        "inherit past performance from the old LLC",
        "to carry over the clearance",
    ],
)
def test_forbidden_purpose_in_text_fails_closed_even_with_allowed_code(text: str) -> None:
    with pytest.raises(ForbiddenEntityReasonError) as err:
        validate_new_entity_reason("LIABILITY_SEGREGATION", text)
    assert err.value.reasons


def test_unknown_reason_fails_closed() -> None:
    with pytest.raises(ForbiddenEntityReasonError):
        validate_new_entity_reason("TAX_SAVINGS")


@pytest.mark.parametrize("reason", list(BusinessReason))
def test_allowlisted_reasons_pass(reason: BusinessReason) -> None:
    assert validate_new_entity_reason(reason.value, "a separate risky product line") is reason


# --------------------------------------------------------------------------- place


def test_read_performance() -> None:
    assert read_performance("Austin, TX").state == "TX"
    assert read_performance("Remote (US)").remote
    assert read_performance("Albany, New York").state == "NY"
    place = {"placeOfPerformance": {"state": {"code": "va"}}}
    assert read_performance("Somewhere", place).state == "VA"
    assert read_performance(None).state is None


# --------------------------------------------------------------------------- checklists


@pytest.mark.parametrize("kind", list(EntityActionKind))
def test_every_kind_has_a_human_checklist(kind: EntityActionKind) -> None:
    steps = steps_for(kind, name="Acme LLC", state="WY")
    assert steps and not all_done(steps)
    assert all(s["done_at"] is None and s["done_by"] is None for s in steps)
    assert len({s["id"] for s in steps}) == len(steps)


def test_checklists_leave_signatures_and_attestations_to_the_human() -> None:
    text = " ".join(s["text"] for s in steps_for(EntityActionKind.SAM_REGISTRATION, name="X"))
    assert "Chimera never uses SAM.gov" in text and "representation" in text
    ein = " ".join(s["text"] for s in steps_for(EntityActionKind.EIN, name="X"))
    assert "responsible party" in ein and "never uses the IRS tool" in ein


# --------------------------------------------------------------------------- documents


def test_documents_are_marked_draft() -> None:
    oa = operating_agreement(
        entity_name="Acme LLC",
        formation_state="WY",
        member_name="Jo Doe",
        business_purpose="consulting",
        effective_date=date(2026, 12, 9),
    )
    ica = intercompany_services_agreement(
        provider_name="Acme LLC",
        provider_state="WY",
        recipient_name="Beta LLC",
        recipient_state="DE",
        services="software",
        fee_basis="cost plus 10%",
        signer_name="Jo Doe",
        effective_date=date(2026, 12, 9),
    )
    for doc in (oa, ica):
        assert DRAFT_BANNER in doc and "$" not in doc.replace("$$", "")
    assert "Acme LLC" in oa and "Beta LLC" in ica


# --------------------------------------------------------------------------- calendar


def test_calendar_uses_state_table_and_falls_back() -> None:
    entity = LegalEntity(
        legal_name="Acme LLC",
        formation_state="DE",
        foreign_qualified_states=["ZZ"],
        tax_classification=TaxClassification.DISREGARDED,
        status=EntityStatus.ACTIVE,
        formed_on=date(2025, 3, 10),
    )
    specs = deadline_specs(entity, None, date(2026, 12, 9))
    kinds = {(s.kind, s.jurisdiction) for s in specs}
    assert (DeadlineKind.FRANCHISE_TAX, "DE") in kinds or (
        DeadlineKind.ANNUAL_REPORT,
        "DE",
    ) in kinds
    assert (DeadlineKind.STATE_VERIFY, "ZZ") in kinds
    assert (DeadlineKind.FEDERAL_RETURN, "US") in kinds
    assert (DeadlineKind.REGISTERED_AGENT_RENEWAL, "DE") in kinds
    assert all(s.due_date >= date(2026, 12, 9) for s in specs)
    assert all(s.source for s in specs)


# --------------------------------------------------------------------------- CorpNet


def _corpnet_settings(**extra: Any) -> EntitiesSettings:
    base: dict[str, Any] = {
        "formation_provider": "corpnet",
        "corpnet_api_key": SecretStr("test-key"),
        "corpnet_base_url": "https://corpnet.test/api",
        "corpnet_api_user_pid": "pid-1",
        "corpnet_package_id": "pkg-1",
        "corpnet_order_total_price": "299.00",
    }
    return EntitiesSettings(_env_file=None, **(base | extra))  # type: ignore[call-arg]


def _packet() -> FormationPacket:
    return FormationPacket(
        legal_name="Acme Widgets LLC",
        formation_state="WY",
        business_category="Professional services",
        business_description="Software consulting",
        member_first_name="Jo",
        member_last_name="Doe",
        contact_email="jo@example.com",
        contact_phone="555-555-5555",
        business_address=Address(line1="1 Main St", city="Cheyenne", state="WY", zip="82001"),
    )


async def test_corpnet_order_never_sends_an_ssn_and_reads_the_guid() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.path.endswith("/business-formation-v2/create-order"):
            # CorpNet may double-encode the JSON envelope.
            body = {"data": {"partnerOrder": {"orderGuid": "g-1", "orderPhase": "Order Received"}}}
            return httpx.Response(201, json=json.dumps(body))
        if "/get-order/" in request.url.path:
            body = {"data": {"partnerOrder": {"orderPhase": "Complete", "orderStatus": "Done"}}}
            return httpx.Response(200, json=body)
        if "/order-cancellation-v1/" in request.url.path:
            return httpx.Response(200, json={"data": True, "orderCancelled": True})
        return httpx.Response(404)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        provider = CorpNetFormationProvider(_corpnet_settings(), client)
        submitted = await provider.submit_order(_packet())
        assert submitted.provider_ref == "g-1" and submitted.state is OrderState.RECEIVED
        status = await provider.get_order_status("g-1")
        assert status.state is OrderState.COMPLETE
        cancelled = await provider.cancel_order("g-1")
        assert cancelled.state is OrderState.CANCELLED
        assert (await provider.check_name("Acme", "WY")).available is None

    sent = json.loads(seen[0].content)
    party = sent["partnerOrder"]["responsibleParty"]
    assert party["responsiblePartyStatus"] == "No" and "SSN" not in party
    assert "ssn" not in seen[0].content.decode().lower()
    assert seen[0].headers["authorization"] == "Bearer test-key"
    assert seen[0].url.host == "corpnet.test"


async def test_corpnet_refuses_incomplete_orders() -> None:
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(500))) as c:
        provider = CorpNetFormationProvider(_corpnet_settings(corpnet_package_id=None), c)
        packet = _packet().model_copy(update={"contact_email": None})
        with pytest.raises(ProviderError, match=r"PACKAGE_ID|contact_email"):
            await provider.submit_order(packet)


def test_corpnet_lifecycle_mapping() -> None:
    assert corpnet_state("Processing", "Signature Needed RFI") is OrderState.NEEDS_HUMAN
    assert corpnet_state("Processing", "Filing Rejected") is OrderState.REJECTED
    assert corpnet_state("On Hold", "Data Needed RFI") is OrderState.NEEDS_HUMAN
    assert corpnet_state("Submitted to Agency", None) is OrderState.IN_PROGRESS
    assert corpnet_state("Complete", None) is OrderState.COMPLETE


def test_provider_factory_defaults_to_manual() -> None:
    settings = EntitiesSettings(_env_file=None)  # type: ignore[call-arg]
    assert isinstance(build_formation_provider(settings), ManualFormationProvider)
    with pytest.raises(ProviderError):
        CorpNetFormationProvider(EntitiesSettings(_env_file=None, formation_provider="corpnet"))  # type: ignore[call-arg]
