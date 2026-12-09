"""Honest presence: derived only from real activity the user's own client reports.

There is deliberately no endpoint that sets a status directly, and no heartbeat.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from chimera.api.deps import ExecSettings, Session
from chimera.db.models import UserActivity
from chimera.execution_env.presence import PresenceStatus, derive_presence

router = APIRouter(prefix="/presence", tags=["presence"])


class ActivityIn(BaseModel):
    occurred_at: datetime
    client: str = Field(min_length=1, max_length=64)
    workload_id: uuid.UUID | None = None


class PresenceOut(BaseModel):
    status: PresenceStatus
    since: datetime | None
    until: datetime | None
    basis: str


@router.post("/activity", status_code=status.HTTP_204_NO_CONTENT)
async def report_activity(body: ActivityIn, session: Session, settings: ExecSettings) -> None:
    """Record a real input event from the user's own device."""
    now = datetime.now(UTC)
    if body.occurred_at.tzinfo is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "timestamp needs a timezone")
    if body.occurred_at > now + timedelta(seconds=settings.presence_max_clock_skew_s):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "timestamp is in the future")
    session.add(
        UserActivity(occurred_at=body.occurred_at, client=body.client, workload_id=body.workload_id)
    )
    await session.commit()


@router.get("", response_model=PresenceOut)
async def get_presence(session: Session, settings: ExecSettings) -> PresenceOut:
    """Presence from the latest real activity. Calendar busy blocks are added by the
    execution environment when a calendar is configured."""
    now = datetime.now(UTC)
    last = await session.scalar(select(func.max(UserActivity.occurred_at)))
    p = derive_presence(now=now, busy=[], last_activity=last, settings=settings)
    return PresenceOut(status=p.status, since=p.since, until=p.until, basis=p.basis)
