"""Shared fixtures.

Unit tests need nothing running. Tests marked ``postgres`` use the database in
``CHIMERA_TEST_DATABASE_URL`` (default: local ``chimera_test``) and are skipped
when it is unreachable. Tables are created fresh for each such test.
"""

from __future__ import annotations

import asyncio
import os
from collections.abc import AsyncIterator

import pytest

TEST_DB_URL = os.environ.get(
    "CHIMERA_TEST_DATABASE_URL",
    "postgresql+asyncpg://chimera:chimera@localhost:5432/chimera_test",
)
# Must be set before chimera settings are first read.
os.environ["CHIMERA_DATABASE_URL"] = TEST_DB_URL
os.environ["CHIMERA_ENVIRONMENT"] = "test"
os.environ["CHIMERA_REDIS_URL"] = "memory://"

from httpx import ASGITransport, AsyncClient  # noqa: E402
from sqlalchemy.ext.asyncio import (  # noqa: E402
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import NullPool  # noqa: E402

from chimera.core.db import Base, get_session  # noqa: E402


def _postgres_available() -> bool:
    async def probe() -> bool:
        engine = create_async_engine(TEST_DB_URL, poolclass=NullPool)
        try:
            async with engine.connect():
                return True
        except Exception:
            return False
        finally:
            await engine.dispose()

    return asyncio.run(probe())


_PG_OK: bool | None = None


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    global _PG_OK
    if not any(item.get_closest_marker("postgres") for item in items):
        return
    _PG_OK = _postgres_available()
    if _PG_OK:
        return
    skip = pytest.mark.skip(reason=f"PostgreSQL not reachable at {TEST_DB_URL}")
    for item in items:
        if item.get_closest_marker("postgres"):
            item.add_marker(skip)


@pytest.fixture
async def db_sessionmaker() -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    """A session factory on a freshly created schema."""
    import chimera.db.models  # noqa: F401

    engine = create_async_engine(TEST_DB_URL, poolclass=NullPool)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    yield async_sessionmaker(engine, expire_on_commit=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
    await engine.dispose()


@pytest.fixture
async def session(db_sessionmaker: async_sessionmaker[AsyncSession]) -> AsyncIterator[AsyncSession]:
    async with db_sessionmaker() as s:
        yield s


@pytest.fixture
async def api_client(
    db_sessionmaker: async_sessionmaker[AsyncSession],
) -> AsyncIterator[AsyncClient]:
    """HTTP client for the API, bound to the test database."""
    from chimera.api.app import create_app

    app = create_app()

    async def _session() -> AsyncIterator[AsyncSession]:
        async with db_sessionmaker() as s:
            yield s

    app.dependency_overrides[get_session] = _session
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        yield client
