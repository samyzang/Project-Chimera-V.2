"""Module 6b against PostgreSQL: rules, the approval gate, execution, reconciliation."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

import httpx
import pytest
from sqlalchemy import select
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
from chimera.entities.errors import ActionInputError, ActionStateError
from chimera.treasury.engine import (
    apply_rules,
    approve_rule,
    approve_transfer,
    execute_transfer,
    poll_banks,
    propose_rule,
    reconcile,
    request_transfer,
    sync_payees,
)
from chimera.treasury.enums import (
    AccountPurpose,
    PaymentRail,
    TransferCharacter,
    TransferOrigin,
    TransferRuleKind,
    TransferRuleStatus,
    TransferStatus,
)
from chimera.treasury.providers import (
    FAILED,
    PENDING,
    SETTLED,
    BankAccountInfo,
    BankProvider,
    BankRecipient,
    BankTransaction,
    BankTransientError,
    MercuryBankProvider,
    SendResult,
)
from chimera.treasury.settings import TreasurySettings
from m6_support import make_account, make_entity

pytestmark = pytest.mark.postgres
SETTINGS = TreasurySettings(  # type: ignore[call-arg]
    _env_file=None, mercury_base_url="https://mercury.test/api/v1", payee_cooling_off_days=3
)


class FakeBank:
    """One Mercury organisation: the accounts and recipients one token can see."""

    name = "mercury"

    def __init__(self) -> None:
        self.accounts: dict[str, Decimal] = {}
        self.transactions: dict[str, list[BankTransaction]] = {}
        self.recipients: list[BankRecipient] = []
        self.sent: list[dict[str, Any]] = []
        self.status: dict[str, BankTransaction] = {}
        self.fail_next: Exception | None = None

    def factory(self, _account: BankAccount) -> BankProvider:
        return self

    def deposit(self, account: str, tx_id: str, amount: str, status: str = SETTLED) -> None:
        self.transactions.setdefault(account, []).append(
            BankTransaction(
                id=tx_id,
                amount=Decimal(amount),
                status=status,
                kind="externalTransfer",
                posted_at=datetime.now(UTC),
            )
        )

    async def list_accounts(self) -> list[BankAccountInfo]:
        return [BankAccountInfo(id=k, available_balance=v) for k, v in self.accounts.items()]

    async def list_transactions(self, account_id: str, *, start: date) -> list[BankTransaction]:
        return list(self.transactions.get(account_id, []))

    async def get_transaction(self, account_id: str, transaction_id: str) -> BankTransaction:
        return self.status[transaction_id]

    async def list_recipients(self) -> list[BankRecipient]:
        return list(self.recipients)

    async def send_money(self, **kwargs: Any) -> SendResult:
        if self.fail_next is not None:
            exc, self.fail_next = self.fail_next, None
            raise exc
        self.sent.append(kwargs)
        return SendResult(external_id=f"out-{len(self.sent)}", status="pending")


async def _two_accounts(
    session: AsyncSession, bank: FakeBank, entity: LegalEntity | None = None
) -> tuple[LegalEntity, BankAccount, BankAccount]:
    entity = entity or await make_entity(session)
    ops = await make_account(session, entity, AccountPurpose.OPERATING, external_id="ops")
    tax = await make_account(session, entity, AccountPurpose.TAX_RESERVE, external_id="tax")
    bank.accounts |= {"ops": Decimal("50000"), "tax": Decimal("0")}
    return entity, ops, tax


async def _rule(
    session: AsyncSession,
    entity: LegalEntity,
    source: BankAccount,
    target: BankAccount,
    *,
    percent: str = "30",
    per_transfer: str = "5000",
    monthly: str = "10000",
) -> TransferRule:
    rule = await propose_rule(
        session,
        entity_id=entity.id,
        from_account_id=source.id,
        to_account_id=target.id,
        kind=TransferRuleKind.PERCENT_OF_DEPOSIT,
        parameters={"percent": percent},
        per_transfer_cap=Decimal(per_transfer),
        monthly_cap=Decimal(monthly),
    )
    await approve_rule(session, rule.id, "Jo")
    await session.commit()
    return rule


async def _transfers(session: AsyncSession) -> list[Transfer]:
    return list((await session.scalars(select(Transfer).order_by(Transfer.created_at))).all())


# --------------------------------------------------------------------------- DB guards


async def test_transfer_cannot_be_sent_without_approval_or_rule(session: AsyncSession) -> None:
    entity, ops, tax = await _two_accounts(session, FakeBank())
    ids = (entity.id, ops.id, tax.id)

    def row(**extra: Any) -> Transfer:
        base: dict[str, Any] = {
            "entity_id": ids[0],
            "from_account_id": ids[1],
            "to_account_id": ids[2],
            "amount": Decimal("10.00"),
            "origin": TransferOrigin.REQUEST,
            "character": TransferCharacter.OWN_ACCOUNT,
            "rail": PaymentRail.INTERNAL,
            "idempotency_key": f"k-{len(extra)}-{datetime.now(UTC).timestamp()}",
        }
        return Transfer(**(base | extra))

    for status_ in (TransferStatus.SENT, TransferStatus.SETTLED):
        session.add(row(status=status_))
        with pytest.raises(IntegrityError, match="sending_requires_approval_or_rule"):
            await session.commit()
        await session.rollback()

    # Rule autonomy is limited to own-account internal transfers.
    session.add(row(status=TransferStatus.APPROVED, within_rule_limits=True))
    with pytest.raises(IntegrityError, match="autonomy_only_own_account"):
        await session.commit()
    await session.rollback()

    session.add(row(status=TransferStatus.SENT, approved_at=datetime.now(UTC), approved_by="Jo"))
    await session.commit()


async def test_rule_needs_verified_accounts_and_one_entity(session: AsyncSession) -> None:
    entity = await make_entity(session)
    other = await make_entity(session, name="Other LLC")
    ops = await make_account(session, entity, external_id="ops")
    unverified = await make_account(
        session, entity, AccountPurpose.TAX_RESERVE, external_id="tax", verified=False
    )
    foreign = await make_account(session, other, external_id="other-ops")
    with pytest.raises(ActionInputError, match="one entity's own accounts"):
        await propose_rule(
            session,
            entity_id=entity.id,
            from_account_id=ops.id,
            to_account_id=foreign.id,
            kind=TransferRuleKind.PERCENT_OF_DEPOSIT,
            parameters={"percent": "10"},
            per_transfer_cap=Decimal("100"),
            monthly_cap=Decimal("100"),
        )
    rule = await propose_rule(
        session,
        entity_id=entity.id,
        from_account_id=ops.id,
        to_account_id=unverified.id,
        kind=TransferRuleKind.PERCENT_OF_DEPOSIT,
        parameters={"percent": "10"},
        per_transfer_cap=Decimal("100"),
        monthly_cap=Decimal("100"),
    )
    with pytest.raises(ActionStateError, match="verify both accounts"):
        await approve_rule(session, rule.id, "Jo")


# --------------------------------------------------------------------------- rules


async def test_rule_moves_a_share_of_a_settled_deposit_on_its_own(session: AsyncSession) -> None:
    bank = FakeBank()
    entity, ops, tax = await _two_accounts(session, bank)
    rule = await _rule(session, entity, ops, tax)
    bank.deposit("ops", "dep-1", "1000.00")
    bank.deposit("ops", "dep-pending", "999.00", status=PENDING)

    result = await poll_banks(session, bank.factory, settings=SETTINGS)
    await session.commit()
    transfers = await _transfers(session)
    assert len(transfers) == 1 and result.autonomous == [transfers[0].id]
    transfer = transfers[0]
    assert transfer.amount == Decimal("300.00") and transfer.status is TransferStatus.APPROVED
    assert transfer.within_rule_limits and transfer.approved_at is None
    assert transfer.idempotency_key == f"{rule.id}:dep-1"

    sent = await execute_transfer(session, transfer.id, bank.factory, settings=SETTINGS)
    await session.commit()
    assert sent.status is TransferStatus.SENT and len(bank.sent) == 1
    assert bank.sent[0]["to_account_id"] == "tax" and bank.sent[0]["amount"] == Decimal("300.00")
    assert bank.sent[0]["idempotency_key"] == transfer.idempotency_key

    # Polling again does not apply the rule twice.
    await poll_banks(session, bank.factory, settings=SETTINGS)
    await session.commit()
    assert len(await _transfers(session)) == 1


async def test_over_cap_deposit_gives_one_proposal_for_the_full_amount(
    session: AsyncSession,
) -> None:
    bank = FakeBank()
    entity, ops, tax = await _two_accounts(session, bank)
    await _rule(session, entity, ops, tax, per_transfer="100", monthly="10000")
    bank.deposit("ops", "dep-big", "1000.00")

    result = await poll_banks(session, bank.factory, settings=SETTINGS)
    await poll_banks(session, bank.factory, settings=SETTINGS)
    await session.commit()
    transfers = await _transfers(session)
    assert len(transfers) == 1 and result.proposed == [transfers[0].id]
    assert transfers[0].amount == Decimal("300.00")  # never split into 100 + 100 + 100
    assert transfers[0].status is TransferStatus.PROPOSED
    assert not transfers[0].within_rule_limits
    assert transfers[0].reason is not None and "per-transfer cap" in transfers[0].reason

    # A proposal is never executed until a human approves it.
    await execute_transfer(session, transfers[0].id, bank.factory, settings=SETTINGS)
    assert bank.sent == []
    await approve_transfer(session, transfers[0].id, "Jo", settings=SETTINGS)
    await execute_transfer(session, transfers[0].id, bank.factory, settings=SETTINGS)
    await session.commit()
    assert len(bank.sent) == 1 and bank.sent[0]["amount"] == Decimal("300.00")


async def test_monthly_cap_sends_the_rest_for_approval(session: AsyncSession) -> None:
    bank = FakeBank()
    entity, ops, tax = await _two_accounts(session, bank)
    await _rule(session, entity, ops, tax, per_transfer="500", monthly="500")
    bank.deposit("ops", "dep-1", "1000.00")
    await poll_banks(session, bank.factory, settings=SETTINGS)
    bank.deposit("ops", "dep-2", "1000.00")
    await poll_banks(session, bank.factory, settings=SETTINGS)
    await session.commit()
    first, second = await _transfers(session)
    assert first.within_rule_limits and first.status is TransferStatus.APPROVED
    assert not second.within_rule_limits and second.status is TransferStatus.PROPOSED
    assert second.amount == Decimal("300.00")
    assert second.reason is not None and "monthly cap" in second.reason


async def test_no_autonomous_transfer_across_entities(session: AsyncSession) -> None:
    bank = FakeBank()
    entity, ops, _tax = await _two_accounts(session, bank)
    other = await make_entity(session, name="Other LLC")
    foreign = await make_account(session, other, external_id="other-ops")
    bank.accounts["other-ops"] = Decimal(0)
    # Even a rule row forced past the API cannot move money to another entity unattended.
    rule = TransferRule(
        entity_id=entity.id,
        from_account_id=ops.id,
        to_account_id=foreign.id,
        kind=TransferRuleKind.PERCENT_OF_DEPOSIT,
        parameters={"percent": "50"},
        per_transfer_cap=Decimal("100000"),
        monthly_cap=Decimal("100000"),
        status=TransferRuleStatus.ACTIVE,
        approved_at=datetime.now(UTC),
        approved_by="Jo",
    )
    session.add(rule)
    await session.commit()
    bank.deposit("ops", "dep-1", "1000.00")
    result = await poll_banks(session, bank.factory, settings=SETTINGS)
    await session.commit()
    (transfer,) = await _transfers(session)
    assert result.autonomous == [] and transfer.status is TransferStatus.PROPOSED
    assert transfer.reason is not None and "another entity" in transfer.reason
    # And approving it as an own-account move is refused: it is intercompany.
    with pytest.raises(ActionStateError, match="INTERCOMPANY"):
        await approve_transfer(session, transfer.id, "Jo", settings=SETTINGS)


async def test_intercompany_needs_an_agreement_recorded_on_both_entities(
    session: AsyncSession,
) -> None:
    bank = FakeBank()
    entity, ops, _tax = await _two_accounts(session, bank)
    other = await make_entity(session, name="Other LLC")
    foreign = await make_account(session, other, external_id="other-ops")
    transfer = await request_transfer(
        session,
        entity_id=entity.id,
        from_account_id=ops.id,
        to_account_id=foreign.id,
        amount=Decimal("250"),
        character=TransferCharacter.INTERCOMPANY,
        requested_by="Jo",
    )
    await session.commit()
    with pytest.raises(ActionStateError, match="intercompany agreement"):
        await approve_transfer(session, transfer.id, "Jo", settings=SETTINGS)
    today = datetime.now(UTC).date()
    session.add(
        IntercompanyAgreement(
            entity_id=entity.id, counterparty_entity_id=other.id, signed_on=today, recorded_by="Jo"
        )
    )
    await session.commit()
    with pytest.raises(ActionStateError, match="intercompany agreement"):
        await approve_transfer(session, transfer.id, "Jo", settings=SETTINGS)
    session.add(
        IntercompanyAgreement(
            entity_id=other.id, counterparty_entity_id=entity.id, signed_on=today, recorded_by="Jo"
        )
    )
    await session.commit()
    approved = await approve_transfer(session, transfer.id, "Jo", settings=SETTINGS)
    assert approved.status is TransferStatus.APPROVED and approved.approved_by == "Jo"


# --------------------------------------------------------------------------- payees


async def test_payee_cooling_off(session: AsyncSession) -> None:
    bank = FakeBank()
    entity, ops, _tax = await _two_accounts(session, bank)
    now = datetime.now(UTC)
    bank.recipients = [BankRecipient(id="r-owner", name="Jo Doe", active=True, fingerprint="f1")]
    assert await sync_payees(session, entity.id, bank, now) == 1
    await session.commit()
    payee = await session.scalar(select(Payee))
    assert payee is not None

    draw = await request_transfer(
        session,
        entity_id=entity.id,
        from_account_id=ops.id,
        payee_id=payee.id,
        amount=Decimal("2000"),
        character=TransferCharacter.OWNER_DRAW,
        requested_by="Jo",
    )
    await session.commit()
    assert draw.status is TransferStatus.PROPOSED
    with pytest.raises(ActionStateError, match="cooling-off"):
        await approve_transfer(session, draw.id, "Jo", settings=SETTINGS, now=now)

    later = now + timedelta(days=4)
    await approve_transfer(session, draw.id, "Jo", settings=SETTINGS, now=later)
    await session.commit()

    # The bank details change: the cooling-off period starts again and execution refuses.
    bank.recipients = [BankRecipient(id="r-owner", name="Jo Doe", active=True, fingerprint="f2")]
    await sync_payees(session, entity.id, bank, later)
    await session.commit()
    result = await execute_transfer(session, draw.id, bank.factory, settings=SETTINGS, now=later)
    await session.commit()
    assert result.status is TransferStatus.FAILED and "cooling-off" in (result.error or "")
    assert bank.sent == []


async def test_owner_draw_is_never_sent_without_a_fresh_approval(session: AsyncSession) -> None:
    bank = FakeBank()
    entity, ops, _tax = await _two_accounts(session, bank)
    long_ago = datetime.now(UTC) - timedelta(days=30)
    bank.recipients = [BankRecipient(id="r-owner", name="Jo Doe", active=True, fingerprint="f")]
    await sync_payees(session, entity.id, bank, long_ago)
    payee = await session.scalar(select(Payee))
    assert payee is not None
    draw = await request_transfer(
        session,
        entity_id=entity.id,
        from_account_id=ops.id,
        payee_id=payee.id,
        amount=Decimal("100"),
        character=TransferCharacter.OWNER_DRAW,
        requested_by="Jo",
    )
    await session.commit()
    untouched = await execute_transfer(session, draw.id, bank.factory, settings=SETTINGS)
    assert untouched.status is TransferStatus.PROPOSED and bank.sent == []
    with pytest.raises(ActionInputError, match="wires"):
        await request_transfer(
            session,
            entity_id=entity.id,
            from_account_id=ops.id,
            payee_id=payee.id,
            amount=Decimal("100"),
            character=TransferCharacter.THIRD_PARTY,
            rail=PaymentRail.WIRE,
            requested_by="Jo",
        )


# --------------------------------------------------------------------------- execution


async def test_execution_is_idempotent(session: AsyncSession) -> None:
    bank = FakeBank()
    entity, ops, tax = await _two_accounts(session, bank)
    transfer = await request_transfer(
        session,
        entity_id=entity.id,
        from_account_id=ops.id,
        to_account_id=tax.id,
        amount=Decimal("75.50"),
        character=TransferCharacter.OWN_ACCOUNT,
        requested_by="Jo",
    )
    await approve_transfer(session, transfer.id, "Jo", settings=SETTINGS)
    await session.commit()

    # A transport error may or may not have reached the bank: stay APPROVED, same key.
    bank.fail_next = BankTransientError("timeout")
    first = await execute_transfer(session, transfer.id, bank.factory, settings=SETTINGS)
    assert first.status is TransferStatus.APPROVED and bank.sent == []

    await execute_transfer(session, transfer.id, bank.factory, settings=SETTINGS)
    await execute_transfer(session, transfer.id, bank.factory, settings=SETTINGS)
    await session.commit()
    assert len(bank.sent) == 1
    assert bank.sent[0]["idempotency_key"] == transfer.idempotency_key
    assert transfer.status is TransferStatus.SENT and transfer.external_id == "out-1"


# --------------------------------------------------------------------------- reconciliation


async def test_reconcile_settles_fails_and_flags(session: AsyncSession) -> None:
    bank = FakeBank()
    entity, ops, tax = await _two_accounts(session, bank)
    transfers = []
    for amount in ("10", "20"):
        t = await request_transfer(
            session,
            entity_id=entity.id,
            from_account_id=ops.id,
            to_account_id=tax.id,
            amount=Decimal(amount),
            character=TransferCharacter.OWN_ACCOUNT,
            requested_by="Jo",
        )
        await approve_transfer(session, t.id, "Jo", settings=SETTINGS)
        await execute_transfer(session, t.id, bank.factory, settings=SETTINGS)
        transfers.append(t)
    await session.commit()
    bank.status = {
        "out-1": BankTransaction(id="out-1", amount=Decimal("-10"), status=SETTLED),
        "out-2": BankTransaction(
            id="out-2", amount=Decimal("-20"), status=FAILED, raw_status="reversed"
        ),
    }
    # An outflow Chimera did not make, to a recipient it has never seen.
    bank.transactions["ops"] = [
        BankTransaction(id="out-1", amount=Decimal("-10"), status=SETTLED, kind="internalTransfer"),
        BankTransaction(
            id="mystery",
            amount=Decimal("-900"),
            status=SETTLED,
            kind="outgoingPayment",
            counterparty_id="rcp-x",
            counterparty_name="Unknown Co",
        ),
    ]
    await poll_banks(session, bank.factory, settings=SETTINGS)
    result = await reconcile(session, bank.factory)
    await session.commit()
    assert result.settled == 1 and result.failed == 1 and result.flagged == 1
    assert transfers[0].status is TransferStatus.SETTLED
    assert transfers[1].status is TransferStatus.FAILED
    flagged = await session.scalar(
        select(BankTransactionRecord).where(BankTransactionRecord.flagged.is_(True))
    )
    assert flagged is not None and flagged.external_id == "mystery"
    assert flagged.flag_reason is not None and "unknown payee" in flagged.flag_reason
    ours = await session.scalar(
        select(BankTransactionRecord).where(BankTransactionRecord.external_id == "out-1")
    )
    assert ours is not None and ours.transfer_id == transfers[0].id and not ours.flagged


# --------------------------------------------------------------------------- Mercury


async def test_poll_refuses_an_account_the_entitys_token_cannot_see(
    session: AsyncSession,
) -> None:
    entity = await make_entity(session)
    await make_account(session, entity, external_id="acct-of-someone-else")
    requested: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requested.append(request.url.path)
        if request.url.path.endswith("/accounts"):
            return httpx.Response(200, json={"accounts": [{"id": "acct-mine"}]})
        if request.url.path.endswith("/recipients"):
            return httpx.Response(200, json={"recipients": []})
        return httpx.Response(200, json={"transactions": [], "total": 0})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        provider = MercuryBankProvider("secret-token:a", SETTINGS, client)
        result = await poll_banks(session, lambda _a: provider, settings=SETTINGS)
    assert result.accounts == 0
    assert result.errors and "not visible" in result.errors[0]
    assert not any("acct-of-someone-else" in path for path in requested)


async def test_apply_rules_ignores_unsettled_and_outgoing(session: AsyncSession) -> None:
    bank = FakeBank()
    entity, ops, tax = await _two_accounts(session, bank)
    await _rule(session, entity, ops, tax)
    for ext, amount, settled in (("p", "100", False), ("o", "-100", True)):
        record = BankTransactionRecord(
            bank_account_id=ops.id,
            entity_id=entity.id,
            external_id=ext,
            amount=Decimal(amount),
            status="x",
            settled=settled,
        )
        session.add(record)
        await session.flush()
        assert await apply_rules(session, record) == []
