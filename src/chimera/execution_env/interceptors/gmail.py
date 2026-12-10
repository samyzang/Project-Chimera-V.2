"""Gmail reader: ``users.messages.list`` and ``users.messages.get`` (read-only scope)."""

from __future__ import annotations

import base64
from datetime import UTC, datetime
from typing import Any, Literal

from chimera.core.errors import ExternalToolError
from chimera.execution_env.interceptors.base import InboundItem

READONLY_SCOPE = "https://www.googleapis.com/auth/gmail.readonly"


def _header(headers: list[dict[str, str]], name: str) -> str:
    for h in headers:
        if h.get("name", "").lower() == name.lower():
            return h.get("value", "")
    return ""


def _plain_text(payload: dict[str, Any]) -> str | None:
    """First text/plain body in a (possibly multipart) message payload."""
    if payload.get("mimeType") == "text/plain":
        data = (payload.get("body") or {}).get("data")
        if data:
            return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4)).decode(
                "utf-8", errors="replace"
            )
    for part in payload.get("parts") or []:
        text = _plain_text(part)
        if text is not None:
            return text
    return None


class GmailInterceptor:
    """Reads messages matching a Gmail search query.

    Args:
        service: A Gmail API resource from ``googleapiclient.discovery.build`` built
            with :data:`READONLY_SCOPE` credentials (or a fake with the same shape).
        query: Gmail search query.
    """

    source: Literal["email"] = "email"

    def __init__(self, service: Any, query: str, user_id: str = "me") -> None:
        self._service = service
        self._query = query
        self._user = user_id

    def fetch(self, *, since: datetime | None, limit: int) -> list[InboundItem]:
        query = self._query
        if since is not None:
            query = f"{query} after:{int(since.timestamp())}"
        messages = self._service.users().messages()
        try:
            listing = messages.list(userId=self._user, q=query, maxResults=limit).execute()
            items: list[InboundItem] = []
            for ref in listing.get("messages", []) or []:
                msg = messages.get(userId=self._user, id=ref["id"], format="full").execute()
                payload = msg.get("payload") or {}
                headers = payload.get("headers") or []
                subject = _header(headers, "Subject")
                body = _plain_text(payload) or msg.get("snippet", "")
                items.append(
                    InboundItem(
                        source="email",
                        channel=self._query,
                        sender=_header(headers, "From") or "unknown",
                        text=f"Subject: {subject}\n\n{body}" if subject else body,
                        received_at=datetime.fromtimestamp(
                            int(msg.get("internalDate", "0")) / 1000, tz=UTC
                        ),
                        external_id=str(msg["id"]),
                    )
                )
        except ExternalToolError:
            raise
        except Exception as exc:
            raise ExternalToolError(f"gmail: could not read messages: {exc}") from exc
        return items
