"""Celery jobs for Module 6b (treasury).

* ``chimera.treasury.poll_banks()``: on beat; sync payees and transactions, apply
  rules to settled deposits, and queue execution of transfers inside a rule.
* ``chimera.treasury.execute_transfer(transfer_id)``: send one APPROVED transfer, once.
* ``chimera.treasury.reconcile()``: daily; settle/fail sent transfers, flag surprises.
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from collections.abc import Awaitable, Callable
from typing import Any, TypeVar

import httpx
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from chimera.core.config import get_settings
from chimera.db.models import BankAccount
from chimera.treasury.engine import ProviderFactory, execute_transfer, poll_banks, reconcile
from chimera.treasury.providers import BankProvider, build_bank_provider
from chimera.treasury.settings import TreasurySettings, get_treasury_settings
from chimera.workers.celery_app import celery_app

logger = logging.getLogger(__name__)

EXECUTE_TRANSFER_TASK = "chimera.treasury.execute_transfer"
T = TypeVar("T")


def provider_factory(client: httpx.AsyncClient, settings: TreasurySettings) -> ProviderFactory:
    """Each account gets a provider holding its own entity's token, read from its env var."""

    def make(account: BankAccount) -> BankProvider:
        return build_bank_provider(account.provider, account.token_env, settings, client)

    return make


def _run(fn: Callable[[AsyncSession, ProviderFactory], Awaitable[T]]) -> T:
    async def main() -> T:
        settings = get_treasury_settings()
        engine = create_async_engine(get_settings().database_url, poolclass=NullPool)
        try:
            async with (
                httpx.AsyncClient(timeout=settings.http_timeout_s) as client,
                async_sessionmaker(engine, expire_on_commit=False)() as session,
            ):
                return await fn(session, provider_factory(client, settings))
        finally:
            await engine.dispose()

    return asyncio.run(main())


@celery_app.task(name="chimera.treasury.poll_banks")  # type: ignore[untyped-decorator]
def poll_banks_job() -> dict[str, Any]:
    async def go(session: AsyncSession, factory: ProviderFactory) -> dict[str, Any]:
        result = await poll_banks(session, factory)
        await session.commit()
        for error in result.errors:
            logger.warning("bank poll: %s", error)
        for transfer_id in result.autonomous:
            celery_app.send_task(EXECUTE_TRANSFER_TASK, args=[str(transfer_id)])
        return result.model_dump(mode="json")

    return _run(go)


@celery_app.task(name=EXECUTE_TRANSFER_TASK)  # type: ignore[untyped-decorator]
def execute_transfer_job(transfer_id: str) -> dict[str, Any]:
    async def go(session: AsyncSession, factory: ProviderFactory) -> dict[str, Any]:
        transfer = await execute_transfer(session, uuid.UUID(transfer_id), factory)
        await session.commit()
        return {"status": transfer.status.value, "error": transfer.error}

    return _run(go)


@celery_app.task(name="chimera.treasury.reconcile")  # type: ignore[untyped-decorator]
def reconcile_job() -> dict[str, Any]:
    async def go(session: AsyncSession, factory: ProviderFactory) -> dict[str, Any]:
        result = await reconcile(session, factory)
        await session.commit()
        return result.model_dump(mode="json")

    return _run(go)
