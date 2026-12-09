"""Module 6b unit tests: the Mercury provider and per-entity bank tokens.

No network: HTTP goes through httpx.MockTransport.
"""

from __future__ import annotations

import json
from datetime import date
from decimal import Decimal
from typing import Any

import httpx
import pytest

from chimera.entities.errors import ProviderError
from chimera.treasury.enums import BankProviderKind, PaymentRail
from chimera.treasury.providers import (
    AccountNotOwnedError,
    ManualBankProvider,
    MercuryBankProvider,
    build_bank_provider,
)
from chimera.treasury.settings import TreasurySettings


def _mercury(handler: Any) -> tuple[httpx.AsyncClient, MercuryBankProvider]:
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    settings = TreasurySettings(_env_file=None, mercury_base_url="https://mercury.test/api/v1")  # type: ignore[call-arg]
    return client, MercuryBankProvider("secret-token:entity-a", settings, client)


async def test_mercury_refuses_an_account_outside_the_entitys_token() -> None:
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(f"{request.method} {request.url.path}")
        assert request.headers["authorization"] == "Bearer secret-token:entity-a"
        if request.url.path.endswith("/accounts"):
            return httpx.Response(200, json={"accounts": [{"id": "acct-a", "name": "Ops"}]})
        return httpx.Response(200, json={"transactions": [], "total": 0})

    client, bank = _mercury(handler)
    async with client:
        with pytest.raises(AccountNotOwnedError):
            await bank.list_transactions("acct-b", start=date(2026, 12, 1))
        with pytest.raises(AccountNotOwnedError):
            await bank.send_money(
                from_account_id="acct-a",
                to_account_id="acct-b",
                amount=Decimal("10.00"),
                idempotency_key="k",
                rail=PaymentRail.INTERNAL,
            )
    assert not any("POST" in c for c in calls)
    assert not any("acct-b" in c for c in calls)


async def test_mercury_sends_exact_amount_and_idempotency_key() -> None:
    bodies: list[dict[str, Any]] = []
    raw: list[bytes] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/accounts"):
            return httpx.Response(200, json={"accounts": [{"id": "a"}, {"id": "b"}]})
        if request.url.path.endswith("/transfer"):
            raw.append(request.content)
            bodies.append(json.loads(request.content))
            return httpx.Response(
                200, json={"debitTransaction": {"id": "tx-1", "status": "pending"}}
            )
        return httpx.Response(404)

    client, bank = _mercury(handler)
    async with client:
        sent = await bank.send_money(
            from_account_id="a",
            to_account_id="b",
            amount=Decimal("1234.56"),
            idempotency_key="rule:dep",
            rail=PaymentRail.INTERNAL,
        )
    assert sent.external_id == "tx-1"
    assert bodies[0]["idempotencyKey"] == "rule:dep"
    assert b'"amount": 1234.56' in raw[0]
    assert bodies[0]["sourceAccountId"] == "a" and bodies[0]["destinationAccountId"] == "b"


async def test_mercury_never_sends_wires_and_only_pays_existing_recipients() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/accounts"):
            return httpx.Response(200, json={"accounts": [{"id": "a"}]})
        if request.url.path.endswith("/recipients"):
            return httpx.Response(200, json={"recipients": [{"id": "r1", "name": "IRS"}]})
        raise AssertionError(f"unexpected {request.method} {request.url}")

    client, bank = _mercury(handler)
    async with client:
        with pytest.raises(ProviderError, match="WIRE"):
            await bank.send_money(
                from_account_id="a",
                recipient_id="r1",
                amount=Decimal("1"),
                idempotency_key="k",
                rail=PaymentRail.WIRE,
            )
        with pytest.raises(ProviderError, match="not an active recipient"):
            await bank.send_money(
                from_account_id="a",
                recipient_id="r-unknown",
                amount=Decimal("1"),
                idempotency_key="k",
                rail=PaymentRail.ACH,
            )


def test_bank_provider_reads_the_token_from_the_named_env_var_only() -> None:
    settings = TreasurySettings(_env_file=None)  # type: ignore[call-arg]
    with pytest.raises(ProviderError, match="MERCURY_TOKEN_X"):
        build_bank_provider(BankProviderKind.MERCURY, "MERCURY_TOKEN_X", settings, env={})
    provider = build_bank_provider(
        BankProviderKind.MERCURY, "MERCURY_TOKEN_X", settings, env={"MERCURY_TOKEN_X": "t"}
    )
    assert isinstance(provider, MercuryBankProvider)
    assert isinstance(
        build_bank_provider(BankProviderKind.MANUAL, None, settings), ManualBankProvider
    )
