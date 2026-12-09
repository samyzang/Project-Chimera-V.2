"""Shared API dependencies: DB session, Module 4 settings, Celery dispatch."""

from __future__ import annotations

import logging
import re
from typing import Annotated, Any

from fastapi import Depends
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from chimera.core.db import get_session
from chimera.execution_env.settings import ExecutionSettings, get_execution_settings
from chimera.workers.celery_app import celery_app

logger = logging.getLogger(__name__)

Session = Annotated[AsyncSession, Depends(get_session)]
ExecSettings = Annotated[ExecutionSettings, Depends(get_execution_settings)]

_CONSTRAINT = re.compile(r'constraint "([^"]+)"')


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
