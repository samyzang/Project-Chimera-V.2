"""Celery jobs for Module 6a (legal entities).

* ``chimera.entities.plan_for_opportunity``: plan an opportunity's entity path
  and record its PROPOSED actions (queued by :mod:`chimera.entities.hooks`).
* ``chimera.entities.submit_action(action_id)``: submit one APPROVED action.
* ``chimera.entities.poll_orders()``: on beat; advance orders and open next actions.
* ``chimera.entities.sweep_deadlines()``: daily; calendars and filing actions.
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from collections.abc import Awaitable, Callable
from typing import Any, TypeVar

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from chimera.core.config import get_settings
from chimera.db.models import Opportunity
from chimera.entities.actions import plan_and_propose, poll_orders, submit_action, sweep_deadlines
from chimera.entities.providers import build_formation_provider
from chimera.entities.settings import get_entities_settings
from chimera.workers.celery_app import celery_app

logger = logging.getLogger(__name__)

T = TypeVar("T")


def _run(fn: Callable[[AsyncSession, httpx.AsyncClient], Awaitable[T]]) -> T:
    """Run an async DB job from a synchronous Celery worker."""

    async def main() -> T:
        engine = create_async_engine(get_settings().database_url, poolclass=NullPool)
        try:
            async with (
                httpx.AsyncClient(timeout=get_entities_settings().http_timeout_s) as client,
                async_sessionmaker(engine, expire_on_commit=False)() as session,
            ):
                return await fn(session, client)
        finally:
            await engine.dispose()

    return asyncio.run(main())


async def plan_job(
    session: AsyncSession,
    *,
    opportunity_id: str | None = None,
    source: str | None = None,
    external_id: str | None = None,
) -> dict[str, Any]:
    if opportunity_id is not None:
        found: uuid.UUID | None = uuid.UUID(opportunity_id)
    else:
        found = await session.scalar(
            select(Opportunity.id).where(
                Opportunity.source == source, Opportunity.external_id == external_id
            )
        )
    if found is None:
        return {"status": "opportunity_not_found"}
    plan, actions = await plan_and_propose(session, found)
    await session.commit()
    return {
        "status": "planned",
        "decision": plan.decision.value,
        "actions": [str(a.id) for a in actions],
    }


@celery_app.task(name="chimera.entities.plan_for_opportunity")  # type: ignore[untyped-decorator]
def plan_for_opportunity_job(
    opportunity_id: str | None = None,
    source: str | None = None,
    external_id: str | None = None,
) -> dict[str, Any]:
    async def go(session: AsyncSession, _client: httpx.AsyncClient) -> dict[str, Any]:
        return await plan_job(
            session, opportunity_id=opportunity_id, source=source, external_id=external_id
        )

    return _run(go)


@celery_app.task(name="chimera.entities.submit_action")  # type: ignore[untyped-decorator]
def submit_action_job(action_id: str) -> dict[str, Any]:
    async def go(session: AsyncSession, client: httpx.AsyncClient) -> dict[str, Any]:
        provider = build_formation_provider(get_entities_settings(), client)
        action = await submit_action(session, uuid.UUID(action_id), provider)
        await session.commit()
        return {"status": action.status.value, "error": action.error}

    return _run(go)


@celery_app.task(name="chimera.entities.poll_orders")  # type: ignore[untyped-decorator]
def poll_orders_job() -> dict[str, Any]:
    async def go(session: AsyncSession, client: httpx.AsyncClient) -> dict[str, Any]:
        provider = build_formation_provider(get_entities_settings(), client)
        result = await poll_orders(session, provider)
        await session.commit()
        for error in result.errors:
            logger.warning("entity order poll: %s", error)
        return result.model_dump()

    return _run(go)


@celery_app.task(name="chimera.entities.sweep_deadlines")  # type: ignore[untyped-decorator]
def sweep_deadlines_job() -> dict[str, Any]:
    async def go(session: AsyncSession, _client: httpx.AsyncClient) -> dict[str, Any]:
        result = await sweep_deadlines(session)
        await session.commit()
        return result.model_dump()

    return _run(go)
