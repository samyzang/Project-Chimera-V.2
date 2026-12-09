"""FastAPI application factory."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, Request
from fastapi.responses import JSONResponse
from sqlalchemy.exc import IntegrityError

from chimera import __version__
from chimera.api.deps import constraint_name, require_api_token
from chimera.api.routes import router
from chimera.api.ui import mount_ui
from chimera.core.config import get_settings
from chimera.core.db import get_engine
from chimera.core.errors import ComplianceViolationError, DataPolicyError, ExternalToolError
from chimera.core.logging import configure_logging
from chimera.execution_env.approvals import (
    ApprovalConflictError,
    ApprovalNotFoundError,
    InvalidDecisionError,
)


@asynccontextmanager
async def _lifespan(_: FastAPI) -> AsyncIterator[None]:
    configure_logging()
    yield
    await get_engine().dispose()


def create_app(*, ui_dist: Path | None = None) -> FastAPI:
    """Build the API with routes and domain-error handlers.

    The dashboard build in ``ui_dist`` (default: the ``ui_dist_dir`` setting) is
    served at ``/ui`` when it exists. It holds only static files, so it is not
    behind the token; the API routes it calls are.
    """
    app = FastAPI(
        title="Project Chimera - HITL Command Center",
        version=__version__,
        lifespan=_lifespan,
    )
    app.include_router(router, dependencies=[Depends(require_api_token)])

    @app.get("/health", tags=["ops"])
    async def health() -> dict[str, str]:
        return {"status": "ok", "version": __version__}

    mount_ui(app, ui_dist if ui_dist is not None else get_settings().ui_dist_dir)

    @app.exception_handler(ComplianceViolationError)
    async def _compliance(_: Request, exc: ComplianceViolationError) -> JSONResponse:
        return JSONResponse(
            status_code=422,
            content={"error": "compliance_violation", "reasons": exc.reasons},
        )

    @app.exception_handler(DataPolicyError)
    async def _data_policy(_: Request, exc: DataPolicyError) -> JSONResponse:
        return JSONResponse(status_code=403, content={"error": "data_policy", "detail": str(exc)})

    @app.exception_handler(ApprovalNotFoundError)
    async def _approval_missing(_: Request, exc: ApprovalNotFoundError) -> JSONResponse:
        return JSONResponse(status_code=404, content={"error": "not_found", "detail": str(exc)})

    @app.exception_handler(ApprovalConflictError)
    async def _approval_conflict(_: Request, exc: ApprovalConflictError) -> JSONResponse:
        return JSONResponse(status_code=409, content={"error": "conflict", "detail": str(exc)})

    @app.exception_handler(InvalidDecisionError)
    async def _bad_decision(_: Request, exc: InvalidDecisionError) -> JSONResponse:
        return JSONResponse(
            status_code=422, content={"error": "invalid_decision", "detail": str(exc)}
        )

    @app.exception_handler(IntegrityError)
    async def _integrity(_: Request, exc: IntegrityError) -> JSONResponse:
        return JSONResponse(
            status_code=422,
            content={
                "error": "constraint_violation",
                "constraint": constraint_name(exc),
                "detail": "the change violates a database rule",
            },
        )

    @app.exception_handler(ExternalToolError)
    async def _external(_: Request, exc: ExternalToolError) -> JSONResponse:
        return JSONResponse(status_code=502, content={"error": "external_tool", "detail": str(exc)})

    return app


app = create_app()
