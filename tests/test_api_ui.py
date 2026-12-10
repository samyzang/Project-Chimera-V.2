"""The dashboard build is served at /ui without a token; the API still needs one."""

from __future__ import annotations

from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient

from chimera.core.config import Settings, get_settings

INDEX = "<!doctype html><title>Chimera</title><div id=app></div>"
TOKEN = "s3cret-token"


def build_dist(root: Path) -> Path:
    dist = root / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text(INDEX, encoding="utf-8")
    (dist / "assets" / "index-abc123.js").write_text("console.log(1)", encoding="utf-8")
    return dist


def client(dist: Path, settings: Settings | None = None) -> AsyncClient:
    from chimera.api.app import create_app

    app = create_app(ui_dist=dist)
    exposed = settings or Settings(api_host="0.0.0.0", api_token=TOKEN)  # type: ignore[arg-type]
    app.dependency_overrides[get_settings] = lambda: exposed
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


@pytest.mark.parametrize("path", ["/ui", "/ui/"])
async def test_ui_serves_index_without_a_token(tmp_path: Path, path: str) -> None:
    async with client(build_dist(tmp_path)) as c:
        response = await c.get(path)
    assert response.status_code == 200
    assert response.text == INDEX
    assert response.headers["content-type"].startswith("text/html")
    assert response.headers["cache-control"] == "no-cache"


async def test_ui_serves_assets(tmp_path: Path) -> None:
    async with client(build_dist(tmp_path)) as c:
        response = await c.get("/ui/assets/index-abc123.js")
    assert response.status_code == 200
    assert response.text == "console.log(1)"
    assert "immutable" in response.headers["cache-control"]


@pytest.mark.parametrize("path", ["/ui/approvals", "/ui/swarm", "/ui/workloads/deep/link"])
async def test_ui_client_routes_fall_back_to_index(tmp_path: Path, path: str) -> None:
    async with client(build_dist(tmp_path)) as c:
        response = await c.get(path)
    assert response.status_code == 200
    assert response.text == INDEX


async def test_missing_asset_is_404_not_the_shell(tmp_path: Path) -> None:
    async with client(build_dist(tmp_path)) as c:
        response = await c.get("/ui/assets/missing.js")
    assert response.status_code == 404


async def test_ui_does_not_serve_files_outside_dist(tmp_path: Path) -> None:
    dist = build_dist(tmp_path)
    (tmp_path / "secret.txt").write_text("nope", encoding="utf-8")
    async with client(dist) as c:
        for path in (
            "/ui/../secret.txt",
            "/ui/%2e%2e/secret.txt",
            "/ui/assets/..%2f..%2fsecret.txt",
        ):
            response = await c.get(path)
            assert "nope" not in response.text, path


async def test_no_ui_mount_without_a_build(tmp_path: Path) -> None:
    async with client(tmp_path / "missing") as c:
        assert (await c.get("/ui")).status_code == 404
        assert (await c.get("/ui/approvals")).status_code == 404
        assert (await c.get("/health")).status_code == 200


async def test_api_still_needs_the_token_when_ui_is_served(tmp_path: Path) -> None:
    async with client(build_dist(tmp_path)) as c:
        assert (await c.get("/approvals")).status_code == 401
        assert (await c.get("/presence")).status_code == 401
        wrong = {"Authorization": "Bearer nope"}
        assert (await c.get("/opportunities", headers=wrong)).status_code == 401
        assert (await c.get("/health")).status_code == 200


async def test_exposed_server_without_token_still_serves_ui_but_refuses_api(
    tmp_path: Path,
) -> None:
    async with client(build_dist(tmp_path), Settings(api_host="0.0.0.0")) as c:
        assert (await c.get("/ui")).status_code == 200
        response = await c.get("/approvals")
        assert response.status_code == 503
        assert "CHIMERA_API_TOKEN" in response.json()["detail"]


def test_ui_routes_stay_out_of_the_openapi_schema(tmp_path: Path) -> None:
    from chimera.api.app import create_app

    paths = create_app(ui_dist=build_dist(tmp_path)).openapi()["paths"]
    assert not [p for p in paths if p.startswith("/ui")]
