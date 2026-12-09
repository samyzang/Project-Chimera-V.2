"""Module 6b endpoints: bank accounts, payees, standing rules, transfers, owner draws.

Chimera never creates or edits a payee at the bank and never holds a token: an
account names the environment variable that holds its entity's own token.
Approving a transfer queues its execution; a worker sends it once.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from decimal import Decimal
from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from chimera.api.deps import Session
from chimera.api.entities import Name, domain_errors, queue
from chimera.db.models import BankAccount, BankTransactionRecord, LegalEntity, Payee, Transfer
from chimera.db.models import TransferRule as TransferRuleRow
from chimera.entities.actions import refresh_entity
from chimera.treasury.engine import (
    approve_rule,
    approve_transfer,
    pause_rule,
    propose_rule,
    reject_transfer,
    request_transfer,
)
from chimera.treasury.enums import (
    AccountPurpose,
    BankProviderKind,
    PaymentRail,
    TransferCharacter,
    TransferOrigin,
    TransferRuleKind,
    TransferRuleStatus,
    TransferStatus,
)

router = APIRouter(tags=["treasury"])

EXECUTE_TRANSFER_TASK = "chimera.treasury.execute_transfer"
Money = Annotated[Decimal, Field(gt=0, max_digits=14, decimal_places=2)]


class AccountIn(BaseModel):
    entity_id: uuid.UUID
    provider: BankProviderKind
    purpose: AccountPurpose
    external_account_id: str | None = Field(default=None, max_length=255)
    last4: str | None = Field(default=None, pattern=r"^[0-9]{4}$")
    token_env: str | None = Field(
        default=None,
        pattern=r"^[A-Z][A-Z0-9_]{1,127}$",
        description="NAME of the env var holding this entity's own bank token; never the token.",
    )


class AccountOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    entity_id: uuid.UUID
    provider: BankProviderKind
    purpose: AccountPurpose
    external_account_id: str | None
    last4: str | None
    token_env: str | None
    verified_at: datetime | None
    verified_by: str | None


class VerifyIn(BaseModel):
    verified_by: Name


class PayeeOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    entity_id: uuid.UUID
    name: str
    provider_recipient_id: str
    first_seen_at: datetime
    details_changed_at: datetime | None
    active: bool
    linked_account_id: uuid.UUID | None
    linked_by: str | None


class PayeeLinkIn(BaseModel):
    account_id: uuid.UUID
    linked_by: Name


class RuleIn(BaseModel):
    entity_id: uuid.UUID
    from_account_id: uuid.UUID
    to_account_id: uuid.UUID
    kind: TransferRuleKind
    parameters: dict[str, Any]
    per_transfer_cap: Money
    monthly_cap: Money
    description: str | None = Field(default=None, max_length=2000)


class RuleOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    entity_id: uuid.UUID
    from_account_id: uuid.UUID
    to_account_id: uuid.UUID
    kind: TransferRuleKind
    parameters: dict[str, Any]
    per_transfer_cap: Decimal
    monthly_cap: Decimal
    status: TransferRuleStatus
    description: str | None
    approved_by: str | None
    approved_at: datetime | None


class ApproveIn(BaseModel):
    approved_by: Name


class RejectIn(BaseModel):
    rejected_by: Name


class TransferOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    entity_id: uuid.UUID
    from_account_id: uuid.UUID
    to_account_id: uuid.UUID | None
    payee_id: uuid.UUID | None
    amount: Decimal
    status: TransferStatus
    origin: TransferOrigin
    character: TransferCharacter
    rail: PaymentRail
    rule_id: uuid.UUID | None
    within_rule_limits: bool
    source_transaction_id: str | None
    idempotency_key: str
    requested_by: str | None
    approved_by: str | None
    approved_at: datetime | None
    rejected_by: str | None
    external_id: str | None
    sent_at: datetime | None
    settled_at: datetime | None
    reason: str | None
    error: str | None
    created_at: datetime


class ApproveTransferOut(BaseModel):
    transfer: TransferOut
    execution_queued: bool


class TransferRequestIn(BaseModel):
    """A one-off transfer: to another entity, a third party, tax or payroll."""

    entity_id: uuid.UUID
    from_account_id: uuid.UUID
    amount: Money
    character: TransferCharacter
    rail: PaymentRail = PaymentRail.ACH
    to_account_id: uuid.UUID | None = None
    payee_id: uuid.UUID | None = None
    requested_by: Name
    reason: str | None = Field(default=None, max_length=2000)


class OwnerDrawIn(BaseModel):
    """A distribution to the owner, to a payee the owner created in the entity's bank."""

    entity_id: uuid.UUID
    from_account_id: uuid.UUID
    payee_id: uuid.UUID
    amount: Money
    rail: PaymentRail = PaymentRail.ACH
    requested_by: Name
    reason: str | None = Field(default=None, max_length=2000)


class FlagOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    bank_account_id: uuid.UUID
    entity_id: uuid.UUID
    external_id: str
    amount: Decimal
    status: str
    kind: str | None
    counterparty_name: str | None
    posted_at: datetime | None
    flag_reason: str | None


# --------------------------------------------------------------------------- accounts


@router.get("/treasury/accounts", response_model=list[AccountOut])
async def list_accounts(session: Session, entity_id: uuid.UUID | None = None) -> list[BankAccount]:
    stmt = select(BankAccount).order_by(BankAccount.created_at)
    if entity_id is not None:
        stmt = stmt.where(BankAccount.entity_id == entity_id)
    return list((await session.scalars(stmt)).all())


@router.post("/treasury/accounts", response_model=AccountOut, status_code=status.HTTP_201_CREATED)
async def register_account(body: AccountIn, session: Session) -> BankAccount:
    """Register an account the human opened. It is unverified until the human verifies it."""
    if await session.get(LegalEntity, body.entity_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "entity not found")
    account = BankAccount(**body.model_dump())
    session.add(account)
    await session.commit()
    return account


@router.post("/treasury/accounts/{account_id}/verify", response_model=AccountOut)
async def verify_account(account_id: uuid.UUID, body: VerifyIn, session: Session) -> BankAccount:
    """The human confirms the account is the entity's own (name, last 4, token scope)."""
    account = await session.get(BankAccount, account_id)
    if account is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "bank account not found")
    account.verified_at = datetime.now(UTC)
    account.verified_by = body.verified_by
    await session.flush()
    entity = await session.get(LegalEntity, account.entity_id)
    if entity is not None:
        await refresh_entity(session, entity)
    await session.commit()
    return account


# --------------------------------------------------------------------------- payees


@router.get("/treasury/payees", response_model=list[PayeeOut])
async def list_payees(session: Session, entity_id: uuid.UUID | None = None) -> list[Payee]:
    """Payees mirrored from the bank (created there by the human, never by Chimera)."""
    stmt = select(Payee).order_by(Payee.first_seen_at)
    if entity_id is not None:
        stmt = stmt.where(Payee.entity_id == entity_id)
    return list((await session.scalars(stmt)).all())


@router.post("/treasury/payees/{payee_id}/link", response_model=PayeeOut)
async def link_payee(payee_id: uuid.UUID, body: PayeeLinkIn, session: Session) -> Payee:
    """Mark a payee as an account of another of the user's entities (intercompany)."""
    payee = await session.get(Payee, payee_id)
    if payee is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "payee not found")
    account = await session.get(BankAccount, body.account_id)
    if account is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "bank account not found")
    if account.entity_id == payee.entity_id:
        raise HTTPException(status.HTTP_409_CONFLICT, "use a standing rule for own accounts")
    payee.linked_account_id = account.id
    payee.linked_by = body.linked_by
    await session.commit()
    return payee


# --------------------------------------------------------------------------- rules


@router.get("/treasury/rules", response_model=list[RuleOut])
async def list_rules(session: Session, entity_id: uuid.UUID | None = None) -> list[TransferRuleRow]:
    stmt = select(TransferRuleRow).order_by(TransferRuleRow.created_at)
    if entity_id is not None:
        stmt = stmt.where(TransferRuleRow.entity_id == entity_id)
    return list((await session.scalars(stmt)).all())


@router.post("/treasury/rules", response_model=RuleOut, status_code=status.HTTP_201_CREATED)
async def create_rule(body: RuleIn, session: Session) -> TransferRuleRow:
    """Propose a standing rule between one entity's own accounts. Inactive until approved."""
    with domain_errors():
        rule = await propose_rule(session, **body.model_dump())
    await session.commit()
    return rule


@router.post("/treasury/rules/{rule_id}/approve", response_model=RuleOut)
async def approve_rule_endpoint(
    rule_id: uuid.UUID, body: ApproveIn, session: Session
) -> TransferRuleRow:
    with domain_errors():
        rule = await approve_rule(session, rule_id, body.approved_by)
    await session.commit()
    return rule


@router.post("/treasury/rules/{rule_id}/pause", response_model=RuleOut)
async def pause_rule_endpoint(rule_id: uuid.UUID, session: Session) -> TransferRuleRow:
    with domain_errors():
        rule = await pause_rule(session, rule_id)
    await session.commit()
    return rule


# --------------------------------------------------------------------------- transfers


@router.get("/treasury/transfers", response_model=list[TransferOut])
async def list_transfers(
    session: Session,
    status_: Annotated[TransferStatus | None, Query(alias="status")] = None,
    entity_id: uuid.UUID | None = None,
) -> list[Transfer]:
    stmt = select(Transfer).order_by(Transfer.created_at)
    if status_ is not None:
        stmt = stmt.where(Transfer.status == status_)
    if entity_id is not None:
        stmt = stmt.where(Transfer.entity_id == entity_id)
    return list((await session.scalars(stmt)).all())


@router.post("/treasury/transfers", response_model=TransferOut, status_code=status.HTTP_201_CREATED)
async def create_transfer(body: TransferRequestIn, session: Session) -> Transfer:
    """Request a one-off transfer. It waits as PROPOSED for a human approval."""
    with domain_errors():
        transfer = await request_transfer(session, **body.model_dump())
    await session.commit()
    return transfer


@router.post(
    "/treasury/owner-draws", response_model=TransferOut, status_code=status.HTTP_201_CREATED
)
async def request_owner_draw(body: OwnerDrawIn, session: Session) -> Transfer:
    """Request an owner draw from one entity. It waits as PROPOSED for a human approval."""
    with domain_errors():
        transfer = await request_transfer(
            session, character=TransferCharacter.OWNER_DRAW, **body.model_dump()
        )
    await session.commit()
    return transfer


@router.post("/treasury/transfers/{transfer_id}/approve", response_model=ApproveTransferOut)
async def approve_transfer_endpoint(
    transfer_id: uuid.UUID, body: ApproveIn, session: Session
) -> ApproveTransferOut:
    """Approve a PROPOSED transfer; a worker sends it once."""
    with domain_errors():
        transfer = await approve_transfer(session, transfer_id, body.approved_by)
    await session.commit()
    queued = queue(EXECUTE_TRANSFER_TASK, transfer.id)
    return ApproveTransferOut(
        transfer=TransferOut.model_validate(transfer), execution_queued=queued
    )


@router.post("/treasury/transfers/{transfer_id}/reject", response_model=TransferOut)
async def reject_transfer_endpoint(
    transfer_id: uuid.UUID, body: RejectIn, session: Session
) -> Transfer:
    with domain_errors():
        transfer = await reject_transfer(session, transfer_id, body.rejected_by)
    await session.commit()
    return transfer


@router.get("/treasury/flags", response_model=list[FlagOut])
async def list_flags(session: Session) -> list[BankTransactionRecord]:
    """Bank transactions Chimera did not expect (e.g. an outflow to an unknown payee)."""
    rows = await session.scalars(
        select(BankTransactionRecord)
        .where(BankTransactionRecord.flagged.is_(True))
        .order_by(BankTransactionRecord.posted_at.desc())
    )
    return list(rows.all())
