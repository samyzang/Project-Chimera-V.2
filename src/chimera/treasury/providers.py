"""Bank providers.

:class:`BankProvider` is the protocol; tests use fakes. Implementations:

* :class:`MercuryBankProvider`, against Mercury's documented API
  (https://docs.mercury.com, confirmed 2026-12-09), with the entity's *own*
  token, read from the environment variable its account names
  (``BankAccount.token_env``), never from settings or code:

  - ``GET  /accounts``                                   accounts the token can see
  - ``GET  /account/{id}/transactions?start=&limit=&offset=``
  - ``GET  /account/{id}/transaction/{transactionId}``
  - ``GET  /recipients``                                 payees (read only)
  - ``POST /transfer``                 book transfer between the org's own accounts
  - ``POST /account/{id}/transactions``    payment to an existing recipient

  Idempotency is the ``idempotencyKey`` body field. Every call that names an
  account first checks that the token can see it, and refuses otherwise: an
  entity's token is never used on another entity's account.
  Chimera never creates or edits a recipient and never sends a wire through
  the API (Mercury requires a stated purpose; the human sends wires in the app).
  An API payment skips Mercury's approval policies, and Mercury's own
  approval-request path needs an approver other than the token's creator, which
  a solo owner does not have: Chimera's approval gate is the control. Payee
  details come only from the bank, never from a model or the API caller.

* :class:`ManualBankProvider`: no API. Nothing is read; nothing is sent.
"""

from __future__ import annotations

import hashlib
import json
import os
from collections.abc import Mapping
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Protocol

import httpx
from pydantic import BaseModel

from chimera.entities.errors import ProviderError
from chimera.treasury.enums import BankProviderKind, PaymentRail
from chimera.treasury.settings import TreasurySettings

SETTLED = "settled"
PENDING = "pending"
FAILED = "failed"
# Mercury transaction status -> ours. "sent" is Mercury's terminal success state.
_MERCURY_STATUS = {
    "pending": PENDING,
    "sent": SETTLED,
    "cancelled": FAILED,
    "failed": FAILED,
    "reversed": FAILED,
    "blocked": FAILED,
}
# Movements between the org's own accounts are not deposits.
INTERNAL_KINDS = frozenset({"internalTransfer", "treasuryTransfer"})
_RAIL_METHOD = {PaymentRail.ACH: "ach", PaymentRail.RTP: "realTimePayment"}


class AccountNotOwnedError(ProviderError):
    """The bank token cannot see this account: it belongs to someone else."""


class BankTransientError(ProviderError):
    """The request may or may not have reached the bank; retry with the same key."""


class BankAccountInfo(BaseModel):
    id: str
    name: str = ""
    status: str = ""
    last4: str | None = None
    available_balance: Decimal | None = None


class BankTransaction(BaseModel):
    id: str
    amount: Decimal
    status: str  # SETTLED, PENDING or FAILED (see _MERCURY_STATUS)
    raw_status: str = ""
    kind: str | None = None
    counterparty_id: str | None = None
    counterparty_name: str | None = None
    posted_at: datetime | None = None

    @property
    def settled(self) -> bool:
        return self.status == SETTLED

    @property
    def is_deposit(self) -> bool:
        return self.amount > 0 and self.kind not in INTERNAL_KINDS


class BankRecipient(BaseModel):
    id: str
    name: str
    active: bool
    fingerprint: str  # sha256 of the routing data; account numbers are never stored


class SendResult(BaseModel):
    external_id: str
    status: str


class BankProvider(Protocol):
    name: str

    async def list_accounts(self) -> list[BankAccountInfo]: ...

    async def list_transactions(self, account_id: str, *, start: date) -> list[BankTransaction]: ...

    async def get_transaction(self, account_id: str, transaction_id: str) -> BankTransaction: ...

    async def list_recipients(self) -> list[BankRecipient]: ...

    async def send_money(
        self,
        *,
        from_account_id: str,
        amount: Decimal,
        idempotency_key: str,
        rail: PaymentRail,
        to_account_id: str | None = None,
        recipient_id: str | None = None,
        note: str = "",
    ) -> SendResult: ...


def fingerprint(data: Any) -> str:
    return hashlib.sha256(json.dumps(data, sort_keys=True, default=str).encode()).hexdigest()


def _money_json(body: dict[str, Any], amount: Decimal) -> bytes:
    """JSON with ``amount`` as an exact decimal number (no float on the way out)."""
    marker = "__CHIMERA_AMOUNT__"
    text = json.dumps(body | {"amount": marker})
    return text.replace(f'"{marker}"', format(amount.quantize(Decimal("0.01")), "f")).encode()


def _decimal(value: Any) -> Decimal | None:
    return None if value is None else Decimal(str(value))


def _parse_dt(value: Any) -> datetime | None:
    if not value:
        return None
    return datetime.fromisoformat(str(value).replace("Z", "+00:00"))


def _transaction(raw: dict[str, Any]) -> BankTransaction:
    raw_status = str(raw.get("status") or "")
    return BankTransaction(
        id=str(raw["id"]),
        amount=Decimal(str(raw["amount"])),
        status=_MERCURY_STATUS.get(raw_status, PENDING),
        raw_status=raw_status,
        kind=raw.get("kind"),
        counterparty_id=raw.get("counterpartyId"),
        counterparty_name=raw.get("counterpartyName"),
        posted_at=_parse_dt(raw.get("postedAt")),
    )


class MercuryBankProvider:
    name = "mercury"

    def __init__(
        self, token: str, settings: TreasurySettings, client: httpx.AsyncClient | None = None
    ) -> None:
        if not token:
            raise ProviderError("no Mercury token")
        self._client = client or httpx.AsyncClient(timeout=settings.http_timeout_s)
        self._base = settings.mercury_base_url.rstrip("/")
        self._headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}
        self._owned: set[str] | None = None

    async def _request(self, method: str, path: str, **kwargs: Any) -> dict[str, Any]:
        headers = dict(self._headers)
        if "content" in kwargs:
            headers["Content-Type"] = "application/json"
        try:
            response = await self._client.request(
                method, f"{self._base}{path}", headers=headers, **kwargs
            )
        except httpx.HTTPError as exc:
            raise BankTransientError(f"Mercury request failed: {type(exc).__name__}") from exc
        if response.status_code >= 500:
            raise BankTransientError(f"Mercury {method} {path}: HTTP {response.status_code}")
        if response.status_code >= 400:
            raise ProviderError(f"Mercury {method} {path}: HTTP {response.status_code}")
        body = response.json()
        if not isinstance(body, dict):
            raise ProviderError("Mercury returned an unexpected body")
        return body

    async def list_accounts(self) -> list[BankAccountInfo]:
        body = await self._request("GET", "/accounts")
        accounts = [
            BankAccountInfo(
                id=str(a["id"]),
                name=str(a.get("name") or ""),
                status=str(a.get("status") or ""),
                last4=str(a["accountNumber"])[-4:] if a.get("accountNumber") else None,
                available_balance=_decimal(a.get("availableBalance")),
            )
            for a in body.get("accounts", [])
        ]
        self._owned = {a.id for a in accounts}
        return accounts

    async def _require_owned(self, *account_ids: str) -> None:
        if self._owned is None:
            await self.list_accounts()
        assert self._owned is not None
        for account_id in account_ids:
            if account_id not in self._owned:
                raise AccountNotOwnedError(
                    f"account {account_id} is not visible to this entity's Mercury token"
                )

    async def list_transactions(self, account_id: str, *, start: date) -> list[BankTransaction]:
        await self._require_owned(account_id)
        out: list[BankTransaction] = []
        limit, offset = 500, 0
        while True:
            body = await self._request(
                "GET",
                f"/account/{account_id}/transactions",
                params={"start": start.isoformat(), "limit": limit, "offset": offset},
            )
            page = body.get("transactions", [])
            out += [_transaction(t) for t in page]
            offset += len(page)
            if len(page) < limit or offset >= int(body.get("total") or 0):
                return out

    async def get_transaction(self, account_id: str, transaction_id: str) -> BankTransaction:
        await self._require_owned(account_id)
        body = await self._request("GET", f"/account/{account_id}/transaction/{transaction_id}")
        return _transaction(body)

    async def list_recipients(self) -> list[BankRecipient]:
        body = await self._request("GET", "/recipients")
        recipients = []
        for r in body.get("recipients", []):
            routing = {
                k: r.get(k)
                for k in (
                    "electronicRoutingInfo",
                    "domesticWireRoutingInfo",
                    "internationalWireRoutingInfo",
                    "realTimePaymentRoutingInfo",
                    "checkInfo",
                )
            }
            recipients.append(
                BankRecipient(
                    id=str(r["id"]),
                    name=str(r.get("name") or ""),
                    active=r.get("status", "active") == "active",
                    fingerprint=fingerprint(routing),
                )
            )
        return recipients

    async def send_money(
        self,
        *,
        from_account_id: str,
        amount: Decimal,
        idempotency_key: str,
        rail: PaymentRail,
        to_account_id: str | None = None,
        recipient_id: str | None = None,
        note: str = "",
    ) -> SendResult:
        if amount <= 0:
            raise ProviderError("amount must be positive")
        if (to_account_id is None) == (recipient_id is None):
            raise ProviderError("give exactly one of to_account_id or recipient_id")
        if to_account_id is not None:
            if rail is not PaymentRail.INTERNAL:
                raise ProviderError("a transfer between own accounts uses the INTERNAL rail")
            await self._require_owned(from_account_id, to_account_id)
            body = await self._request(
                "POST",
                "/transfer",
                content=_money_json(
                    {
                        "sourceAccountId": from_account_id,
                        "destinationAccountId": to_account_id,
                        "idempotencyKey": idempotency_key,
                        "note": note[:200],
                    },
                    amount,
                ),
            )
            debit = body.get("debitTransaction") or {}
            if not debit.get("id"):
                raise ProviderError("Mercury returned no debit transaction")
            return SendResult(external_id=str(debit["id"]), status=str(debit.get("status", "")))
        method = _RAIL_METHOD.get(rail)
        if method is None:
            raise ProviderError(
                f"{rail.value} is not sent through the API; send it in Mercury's app"
            )
        await self._require_owned(from_account_id)
        recipients = {r.id: r for r in await self.list_recipients()}
        recipient = recipients.get(str(recipient_id))
        if recipient is None or not recipient.active:
            raise ProviderError("the recipient is not an active recipient in Mercury")
        body = await self._request(
            "POST",
            f"/account/{from_account_id}/transactions",
            content=_money_json(
                {
                    "recipientId": recipient_id,
                    "paymentMethod": method,
                    "idempotencyKey": idempotency_key,
                    "note": note[:200],
                },
                amount,
            ),
        )
        return SendResult(external_id=str(body["id"]), status=str(body.get("status", "")))


class ManualBankProvider:
    """An account without API access: the human reads and sends in the bank's app."""

    name = "manual"

    async def list_accounts(self) -> list[BankAccountInfo]:
        return []

    async def list_transactions(self, account_id: str, *, start: date) -> list[BankTransaction]:
        return []

    async def get_transaction(self, account_id: str, transaction_id: str) -> BankTransaction:
        raise ProviderError("a manual account has no API; check the bank's app")

    async def list_recipients(self) -> list[BankRecipient]:
        return []

    async def send_money(
        self,
        *,
        from_account_id: str,
        amount: Decimal,
        idempotency_key: str,
        rail: PaymentRail,
        to_account_id: str | None = None,
        recipient_id: str | None = None,
        note: str = "",
    ) -> SendResult:
        raise ProviderError("a manual account has no API; send it yourself in the bank's app")


def token_from_env(env: Mapping[str, str], name: str | None) -> str:
    if not name:
        raise ProviderError("the account names no token environment variable")
    value = env.get(name)
    if not value:
        raise ProviderError(f"credential env var {name} is not set")
    return value


def build_bank_provider(
    kind: BankProviderKind,
    token_env: str | None,
    settings: TreasurySettings,
    client: httpx.AsyncClient | None = None,
    env: Mapping[str, str] | None = None,
) -> BankProvider:
    """The provider for one account, with that account's entity's own token."""
    if kind is BankProviderKind.MERCURY:
        token = token_from_env(os.environ if env is None else env, token_env)
        return MercuryBankProvider(token, settings, client)
    return ManualBankProvider()
