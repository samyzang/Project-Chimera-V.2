"""The API refuses calls without the token whenever it is reachable beyond loopback."""

from __future__ import annotations

import pytest
from httpx import ASGITransport, AsyncClient

from chimera.core.config import Environment, Settings, get_settings


def client(settings: Settings) -> AsyncClient:
    from chimera.api.app import create_app

    app = create_app()
    app.dependency_overrides[get_settings] = lambda: settings
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


async def test_health_is_always_open() -> None:
    async with client(Settings(api_host="0.0.0.0")) as c:  # noqa: S104
        assert (await c.get("/health")).status_code == 200


async def test_exposed_server_without_token_refuses_everything() -> None:
    async with client(Settings(api_host="0.0.0.0")) as c:  # noqa: S104
        response = await c.post("/sourcing/run")
        assert response.status_code == 503
        assert "CHIMERA_API_TOKEN" in response.json()["detail"]


async def test_production_without_token_refuses_even_on_loopback() -> None:
    settings = Settings(environment=Environment.PRODUCTION)
    async with client(settings) as c:
        assert (await c.post("/sourcing/run")).status_code == 503


async def test_token_is_required_once_set(monkeypatch: pytest.MonkeyPatch) -> None:
    sent: list[str] = []
    monkeypatch.setattr(
        "chimera.api.deps.celery_app.send_task", lambda name, **_: sent.append(name)
    )
    settings = Settings(api_host="0.0.0.0", api_token="s3cret-token")  # type: ignore[arg-type]  # noqa: S104
    async with client(settings) as c:
        assert (await c.post("/sourcing/run")).status_code == 401
        wrong = {"Authorization": "Bearer nope"}
        assert (await c.post("/sourcing/run", headers=wrong)).status_code == 401
        assert sent == []
        right = {"Authorization": "Bearer s3cret-token"}
        assert (await c.post("/sourcing/run", headers=right)).status_code == 202
        assert sent == ["chimera.acquisition.run_sourcing"]
