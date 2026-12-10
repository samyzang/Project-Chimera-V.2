"""The GovCon gate reads size and good standing from the entity register (fails closed)."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from chimera.acquisition.compliance import (
    SolicitationRequirements,
    evaluate_eligibility,
    load_credentials,
)
from chimera.entities.enums import EntityStatus
from m6_support import make_entity, make_profile

pytestmark = pytest.mark.postgres

TODAY = date.today()


def _verified_size(receipts: str, employees: int) -> dict[str, object]:
    now = datetime.now(UTC)
    return {
        "annual_receipts": Decimal(receipts),
        "employee_count": employees,
        "size_figures_as_of": TODAY - timedelta(days=10),
        "size_verified_at": now,
        "size_verified_by": "Jo",
        "register_reviewed_at": now,
    }


async def test_unlinked_profile_blocks_every_bid(session: AsyncSession) -> None:
    profile = await make_profile(session)
    creds = await load_credentials(session, profile.id, today=TODAY)
    assert creds.standing_problems and "not linked" in creds.standing_problems[0]
    decision = evaluate_eligibility(
        SolicitationRequirements(solicitation_id="S1"), creds, today=TODAY
    )
    assert not decision.eligible
    assert any("good standing" in r for r in decision.reasons)


async def test_entity_without_verified_ein_is_not_in_good_standing(
    session: AsyncSession,
) -> None:
    profile = await make_profile(session)
    await make_entity(session, llc_profile_id=profile.id, ein_verified=False)
    creds = await load_credentials(session, profile.id, today=TODAY)
    assert creds.standing_problems


async def test_size_is_the_sum_of_every_affiliate(session: AsyncSession) -> None:
    profile = await make_profile(session)
    await make_entity(session, llc_profile_id=profile.id, **_verified_size("900000.00", 3))
    await make_entity(session, name="Side LLC", **_verified_size("600000.00", 2))
    creds = await load_credentials(session, profile.id, today=TODAY)
    assert creds.standing_problems == ()
    assert creds.size is not None
    assert creds.size.average_annual_receipts_usd == Decimal("1500000.00")
    assert creds.size.average_employees == Decimal(5)


async def test_one_unverified_affiliate_removes_size_entirely(session: AsyncSession) -> None:
    profile = await make_profile(session)
    await make_entity(session, llc_profile_id=profile.id, **_verified_size("900000.00", 3))
    await make_entity(session, name="Side LLC", status=EntityStatus.ACTIVE)
    creds = await load_credentials(session, profile.id, today=TODAY)
    assert creds.size is None
