"""A read-only GitHub REST client for research agents.

It can only send ``GET`` requests: there is no method that posts, patches or
deletes anything, and :meth:`GitHubReadClient._get` is the only place a request
is made. The optional token comes from settings and should be a fine-grained
token with read-only public access. Text fields from GitHub are untrusted and
are neutralised before the model sees them.
"""

from __future__ import annotations

import re
from typing import Any

import httpx

from chimera.advisor.sanitize import check_public_text, neutralise
from chimera.advisor.settings import AdvisorSettings

_NAME = re.compile(r"^[A-Za-z0-9_.-]{1,100}$")
_ECOSYSTEMS = frozenset(
    {"pip", "npm", "go", "maven", "nuget", "rubygems", "rust", "composer", "actions"}
)
_SEVERITIES = frozenset({"low", "medium", "high", "critical"})
API_VERSION = "2022-11-28"


class GitHubError(Exception):
    """A lookup failed or its input was refused; the message goes back to the agent."""


def _text(value: Any, limit: int = 500) -> str | None:
    return neutralise(str(value), max_chars=limit) if value else None


def _check_name(*names: str) -> None:
    for name in names:
        if not _NAME.match(name):
            raise GitHubError(f"not a valid GitHub owner or repository name: {name!r}")


def _check_query(query: str) -> str:
    query = query.strip()
    if not query or len(query) > 256:
        raise GitHubError("query must be 1-256 characters")
    reasons = check_public_text(query)
    if reasons:
        raise GitHubError("query refused: " + "; ".join(reasons))
    return query


class GitHubReadClient:
    def __init__(self, settings: AdvisorSettings, client: httpx.AsyncClient) -> None:
        self._base = settings.github_api_url.rstrip("/")
        self._token = settings.github_token
        self._client = client
        self.requests = 0

    @property
    def has_token(self) -> bool:
        return self._token is not None

    async def _get(self, path: str, params: dict[str, Any] | None = None) -> Any:
        headers = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": API_VERSION}
        if self._token is not None:
            headers["Authorization"] = f"Bearer {self._token.get_secret_value()}"
        self.requests += 1
        try:
            response = await self._client.get(f"{self._base}{path}", params=params, headers=headers)
        except httpx.HTTPError as exc:
            raise GitHubError(f"GitHub request failed: {type(exc).__name__}") from exc
        if response.status_code in (401, 403, 429):
            raise GitHubError(
                f"GitHub refused the request ({response.status_code}); rate limit or auth"
            )
        if response.status_code == 404:
            raise GitHubError("not found on GitHub")
        if response.status_code >= 400:
            raise GitHubError(f"GitHub error {response.status_code}")
        return response.json()

    # ------------------------------------------------------------------ search

    async def search_repositories(self, query: str, sort: str = "best", limit: int = 8) -> Any:
        params: dict[str, Any] = {"q": _check_query(query), "per_page": max(1, min(limit, 10))}
        if sort in ("stars", "updated"):
            params["sort"] = sort
        data = await self._get("/search/repositories", params)
        return [
            {
                "full_name": r.get("full_name"),
                "url": r.get("html_url"),
                "description": _text(r.get("description")),
                "stars": r.get("stargazers_count"),
                "license": (r.get("license") or {}).get("spdx_id"),
                "pushed_at": r.get("pushed_at"),
                "archived": r.get("archived"),
            }
            for r in data.get("items", [])
        ]

    async def search_code(self, query: str, limit: int = 8) -> Any:
        if not self.has_token:
            raise GitHubError(
                "code search needs CHIMERA_ADVISOR_GITHUB_TOKEN; use repository search"
            )
        params = {"q": _check_query(query), "per_page": max(1, min(limit, 10))}
        data = await self._get("/search/code", params)
        return [
            {
                "repository": (i.get("repository") or {}).get("full_name"),
                "path": i.get("path"),
                "url": i.get("html_url"),
            }
            for i in data.get("items", [])
        ]

    # ------------------------------------------------------------------ repositories

    async def get_repository(self, owner: str, repo: str) -> Any:
        """Provenance facts: licence, stars, maintainers, last release, open advisories."""
        _check_name(owner, repo)
        r = await self._get(f"/repos/{owner}/{repo}")
        out: dict[str, Any] = {
            "full_name": r.get("full_name"),
            "url": r.get("html_url"),
            "description": _text(r.get("description")),
            "license": (r.get("license") or {}).get("spdx_id"),
            "stars": r.get("stargazers_count"),
            "open_issues": r.get("open_issues_count"),
            "pushed_at": r.get("pushed_at"),
            "archived": r.get("archived"),
            "owner": (r.get("owner") or {}).get("login"),
        }
        try:
            latest = await self._get(f"/repos/{owner}/{repo}/releases/latest")
            out["last_release"] = latest.get("tag_name")
            out["last_release_date"] = latest.get("published_at")
        except GitHubError:
            out["last_release"] = out["last_release_date"] = None
        try:
            people = await self._get(f"/repos/{owner}/{repo}/contributors", {"per_page": 5})
            out["top_contributors"] = [p.get("login") for p in people if isinstance(p, dict)]
        except GitHubError:
            out["top_contributors"] = []
        try:
            advisories = await self._get(
                f"/repos/{owner}/{repo}/security-advisories", {"state": "published", "per_page": 30}
            )
            out["published_repository_advisories"] = len(advisories)
        except GitHubError:
            out["published_repository_advisories"] = None
        return out

    async def list_releases(self, owner: str, repo: str, limit: int = 5) -> Any:
        _check_name(owner, repo)
        data = await self._get(
            f"/repos/{owner}/{repo}/releases", {"per_page": max(1, min(limit, 10))}
        )
        return [
            {
                "tag": rel.get("tag_name"),
                "name": _text(rel.get("name"), 200),
                "published_at": rel.get("published_at"),
                "prerelease": rel.get("prerelease"),
                "url": rel.get("html_url"),
                "notes": _text(rel.get("body"), 1500),
            }
            for rel in data
        ]

    # ------------------------------------------------------------------ advisories

    async def list_advisories(
        self, ecosystem: str, package: str, severity: str | None = None, limit: int = 10
    ) -> Any:
        """Reviewed advisories from the GitHub Advisory Database for one package."""
        if ecosystem not in _ECOSYSTEMS:
            raise GitHubError(f"ecosystem must be one of {sorted(_ECOSYSTEMS)}")
        if not re.match(r"^[@A-Za-z0-9_./-]{1,214}$", package):
            raise GitHubError("not a valid package name")
        params: dict[str, Any] = {
            "ecosystem": ecosystem,
            "affects": package,
            "type": "reviewed",
            "per_page": max(1, min(limit, 20)),
        }
        if severity in _SEVERITIES:
            params["severity"] = severity
        data = await self._get("/advisories", params)
        return [
            {
                "ghsa_id": a.get("ghsa_id"),
                "cve_id": a.get("cve_id"),
                "severity": a.get("severity"),
                "summary": _text(a.get("summary"), 300),
                "published_at": a.get("published_at"),
                "withdrawn_at": a.get("withdrawn_at"),
                "url": a.get("html_url"),
                "vulnerabilities": [
                    {
                        "package": (v.get("package") or {}).get("name"),
                        "vulnerable_version_range": v.get("vulnerable_version_range"),
                        "first_patched_version": v.get("first_patched_version"),
                    }
                    for v in a.get("vulnerabilities") or []
                    if isinstance(v, dict)
                ],
            }
            for a in data
        ]
