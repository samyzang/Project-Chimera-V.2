"""Serve the built dashboard (``frontend/dist``) at ``/ui`` with SPA fallback.

The static files carry no data and need no token; every API route they call
still requires the bearer token. Nothing is mounted when the build is missing.
"""

from __future__ import annotations

from pathlib import Path, PurePosixPath

from fastapi import FastAPI, HTTPException, status
from fastapi.responses import FileResponse

UI_PREFIX = "/ui"
_IMMUTABLE = "public, max-age=31536000, immutable"


def mount_ui(app: FastAPI, dist: Path) -> bool:
    """Add the ``/ui`` routes when ``dist`` holds a build. Returns True if mounted."""
    root = dist.resolve()
    index = root / "index.html"
    if not index.is_file():
        return False

    def index_response() -> FileResponse:
        # The shell must never be cached, so a new build is picked up at once.
        return FileResponse(index, headers={"Cache-Control": "no-cache"})

    @app.get(UI_PREFIX, include_in_schema=False)
    @app.get(f"{UI_PREFIX}/", include_in_schema=False)
    async def ui_index() -> FileResponse:
        return index_response()

    @app.get(f"{UI_PREFIX}/{{path:path}}", include_in_schema=False)
    async def ui_file(path: str) -> FileResponse:
        candidate = (root / path).resolve()
        if candidate.is_relative_to(root) and candidate.is_file():
            hashed = candidate.parent.name == "assets"
            return FileResponse(candidate, headers={"Cache-Control": _IMMUTABLE} if hashed else {})
        # A missing file (anything with an extension) is a 404, so a browser never
        # receives the HTML shell in place of a script. Other paths are client routes.
        if PurePosixPath(path).suffix:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "not found")
        return index_response()

    return True
