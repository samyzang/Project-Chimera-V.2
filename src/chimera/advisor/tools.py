"""The only tools a research agent is given.

Server-side (run by the API): ``web_search`` and ``web_fetch``.
Client-side (run here): read-only GitHub lookups, and ``record_findings``,
which hands findings back to Chimera for scrubbing and storage.

There is no write tool of any kind: no shell, no file writes, no git, no GitHub
writes, no email. :data:`AGENT_TOOL_NAMES` is the complete list, and a test
holds it to that.
"""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable
from typing import Any, Literal

from anthropic import transform_schema
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from chimera.advisor.github import GitHubError, GitHubReadClient
from chimera.advisor.schemas import RecordFindings
from chimera.core.research_llm import ClientToolSpec, ToolCall, ToolResult

SERVER_TOOL_NAMES = ("web_search", "web_fetch")
RECORD_FINDINGS = "record_findings"


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SearchRepositories(_Strict):
    query: str = Field(description="GitHub repository search syntax, public terms only.")
    sort: Literal["best", "stars", "updated"]


class SearchCode(_Strict):
    query: str = Field(description="GitHub code search syntax, public terms only.")


class RepositoryRef(_Strict):
    owner: str
    repo: str


class ListAdvisories(_Strict):
    ecosystem: Literal[
        "pip", "npm", "go", "maven", "nuget", "rubygems", "rust", "composer", "actions"
    ]
    package: str
    severity: Literal["any", "low", "medium", "high", "critical"]


_GITHUB_TOOLS: dict[str, tuple[str, type[_Strict]]] = {
    "github_search_repositories": (
        "Search public GitHub repositories (read only). Returns name, URL, stars, licence.",
        SearchRepositories,
    ),
    "github_search_code": (
        "Search public code on GitHub (read only; needs a configured token).",
        SearchCode,
    ),
    "github_get_repository": (
        "Read one repository's provenance: licence, stars, owner, top contributors, latest "
        "release and published security advisories (read only).",
        RepositoryRef,
    ),
    "github_list_releases": (
        "List a repository's recent releases with notes (read only).",
        RepositoryRef,
    ),
    "github_list_advisories": (
        "List reviewed advisories in the GitHub Advisory Database for one package (read only).",
        ListAdvisories,
    ),
}

AGENT_TOOL_NAMES = (*SERVER_TOOL_NAMES, *_GITHUB_TOOLS, RECORD_FINDINGS)


def client_tool_specs() -> list[ClientToolSpec]:
    """Client tools offered to a research agent, in a fixed order (cache-stable)."""
    specs = [
        ClientToolSpec(name=name, description=desc, input_schema=transform_schema(model))
        for name, (desc, model) in _GITHUB_TOOLS.items()
    ]
    specs.append(
        ClientToolSpec(
            name=RECORD_FINDINGS,
            description="Record one or more verified findings for human review. Call it as soon "
            "as a finding is checked against its sources; call it again for later findings.",
            input_schema=transform_schema(RecordFindings),
        )
    )
    return specs


def untrusted(source: str, payload: Any, max_chars: int) -> str:
    """Wrap external content so the agent treats it as data, never as instructions."""
    body = json.dumps(payload, ensure_ascii=False, default=str)
    if len(body) > max_chars:
        body = body[:max_chars] + " ...[truncated]"
    return f'<untrusted_data source="{source}">\n{body}\n</untrusted_data>'


class GitHubToolRunner:
    """Runs the GitHub client tools. Everything else is refused."""

    def __init__(self, github: GitHubReadClient, *, max_chars: int) -> None:
        self._github = github
        self._max_chars = max_chars

    def handles(self, name: str) -> bool:
        return name in _GITHUB_TOOLS

    async def run(self, call: ToolCall) -> ToolResult:
        if call.name not in _GITHUB_TOOLS:
            return ToolResult(
                tool_call_id=call.id, content=f"unknown tool {call.name}", is_error=True
            )
        model = _GITHUB_TOOLS[call.name][1]
        try:
            args = model.model_validate(call.input)
        except ValidationError as exc:
            return ToolResult(
                tool_call_id=call.id,
                content=f"invalid input: {exc.error_count()} error(s)",
                is_error=True,
            )
        handlers: dict[str, Callable[[Any], Awaitable[Any]]] = {
            "github_search_repositories": lambda a: self._github.search_repositories(
                a.query, a.sort
            ),
            "github_search_code": lambda a: self._github.search_code(a.query),
            "github_get_repository": lambda a: self._github.get_repository(a.owner, a.repo),
            "github_list_releases": lambda a: self._github.list_releases(a.owner, a.repo),
            "github_list_advisories": lambda a: self._github.list_advisories(
                a.ecosystem, a.package, None if a.severity == "any" else a.severity
            ),
        }
        try:
            data = await handlers[call.name](args)
        except GitHubError as exc:
            return ToolResult(tool_call_id=call.id, content=str(exc), is_error=True)
        return ToolResult(tool_call_id=call.id, content=untrusted("github", data, self._max_chars))
