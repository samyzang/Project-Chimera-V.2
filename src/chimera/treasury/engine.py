"""Treasury engine: bank sync, standing rules, the approval gate, execution, reconciliation.

Nothing here commits; callers own the transaction.

Autonomy (a transfer that runs with no fresh human approval) needs **all** of:

* an ACTIVE rule the human approved;
* both accounts belong to the rule's entity, are verified by the human and
  reachable through the bank's API (an internal book transfer);
* the amount comes from a settled deposit recorded from bank data;
* the amount is within the rule's per-transfer cap and what is left of its
  monthly cap;
* the idempotency key ``{rule_id}:{source_transaction_id}`` is new.

If any fails, the engine records **one** PROPOSED transfer for the **full**
amount and waits for the human. It never splits, trims or re-times an amount to
fit a cap or threshold (that would be structuring, 31 U.S.C. 5324).

Always a fresh human approval: other entities (also needs a signed
intercompany agreement recorded on both entities), owner draws, payments to
third parties, tax and payroll, anything over a limit. Wires are never sent by
the API. A payee must exist in the bank (created there by the human) and be
past its cooling-off period. Execution happens only from an APPROVED transfer
row, under a row lock, once: the status check and the bank's idempotency key
make a second run a no-op.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from decimal import ROUND_DOWN, Decimal, InvalidOperation
from typing import Any

from pydantic import BaseModel, Field
from sqlalchemy import and_, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from chimera.db.models import (
    BankAccount,
    BankTransactionRecord,
    IntercompanyAgreement,
    LegalEntity,
    Payee,
    Transfer,
    TransferRule,
)
from chimera.entities.errors import (
    ActionInputError,
    ActionStateError,
    EntityNotFoundError,
    ProviderError,
)
from chimera.treasury.enums import (
    BankProviderKind,
    PaymentRail,
    TransferCharacter,
    TransferOrigin,
    TransferRuleKind,
    TransferRuleStatus,
    TransferStatus,
)
from chimera.treasury.providers import (
    FAILED,
    AccountNotOwnedError,
    BankProvider,
    BankTransientError,
)
from chimera.treasury.settings import TreasurySettings, get_treasury_settings

CENT = Decimal("0.01")
ProviderFactory = Callable[[BankAccount], BankProvider]
# Counted against a rule's monthly cap: money moving or moved under it this month.
_MOVING = (TransferStatus.APPROVED, TransferStatus.SENT, TransferStatus.SETTLED)
_IN_FLIGHT = (TransferStatus.PROPOSED, TransferStatus.APPROVED, TransferStatus.SENT)


def _now(now: datetime | None) -> datetime:
    return now or datetime.now(UTC)


def _month_start(now: datetime) -> datetime:
    return datetime(now.year, now.month, 1, tzinfo=UTC)


async def _account(session: AsyncSession, account_id: uuid.UUID | None) -> BankAccount | None:
    return None if account_id is None else await session.get(BankAccount, account_id)


# --------------------------------------------------------------------------- payees


def payee_ready_at(payee: Payee, settings: TreasurySettings) -> datetime:
    """When the cooling-off period ends: N days after first seen or last detail change."""
    start = max(payee.first_seen_at, payee.details_changed_at or payee.first_seen_at)
    return start + timedelta(days=settings.payee_cooling_off_days)


async def sync_payees(
    session: AsyncSession, entity_id: uuid.UUID, provider: BankProvider, now: datetime
) -> int:
    """Mirror the bank's recipients. Chimera never creates or edits one at the bank."""
    recipients = await provider.list_recipients()
    existing = {
        p.provider_recipient_id: p
        for p in (await session.scalars(select(Payee).where(Payee.entity_id == entity_id))).all()
    }
    new = 0
    for r in recipients:
        payee = existing.pop(r.id, None)
        if payee is None:
            session.add(
                Payee(
                    entity_id=entity_id,
                    name=r.name,
                    provider_recipient_id=r.id,
                    first_seen_at=now,
                    details_fingerprint=r.fingerprint,
                    active=r.active,
                )
            )
            new += 1
            continue
        if payee.details_fingerprint != r.fingerprint:
            payee.details_fingerprint = r.fingerprint
            payee.details_changed_at = now  # restarts the cooling-off period
        payee.name = r.name
        payee.active = r.active
    for gone in existing.values():
        gone.active = False
    await session.flush()
    return new


# --------------------------------------------------------------------------- polling


class PollBanksResult(BaseModel):
    accounts: int = 0
    transactions_new: int = 0
    payees_new: int = 0
    autonomous: list[uuid.UUID] = Field(default_factory=list)
    proposed: list[uuid.UUID] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)


async def poll_account(
    session: AsyncSession,
    account: BankAccount,
    provider: BankProvider,
    result: PollBanksResult,
    *,
    settings: TreasurySettings,
    now: datetime,
    sync_recipients: bool = True,
) -> None:
    """Record new transactions of one verified account and apply rules to settled deposits."""
    if account.external_account_id is None:
        return
    seen = {a.id: a for a in await provider.list_accounts()}
    info = seen.get(account.external_account_id)
    if provider.name != "manual" and info is None:
        raise AccountNotOwnedError(
            f"account {account.external_account_id} is not visible to its entity's token"
        )
    if sync_recipients:
        result.payees_new += await sync_payees(session, account.entity_id, provider, now)
    start = (now - timedelta(days=settings.poll_lookback_days)).date()
    for tx in await provider.list_transactions(account.external_account_id, start=start):
        record = await session.scalar(
            select(BankTransactionRecord).where(
                BankTransactionRecord.bank_account_id == account.id,
                BankTransactionRecord.external_id == tx.id,
            )
        )
        if record is None:
            record = BankTransactionRecord(
                bank_account_id=account.id,
                entity_id=account.entity_id,
                external_id=tx.id,
                amount=tx.amount,
                status=tx.status,
                kind=tx.kind,
                counterparty_id=tx.counterparty_id,
                counterparty_name=tx.counterparty_name,
                posted_at=tx.posted_at,
                settled=tx.settled,
            )
            session.add(record)
            result.transactions_new += 1
        else:
            record.status = tx.status
            record.settled = tx.settled
            record.posted_at = tx.posted_at
        await session.flush()
        if tx.settled and tx.is_deposit and record.rules_applied_at is None:
            balance = info.available_balance if info else None
            for transfer in await apply_rules(session, record, balance=balance, now=now):
                target = result.autonomous if transfer.within_rule_limits else result.proposed
                target.append(transfer.id)
    result.accounts += 1


async def poll_banks(
    session: AsyncSession,
    factory: ProviderFactory,
    *,
    settings: TreasurySettings | None = None,
    now: datetime | None = None,
) -> PollBanksResult:
    """One beat over every human-verified API account."""
    settings = settings or get_treasury_settings()
    now = _now(now)
    result = PollBanksResult()
    accounts = await session.scalars(
        select(BankAccount)
        .where(
            BankAccount.verified_at.is_not(None),
            BankAccount.provider == BankProviderKind.MERCURY,
        )
        .order_by(BankAccount.created_at)
    )
    synced: set[tuple[uuid.UUID, str | None]] = set()
    for account in accounts.all():
        key = (account.entity_id, account.token_env)
        try:
            await poll_account(
                session,
                account,
                factory(account),
                result,
                settings=settings,
                now=now,
                sync_recipients=key not in synced,
            )
            synced.add(key)
        except ProviderError as exc:
            result.errors.append(f"account {account.id}: {exc}")
    await session.flush()
    return result


# --------------------------------------------------------------------------- rules


def _parameter(rule: TransferRule, name: str) -> Decimal:
    try:
        return Decimal(str(rule.parameters[name]))
    except (KeyError, InvalidOperation) as exc:
        raise ActionInputError(f"rule parameter {name!r} is missing or not a number") from exc


async def _rule_used_this_month(
    session: AsyncSession, rule: TransferRule, now: datetime
) -> Decimal:
    used = await session.scalar(
        select(func.coalesce(func.sum(Transfer.amount), 0)).where(
            Transfer.rule_id == rule.id,
            Transfer.status.in_(_MOVING),
            Transfer.created_at >= _month_start(now),
        )
    )
    return Decimal(used or 0)


async def _rule_amount(
    session: AsyncSession,
    rule: TransferRule,
    record: BankTransactionRecord,
    balance: Decimal | None,
) -> Decimal | None:
    if rule.kind is TransferRuleKind.PERCENT_OF_DEPOSIT:
        percent = _parameter(rule, "percent")
        return (record.amount * percent / 100).quantize(CENT, rounding=ROUND_DOWN)
    if balance is None:
        return None
    in_flight = await session.scalar(
        select(func.coalesce(func.sum(Transfer.amount), 0)).where(
            Transfer.rule_id == rule.id, Transfer.status.in_(_IN_FLIGHT)
        )
    )
    keep = _parameter(rule, "keep_balance")
    return (balance - keep - Decimal(in_flight or 0)).quantize(CENT, rounding=ROUND_DOWN)


async def autonomy_blockers(
    session: AsyncSession, rule: TransferRule, amount: Decimal, now: datetime
) -> list[str]:
    """Why a rule transfer of ``amount`` may not run unattended (empty when it may)."""
    why: list[str] = []
    if rule.status is not TransferRuleStatus.ACTIVE or rule.approved_at is None:
        why.append("the rule is not ACTIVE and approved")
    source = await _account(session, rule.from_account_id)
    target = await _account(session, rule.to_account_id)
    for label, acc in (("source", source), ("destination", target)):
        if acc is None:
            why.append(f"the {label} account is missing")
            continue
        if acc.entity_id != rule.entity_id:
            why.append(f"the {label} account belongs to another entity")
        if acc.verified_at is None:
            why.append(f"the {label} account is not verified by a human")
        if acc.provider is not BankProviderKind.MERCURY:
            why.append(f"the {label} account has no API; move it yourself")
    if source and target and source.token_env != target.token_env:
        why.append("the two accounts use different bank tokens")
    if amount > rule.per_transfer_cap:
        why.append(f"{amount} is over the per-transfer cap of {rule.per_transfer_cap}")
    used = await _rule_used_this_month(session, rule, now)
    if used + amount > rule.monthly_cap:
        why.append(
            f"{amount} would exceed the monthly cap of {rule.monthly_cap} ({used} already used)"
        )
    return why


async def apply_rules(
    session: AsyncSession,
    record: BankTransactionRecord,
    *,
    balance: Decimal | None = None,
    now: datetime | None = None,
) -> list[Transfer]:
    """Apply every ACTIVE rule on the deposit's account to one settled deposit, once."""
    now = _now(now)
    if not record.settled or record.amount <= 0 or record.rules_applied_at is not None:
        return []
    rules = await session.scalars(
        select(TransferRule)
        .where(
            TransferRule.from_account_id == record.bank_account_id,
            TransferRule.status == TransferRuleStatus.ACTIVE,
        )
        .order_by(TransferRule.created_at)
        .with_for_update()  # serializes the monthly-cap arithmetic per rule
    )
    created: list[Transfer] = []
    for rule in rules.all():
        key = f"{rule.id}:{record.external_id}"
        if await session.scalar(select(Transfer.id).where(Transfer.idempotency_key == key)):
            continue
        amount = await _rule_amount(session, rule, record, balance)
        if amount is None or amount <= 0:
            continue
        why = await autonomy_blockers(session, rule, amount, now)
        transfer = Transfer(
            entity_id=rule.entity_id,
            from_account_id=rule.from_account_id,
            to_account_id=rule.to_account_id,
            amount=amount,  # always the full amount, never split to fit a cap
            status=TransferStatus.PROPOSED if why else TransferStatus.APPROVED,
            origin=TransferOrigin.RULE,
            character=TransferCharacter.OWN_ACCOUNT,
            rail=PaymentRail.INTERNAL,
            rule_id=rule.id,
            within_rule_limits=not why,
            source_transaction_id=record.external_id,
            idempotency_key=key,
            reason=("Needs your approval: " + "; ".join(why))
            if why
            else f"Standing rule {rule.kind.value} on deposit {record.external_id}",
        )
        try:
            async with session.begin_nested():
                session.add(transfer)
                await session.flush()
        except IntegrityError:  # another worker recorded it first
            continue
        created.append(transfer)
        record.transfer_id = transfer.id
    record.rules_applied_at = now
    await session.flush()
    return created


def _validate_parameters(kind: TransferRuleKind, parameters: dict[str, Any]) -> dict[str, str]:
    name = "percent" if kind is TransferRuleKind.PERCENT_OF_DEPOSIT else "keep_balance"
    try:
        value = Decimal(str(parameters[name]))
    except (KeyError, InvalidOperation) as exc:
        raise ActionInputError(f"{kind.value} needs a numeric {name!r} parameter") from exc
    if kind is TransferRuleKind.PERCENT_OF_DEPOSIT and not Decimal(0) < value <= 100:
        raise ActionInputError("percent must be above 0 and at most 100")
    if value < 0:
        raise ActionInputError(f"{name} must not be negative")
    return {name: str(value)}


async def propose_rule(
    session: AsyncSession,
    *,
    entity_id: uuid.UUID,
    from_account_id: uuid.UUID,
    to_account_id: uuid.UUID,
    kind: TransferRuleKind,
    parameters: dict[str, Any],
    per_transfer_cap: Decimal,
    monthly_cap: Decimal,
    description: str | None = None,
) -> TransferRule:
    if await session.get(LegalEntity, entity_id) is None:
        raise EntityNotFoundError(f"entity {entity_id} not found")
    for account_id in (from_account_id, to_account_id):
        account = await _account(session, account_id)
        if account is None:
            raise EntityNotFoundError(f"bank account {account_id} not found")
        if account.entity_id != entity_id:
            raise ActionInputError(
                "a standing rule moves money between one entity's own accounts only"
            )
    if from_account_id == to_account_id:
        raise ActionInputError("the two accounts must differ")
    rule = TransferRule(
        entity_id=entity_id,
        from_account_id=from_account_id,
        to_account_id=to_account_id,
        kind=kind,
        parameters=_validate_parameters(kind, parameters),
        per_transfer_cap=per_transfer_cap.quantize(CENT),
        monthly_cap=monthly_cap.quantize(CENT),
        status=TransferRuleStatus.PROPOSED,
        description=description,
    )
    session.add(rule)
    await session.flush()
    return rule


async def _locked_rule(session: AsyncSession, rule_id: uuid.UUID) -> TransferRule:
    rule = await session.scalar(
        select(TransferRule).where(TransferRule.id == rule_id).with_for_update()
    )
    if rule is None:
        raise EntityNotFoundError(f"transfer rule {rule_id} not found")
    return rule


async def approve_rule(
    session: AsyncSession, rule_id: uuid.UUID, approved_by: str, now: datetime | None = None
) -> TransferRule:
    rule = await _locked_rule(session, rule_id)
    if rule.status is TransferRuleStatus.ACTIVE:
        raise ActionStateError("the rule is already ACTIVE")
    for account_id in (rule.from_account_id, rule.to_account_id):
        account = await _account(session, account_id)
        if account is None or account.verified_at is None:
            raise ActionStateError("verify both accounts before approving the rule")
    rule.status = TransferRuleStatus.ACTIVE
    rule.approved_by = approved_by
    rule.approved_at = _now(now)
    await session.flush()
    return rule


async def pause_rule(session: AsyncSession, rule_id: uuid.UUID) -> TransferRule:
    rule = await _locked_rule(session, rule_id)
    rule.status = TransferRuleStatus.PAUSED
    await session.flush()
    return rule


# --------------------------------------------------------------------------- requests


async def request_transfer(
    session: AsyncSession,
    *,
    entity_id: uuid.UUID,
    from_account_id: uuid.UUID,
    amount: Decimal,
    character: TransferCharacter,
    requested_by: str,
    rail: PaymentRail = PaymentRail.ACH,
    to_account_id: uuid.UUID | None = None,
    payee_id: uuid.UUID | None = None,
    reason: str | None = None,
) -> Transfer:
    """Record a one-off transfer as PROPOSED. It always needs a fresh human approval."""
    amount = amount.quantize(CENT)
    if amount <= 0:
        raise ActionInputError("amount must be positive")
    if rail is PaymentRail.WIRE:
        raise ActionInputError("Chimera does not send wires; send it in the bank's app")
    if (to_account_id is None) == (payee_id is None):
        raise ActionInputError("give exactly one of to_account_id or payee_id")
    source = await _account(session, from_account_id)
    if source is None:
        raise EntityNotFoundError(f"bank account {from_account_id} not found")
    if source.entity_id != entity_id:
        raise ActionInputError("the source account belongs to another entity")
    if to_account_id is not None:
        target = await _account(session, to_account_id)
        if target is None:
            raise EntityNotFoundError(f"bank account {to_account_id} not found")
        rail = PaymentRail.INTERNAL if target.entity_id == entity_id else rail
    if payee_id is not None:
        payee = await session.get(Payee, payee_id)
        if payee is None:
            raise EntityNotFoundError(f"payee {payee_id} not found")
        if payee.entity_id != entity_id:
            raise ActionInputError("the payee belongs to another entity's bank")
        if character is TransferCharacter.OWNER_DRAW and payee.linked_account_id is not None:
            raise ActionInputError("an owner draw goes to the owner's own account, not an entity's")
    transfer = Transfer(
        entity_id=entity_id,
        from_account_id=from_account_id,
        to_account_id=to_account_id,
        payee_id=payee_id,
        amount=amount,
        status=TransferStatus.PROPOSED,
        origin=TransferOrigin.REQUEST,
        character=character,
        rail=rail,
        within_rule_limits=False,
        idempotency_key=f"request:{uuid.uuid4().hex}",
        requested_by=requested_by,
        reason=reason,
    )
    session.add(transfer)
    await session.flush()
    return transfer


# --------------------------------------------------------------------------- the gate


async def intercompany_ok(session: AsyncSession, a: uuid.UUID, b: uuid.UUID, today: date) -> bool:
    """A signed, unexpired intercompany agreement is recorded on *both* entities."""
    rows = await session.scalars(
        select(IntercompanyAgreement).where(
            or_(
                and_(
                    IntercompanyAgreement.entity_id == a,
                    IntercompanyAgreement.counterparty_entity_id == b,
                ),
                and_(
                    IntercompanyAgreement.entity_id == b,
                    IntercompanyAgreement.counterparty_entity_id == a,
                ),
            )
        )
    )
    sides = {
        r.entity_id
        for r in rows.all()
        if r.signed_on <= today and (r.expires_on is None or r.expires_on >= today)
    }
    return sides == {a, b}


async def transfer_blockers(
    session: AsyncSession,
    transfer: Transfer,
    *,
    settings: TreasurySettings,
    now: datetime,
    approving: bool = False,
) -> list[str]:
    """Why this transfer may not be sent now (empty when it may)."""
    why: list[str] = []
    source = await _account(session, transfer.from_account_id)
    if source is None or source.entity_id != transfer.entity_id:
        why.append("the source account is not the entity's own")
    elif source.verified_at is None:
        why.append("the source account is not verified by a human")
    destination_entity: uuid.UUID | None = None
    if transfer.to_account_id is not None:
        target = await _account(session, transfer.to_account_id)
        if target is None or target.verified_at is None:
            why.append("the destination account is not verified by a human")
        else:
            destination_entity = target.entity_id
    if transfer.payee_id is not None:
        payee = await session.get(Payee, transfer.payee_id)
        if payee is None or payee.entity_id != transfer.entity_id or not payee.active:
            why.append("the payee is not an active recipient in this entity's bank")
        else:
            ready = payee_ready_at(payee, settings)
            if ready > now:
                why.append(f"the payee is in its cooling-off period until {ready.isoformat()}")
            linked = await _account(session, payee.linked_account_id)
            if linked is not None:
                destination_entity = linked.entity_id
    if transfer.rail is PaymentRail.WIRE:
        why.append("wires are sent by the human in the bank's app")
    crosses = destination_entity is not None and destination_entity != transfer.entity_id
    if crosses:
        assert destination_entity is not None
        if transfer.character is not TransferCharacter.INTERCOMPANY:
            why.append("money to another entity must be an INTERCOMPANY transfer")
        if not await intercompany_ok(session, transfer.entity_id, destination_entity, now.date()):
            why.append("no signed intercompany agreement is recorded on both entities")
    elif transfer.character is TransferCharacter.INTERCOMPANY:
        why.append("link the payee to the other entity's account to send an intercompany transfer")
    if not approving and transfer.approved_at is None:
        rule = await session.get(TransferRule, transfer.rule_id) if transfer.rule_id else None
        if not (
            transfer.within_rule_limits
            and rule is not None
            and rule.status is TransferRuleStatus.ACTIVE
            and rule.entity_id == transfer.entity_id
            and not crosses
            and transfer.character is TransferCharacter.OWN_ACCOUNT
        ):
            why.append("needs a human approval")
    return why


async def _locked_transfer(session: AsyncSession, transfer_id: uuid.UUID) -> Transfer:
    transfer = await session.scalar(
        select(Transfer).where(Transfer.id == transfer_id).with_for_update()
    )
    if transfer is None:
        raise EntityNotFoundError(f"transfer {transfer_id} not found")
    return transfer


async def approve_transfer(
    session: AsyncSession,
    transfer_id: uuid.UUID,
    approved_by: str,
    *,
    settings: TreasurySettings | None = None,
    now: datetime | None = None,
) -> Transfer:
    settings = settings or get_treasury_settings()
    now = _now(now)
    transfer = await _locked_transfer(session, transfer_id)
    if transfer.status is not TransferStatus.PROPOSED:
        raise ActionStateError(f"transfer is {transfer.status.value}, not PROPOSED")
    why = await transfer_blockers(session, transfer, settings=settings, now=now, approving=True)
    if why:
        raise ActionStateError("; ".join(why))
    transfer.status = TransferStatus.APPROVED
    transfer.approved_by = approved_by
    transfer.approved_at = now
    await session.flush()
    return transfer


async def reject_transfer(
    session: AsyncSession, transfer_id: uuid.UUID, rejected_by: str
) -> Transfer:
    transfer = await _locked_transfer(session, transfer_id)
    if transfer.status not in (TransferStatus.PROPOSED, TransferStatus.APPROVED):
        raise ActionStateError(f"transfer is {transfer.status.value}; it was already sent")
    transfer.status = TransferStatus.REJECTED
    transfer.rejected_by = rejected_by
    await session.flush()
    return transfer


async def execute_transfer(
    session: AsyncSession,
    transfer_id: uuid.UUID,
    factory: ProviderFactory,
    *,
    settings: TreasurySettings | None = None,
    now: datetime | None = None,
) -> Transfer:
    """Send one APPROVED transfer, exactly once. Any other status is a no-op."""
    settings = settings or get_treasury_settings()
    now = _now(now)
    transfer = await _locked_transfer(session, transfer_id)
    if transfer.status is not TransferStatus.APPROVED or transfer.external_id is not None:
        return transfer
    why = await transfer_blockers(session, transfer, settings=settings, now=now)
    if why:
        transfer.status = TransferStatus.FAILED
        transfer.error = "; ".join(why)
        await session.flush()
        return transfer
    source = await _account(session, transfer.from_account_id)
    assert source is not None and source.external_account_id is not None
    target = await _account(session, transfer.to_account_id)
    payee = await session.get(Payee, transfer.payee_id) if transfer.payee_id else None
    try:
        sent = await factory(source).send_money(
            from_account_id=source.external_account_id,
            amount=transfer.amount,
            idempotency_key=transfer.idempotency_key,
            rail=transfer.rail,
            to_account_id=target.external_account_id if target else None,
            recipient_id=payee.provider_recipient_id if payee else None,
            note=f"chimera {transfer.id}",
        )
    except BankTransientError as exc:
        # It may have reached the bank: stay APPROVED; a retry reuses the same key.
        transfer.error = str(exc)
        await session.flush()
        return transfer
    except ProviderError as exc:
        transfer.status = TransferStatus.FAILED
        transfer.error = str(exc)
        await session.flush()
        return transfer
    transfer.status = TransferStatus.SENT
    transfer.external_id = sent.external_id
    transfer.sent_at = now
    transfer.error = None
    await session.flush()
    return transfer


# --------------------------------------------------------------------------- reconciliation


class ReconcileResult(BaseModel):
    settled: int = 0
    failed: int = 0
    flagged: int = 0
    errors: list[str] = Field(default_factory=list)


async def reconcile(
    session: AsyncSession, factory: ProviderFactory, *, now: datetime | None = None
) -> ReconcileResult:
    """Daily: settle or fail SENT transfers from bank data; flag unexpected outflows."""
    now = _now(now)
    result = ReconcileResult()
    sent = await session.scalars(select(Transfer).where(Transfer.status == TransferStatus.SENT))
    for transfer in sent.all():
        source = await _account(session, transfer.from_account_id)
        if source is None or source.external_account_id is None or transfer.external_id is None:
            continue
        try:
            tx = await factory(source).get_transaction(
                source.external_account_id, transfer.external_id
            )
        except ProviderError as exc:
            result.errors.append(f"transfer {transfer.id}: {exc}")
            continue
        if tx.settled:
            transfer.status = TransferStatus.SETTLED
            transfer.settled_at = now
            result.settled += 1
        elif tx.status == FAILED:
            transfer.status = TransferStatus.FAILED
            transfer.error = f"the bank reports {tx.raw_status}"
            result.failed += 1

    outflows = await session.scalars(
        select(BankTransactionRecord).where(
            BankTransactionRecord.amount < 0,
            BankTransactionRecord.transfer_id.is_(None),
            BankTransactionRecord.flagged.is_(False),
        )
    )
    for record in outflows.all():
        ours = await session.scalar(
            select(Transfer).where(
                Transfer.external_id == record.external_id,
                Transfer.from_account_id == record.bank_account_id,
            )
        )
        if ours is not None:
            record.transfer_id = ours.id
            continue
        known = await session.scalar(
            select(Payee.id).where(
                Payee.entity_id == record.entity_id,
                Payee.provider_recipient_id == record.counterparty_id,
            )
        )
        record.flagged = True
        record.flag_reason = "outgoing transaction Chimera did not make" + (
            "" if known else f" to an unknown payee ({record.counterparty_name or 'unnamed'})"
        )
        result.flagged += 1
    await session.flush()
    return result
