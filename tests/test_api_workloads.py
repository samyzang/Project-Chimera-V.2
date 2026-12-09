"""Engagement and LLC profile endpoints."""

from __future__ import annotations

import uuid

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from chimera.acquisition.compliance import ComplianceCredentials
from chimera.core.enums import EmploymentType, OpportunityStatus
from chimera.db.models import LLCComplianceProfile, Opportunity

pytestmark = pytest.mark.postgres

LLC = {
    "entity_name": "Acme LLC",
    "uei": "ABCDEFGHJKLM",
    "cage_code": "1A2B3",
    "sam_expiration_date": "2027-06-01",
    "naics_codes": ["541511"],
    "verified_set_asides": [],
    "credentials": {"SPRS": {"verified": True, "expires": "2027-01-01"}},
    "sam_status": {
        "registration_active": True,
        "active_exclusion": False,
        "checked_on": "2026-12-01",
    },
}


async def test_new_engagement_starts_with_unknown_ai_policy(
    api_client: AsyncClient, session: AsyncSession
) -> None:
    opportunity = Opportunity(
        source="lever",
        external_id="9",
        title="QA",
        url="https://jobs.lever.co/acme/9",
        employment_type=EmploymentType.CONTRACT,
        original_text="x",
    )
    session.add(opportunity)
    await session.commit()
    body = {
        "company": "Acme",
        "role": "QA",
        "employment_type": "CONTRACT",
        "opportunity_id": str(opportunity.id),
    }
    created = await api_client.post("/workloads", json=body)
    assert created.status_code == 201
    workload = created.json()
    assert workload["ai_use_policy"] == "UNKNOWN" and workload["allow_cloud_llm"] is False
    await session.refresh(opportunity)
    assert opportunity.status is OpportunityStatus.CONVERTED
    assert str(opportunity.workload_id) == workload["id"]

    patched = await api_client.patch(
        f"/workloads/{workload['id']}", json={"status": "ACTIVE", "expected_weekly_hours": 20}
    )
    assert patched.json()["status"] == "ACTIVE"
    read = (await api_client.get(f"/workloads/{workload['id']}")).json()
    assert read["expected_weekly_hours"] == 20 and read["approved_ai_tools"] == []
    assert (await api_client.get(f"/workloads/{uuid.uuid4()}")).status_code == 404
    # Policy fields are not editable here; they have their own endpoint.
    sneaky = await api_client.patch(f"/workloads/{workload['id']}", json={"allow_cloud_llm": True})
    assert sneaky.status_code == 422


async def test_govcon_engagement_needs_llc_and_is_fci(
    api_client: AsyncClient, session: AsyncSession
) -> None:
    base = {"company": "Agency", "role": "Data", "employment_type": "GOVCON"}
    refused = await api_client.post("/workloads", json=base)
    assert refused.status_code == 422
    assert refused.json()["detail"]["constraint"] == "ck_workload_profiles_govcon_requires_llc"

    llc = (await api_client.post("/llc-profiles", json=LLC)).json()
    created = await api_client.post("/workloads", json={**base, "llc_profile_id": llc["id"]})
    assert created.status_code == 201
    assert created.json()["data_class"] == "FCI"

    # The stored profile feeds the GovCon gate: SAM status and SPRS count as verified.
    profile = await session.get(LLCComplianceProfile, llc["id"])
    assert profile is not None
    creds = ComplianceCredentials.from_profile(profile)
    assert creds.sam_status is not None and creds.sam_status.registration_active
    assert "SPRS" in creds.credentials

    duplicate = await api_client.post("/llc-profiles", json=LLC)
    assert duplicate.status_code == 422
    renewed = await api_client.put(
        f"/llc-profiles/{llc['id']}", json={**LLC, "sam_expiration_date": "2028-06-01"}
    )
    assert renewed.json()["sam_expiration_date"] == "2028-06-01"
