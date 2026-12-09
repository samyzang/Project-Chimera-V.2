"""Slack reader: ``conversations.history`` only (needs just the ``*:history`` scopes)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Literal

from chimera.core.errors import ExternalToolError
from chimera.execution_env.interceptors.base import InboundItem

# Join/leave notices and similar system events are not work.
_IGNORED_SUBTYPES = {"channel_join", "channel_leave", "channel_topic", "channel_purpose"}


class SlackInterceptor:
    """Reads new messages from configured channels.

    Args:
        client: A ``slack_sdk.WebClient`` (or a fake with ``conversations_history``).
        channels: Channel ids to read.
    """

    source: Literal["slack"] = "slack"

    def __init__(self, client: Any, channels: list[str]) -> None:
        self._client = client
        self._channels = list(channels)

    def fetch(self, *, since: datetime | None, limit: int) -> list[InboundItem]:
        items: list[InboundItem] = []
        for channel in self._channels:
            kwargs: dict[str, Any] = {"channel": channel, "limit": limit}
            if since is not None:
                kwargs["oldest"] = f"{since.timestamp():.6f}"
            try:
                response = self._client.conversations_history(**kwargs)
            except Exception as exc:
                raise ExternalToolError(f"slack: could not read {channel}: {exc}") from exc
            for msg in response.get("messages", []) or []:
                if msg.get("subtype") in _IGNORED_SUBTYPES or not msg.get("ts"):
                    continue
                items.append(
                    InboundItem(
                        source="slack",
                        channel=channel,
                        sender=str(msg.get("user") or msg.get("bot_id") or "unknown"),
                        text=str(msg.get("text") or ""),
                        received_at=datetime.fromtimestamp(float(msg["ts"]), tz=UTC),
                        external_id=f"{channel}:{msg['ts']}",
                    )
                )
        return items
