"""Jira reader: JQL search over the REST API (GET only)."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

import httpx

from chimera.core.errors import ExternalToolError
from chimera.execution_env.interceptors.base import InboundItem

SEARCH_PATH = "/rest/api/3/search/jql"


def adf_text(node: Any) -> str:
    """Flatten Atlassian Document Format (or a plain string) to text."""
    if node is None:
        return ""
    if isinstance(node, str):
        return node
    if isinstance(node, dict):
        if node.get("type") == "text":
            return str(node.get("text", ""))
        parts = [adf_text(child) for child in node.get("content") or []]
        sep = "\n" if node.get("type") in {"doc", "paragraph"} else ""
        return sep.join(p for p in parts if p)
    if isinstance(node, list):
        return "\n".join(adf_text(n) for n in node)
    return ""


class JiraInterceptor:
    """Reads issues matching a JQL query.

    Args:
        client: An ``httpx.Client`` with ``base_url`` and auth set (tests use a mock transport).
        jql: The JQL query.
    """

    source: Literal["jira"] = "jira"

    def __init__(self, client: httpx.Client, jql: str) -> None:
        self._client = client
        self._jql = jql

    def fetch(self, *, since: datetime | None, limit: int) -> list[InboundItem]:
        jql = self._jql
        if since is not None:
            jql = f'({jql}) AND updated >= "{since:%Y-%m-%d %H:%M}"'
        try:
            response = self._client.get(
                SEARCH_PATH,
                params={
                    "jql": jql,
                    "maxResults": limit,
                    "fields": "summary,description,reporter,updated,project",
                },
            )
            response.raise_for_status()
            data = response.json()
        except httpx.HTTPError as exc:
            raise ExternalToolError(f"jira: search failed: {exc}") from exc
        items: list[InboundItem] = []
        for issue in data.get("issues", []) or []:
            fields = issue.get("fields") or {}
            reporter = fields.get("reporter") or {}
            summary = fields.get("summary") or ""
            description = adf_text(fields.get("description"))
            items.append(
                InboundItem(
                    source="jira",
                    channel=(fields.get("project") or {}).get("key", ""),
                    sender=reporter.get("displayName") or reporter.get("accountId") or "unknown",
                    text=f"{issue['key']}: {summary}\n\n{description}".strip(),
                    received_at=datetime.fromisoformat(fields["updated"]),
                    external_id=str(issue["key"]),
                )
            )
        return items
