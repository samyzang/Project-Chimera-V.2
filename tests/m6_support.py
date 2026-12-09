"""Factories shared by the Module 6 (entities and treasury) tests."""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from chimera.core.enums import EmploymentType
from chimera.db.models import BankAccount, LegalEntity, LLCComplianceProfile, Opportunity
from chimera.entities.enums import EntityOrigin, EntityStatus
from chimera.entities.settings import EntitiesSettings
from chimera.treasury.enums import AccountPurpose, BankProviderKind


def entities_settings(**overrides: Any) -> EntitiesSettings:
    base: dict[str, Any] = {"home_state": "WY"}
    return EntitiesSettings(_env_file=None, **(base | overrides))  # type: ignore[call-arg]


async def make_opportunity(
    session: AsyncSession,
    *,
    employment_type: EmploymentType = EmploymentType.CONTRACT,
    location: str | None = None,
    deadline_days: int | None = None,
    raw: dict[str, Any] | None = None,
) -> Opportunity:
    opportunity = Opportunity(
        source="test",
        external_id=uuid.uuid4().hex,
        title="Data engineering engagement",
        employment_type=employment_type,
        original_text="Build a data pipeline.",
        location=location,
        response_deadline=(
            datetime.now(UTC) + timedelta(days=deadline_days) if deadline_days is not None else None
        ),
        raw=raw or {},
    )
    session.add(opportunity)
    await session.commit()
    return opportunity


async def make_profile(
    session: AsyncSession, *, expires_in_days: int = 200
) -> LLCComplianceProfile:
    profile = LLCComplianceProfile(
        entity_name="Acme LLC",
        uei=uuid.uuid4().hex[:12].upper(),
        cage_code=uuid.uuid4().hex[:5].upper(),
        sam_expiration_date=date.today() + timedelta(days=expires_in_days),
    )
    session.add(profile)
    await session.commit()
    return profile


async def make_entity(
    session: AsyncSession,
    *,
    name: str = "Acme LLC",
    state: str = "WY",
    status: EntityStatus = EntityStatus.ACTIVE,
    ein: str | None = "12-3456789",
    ein_verified: bool = True,
    origin: EntityOrigin = EntityOrigin.EXTERNAL,
    qualified: list[str] | None = None,
    llc_profile_id: uuid.UUID | None = None,
    govcon: bool = False,
    **fields: Any,
) -> LegalEntity:
    entity = LegalEntity(
        legal_name=name,
        formation_state=state,
        foreign_qualified_states=qualified or [],
        status=status,
        origin=origin,
        ein=ein,
        ein_verified_at=datetime.now(UTC) if ein and ein_verified else None,
        ein_verified_by="Jo" if ein and ein_verified else None,
        llc_profile_id=llc_profile_id,
        govcon_intended=govcon,
        **fields,
    )
    session.add(entity)
    await session.commit()
    return entity


async def make_account(
    session: AsyncSession,
    entity: LegalEntity,
    purpose: AccountPurpose = AccountPurpose.OPERATING,
    *,
    external_id: str | None = None,
    token_env: str = "MERCURY_TOKEN_A",
    verified: bool = True,
    provider: BankProviderKind = BankProviderKind.MERCURY,
) -> BankAccount:
    account = BankAccount(
        entity_id=entity.id,
        provider=provider,
        purpose=purpose,
        external_account_id=external_id or f"ext-{uuid.uuid4().hex[:8]}",
        token_env=token_env,
        last4="1234",
        verified_at=datetime.now(UTC) if verified else None,
        verified_by="Jo" if verified else None,
    )
    session.add(account)
    await session.commit()
    return account
