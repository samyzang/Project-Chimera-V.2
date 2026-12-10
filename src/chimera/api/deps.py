"""Shared API dependencies: DB session, Module 4 settings, Celery dispatch."""

from __future__ import annotations

import hmac
import logging
import re
from typing import Annotated, Any

from fastapi import Depends, Header, HTTPException, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from chimera.core.config import Environment, Settings, get_settings
from chimera.core.db import get_session
from chimera.execution_env.settings import ExecutionSettings, get_execution_settings
from chimera.workers.celery_app import celery_app

logger = logging.getLogger(__name__)

Session = Annotated[AsyncSession, Depends(get_session)]
ExecSettings = Annotated[ExecutionSettings, Depends(get_execution_settings)]

_CONSTRAINT = re.compile(r'constraint "([^"]+)"')


_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "::1", "localhost"})


def require_api_token(
    settings: Annotated[Settings, Depends(get_settings)],
    authorization: Annotated[str | None, Header()] = None,
) -> None:
    """Fail closed: every call needs the bearer token, except on a loopback-only dev server.

    Anyone who can reach this API can approve drafts that get sent, so a server
    that listens beyond loopback, or runs in production, refuses all calls until
    ``CHIMERA_API_TOKEN`` is set.
    """
    token = settings.api_token
    if token is None:
        local_dev = (
            settings.environment is not Environment.PRODUCTION
            and settings.api_host in _LOOPBACK_HOSTS
        )
        if local_dev:
            return
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "CHIMERA_API_TOKEN is not set; the API refuses calls when reachable beyond loopback",
        )
    expected = f"Bearer {token.get_secret_value()}"
    if authorization is None or not hmac.compare_digest(authorization, expected):
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            "missing or wrong API token",
            headers={"WWW-Authenticate": "Bearer"},
        )


def send_task(name: str, args: list[str]) -> Any:
    """Queue a Celery task by name (no import of the module that implements it)."""
    return celery_app.send_task(name, args=args)


def constraint_name(exc: IntegrityError) -> str | None:
    """Best-effort name of the violated database constraint."""
    cause = getattr(exc.orig, "__cause__", None)
    name = getattr(cause, "constraint_name", None) or getattr(exc.orig, "constraint_name", None)
    if isinstance(name, str):
        return name
    match = _CONSTRAINT.search(str(exc.orig))
    return match.group(1) if match else None
