"""Shared types for the inbound interceptors.

Interceptors are *readers*: they only list and read messages and expose no
method that writes, sends, labels or deletes anything. Everything they ingest
is untrusted data. It is stored in typed fields of ``TaskQueue.input_data``;
which workload a message belongs to comes from the interceptor's configuration,
never from the message text.
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime
from pathlib import Path
from typing import Annotated, Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from chimera.db.models import TaskQueue

Source = Literal["slack", "email", "jira"]
_ENV_NAME = r"^[A-Z][A-Z0-9_]*$"


class InboundItem(BaseModel):
    """One normalised inbound message."""

    model_config = ConfigDict(frozen=True)

    source: Source
    channel: str = Field(description="Slack channel id, mailbox query or Jira project.")
    sender: str
    text: str
    received_at: datetime
    external_id: str = Field(min_length=1, description="Stable id in the source system.")


class Interceptor(Protocol):
    """A read-only source of inbound messages."""

    @property
    def source(self) -> Source: ...

    def fetch(self, *, since: datetime | None, limit: int) -> list[InboundItem]: ...


class _SourceConfig(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    task_type: str | None = Field(default=None, max_length=64)


class SlackSourceConfig(_SourceConfig):
    source: Literal["slack"] = "slack"
    channels: list[str] = Field(min_length=1)
    token_env: str = Field(pattern=_ENV_NAME, description="Env var holding the bot token.")


class GmailSourceConfig(_SourceConfig):
    source: Literal["email"] = "email"
    query: str = "in:inbox newer_than:2d"
    token_env: str = Field(
        pattern=_ENV_NAME, description="Env var holding authorized-user OAuth JSON."
    )
    send_token_env: str | None = Field(
        default=None,
        pattern=_ENV_NAME,
        description="Separate OAuth JSON with the gmail.send scope; without it, no email is sent.",
    )


class JiraSourceConfig(_SourceConfig):
    source: Literal["jira"] = "jira"
    base_url: str
    jql: str
    email_env: str = Field(pattern=_ENV_NAME)
    token_env: str = Field(pattern=_ENV_NAME)


SourceConfig = Annotated[
    SlackSourceConfig | GmailSourceConfig | JiraSourceConfig, Field(discriminator="source")
]
_CONFIG_ADAPTER = TypeAdapter(dict[uuid.UUID, list[SourceConfig]])


def load_source_configs(path: Path) -> dict[uuid.UUID, list[SourceConfig]]:
    """Read the workload -> sources map. A missing file means no sources."""
    if not path.is_file():
        return {}
    return _CONFIG_ADAPTER.validate_python(json.loads(path.read_text(encoding="utf-8")))


def reply_address(item: InboundItem) -> str:
    """Where an approved reply goes, fixed at ingest and never taken from model output.

    Slack: ``<channel>:<ts>`` (a thread reply). Email: the sender's address.
    Jira: the issue key.
    """
    return item.sender if item.source == "email" else item.external_id


def default_task_type(source: Source) -> str:
    return f"{source}_message"


async def ingest(
    session: AsyncSession,
    workload_id: uuid.UUID,
    items: list[InboundItem],
    *,
    task_type: str | None = None,
) -> list[TaskQueue]:
    """Create one PENDING ``TaskQueue`` row per new item, skipping known external ids.

    Returns the new rows (flushed, not committed).
    """
    if not items:
        return []
    by_source: dict[str, set[str]] = {}
    for item in items:
        by_source.setdefault(item.source, set()).add(item.external_id)
    seen: set[tuple[str, str]] = set()
    for source, ids in by_source.items():
        rows = await session.scalars(
            select(TaskQueue.input_data["external_id"].astext).where(
                TaskQueue.workload_id == workload_id,
                TaskQueue.source == source,
                TaskQueue.input_data["external_id"].astext.in_(ids),
            )
        )
        seen.update((source, ext) for ext in rows if ext is not None)

    created: list[TaskQueue] = []
    for item in items:
        key = (item.source, item.external_id)
        if key in seen:
            continue
        seen.add(key)
        task = TaskQueue(
            workload_id=workload_id,
            source=item.source,
            task_type=task_type or default_task_type(item.source),
            input_data={
                **item.model_dump(mode="json"),
                "reply_to": reply_address(item),
                "untrusted": True,
            },
        )
        session.add(task)
        created.append(task)
    await session.flush()
    return created
