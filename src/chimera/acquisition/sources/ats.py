"""Public ATS job boards: Greenhouse, Lever and Ashby.

These are unauthenticated GET endpoints for postings the employer chose to
publish. Board tokens come from settings. Application (POST) endpoints are
never called: they need the employer's secret key and would be a submission.
"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from typing import Any

import httpx

from chimera.acquisition.sources.base import (
    RawOpportunity,
    get_json,
    html_to_text,
    infer_employment_type,
    parse_datetime,
)
from chimera.core.errors import ExternalToolError

logger = logging.getLogger(__name__)

GREENHOUSE_URL = "https://boards-api.greenhouse.io/v1/boards/{token}/jobs"
LEVER_URL = "https://api.lever.co/v0/postings/{company}"
ASHBY_URL = "https://api.ashbyhq.com/posting-api/job-board/{name}"


class GreenhouseSource:
    name = "greenhouse"

    def __init__(self, client: httpx.AsyncClient, boards: list[str]) -> None:
        self._client = client
        self._boards = boards

    async def fetch(self) -> AsyncIterator[RawOpportunity]:
        for token in self._boards:
            try:
                data = await get_json(
                    self._client, GREENHOUSE_URL.format(token=token), params={"content": "true"}
                )
            except ExternalToolError as exc:
                logger.warning("greenhouse board %s skipped: %s", token, exc)
                continue
            for job in data.get("jobs") or []:
                yield self._normalize(token, job)

    def _normalize(self, token: str, job: dict[str, Any]) -> RawOpportunity:
        text = html_to_text(job.get("content"))
        org = job.get("company_name") or token
        return RawOpportunity(
            source=self.name,
            external_id=f"{token}:{job['id']}",
            url=job.get("absolute_url"),
            title=str(job.get("title") or ""),
            organization=org,
            employment_type=infer_employment_type(job.get("title"), text),
            text=text,
            location=(job.get("location") or {}).get("name"),
            posted_at=parse_datetime(job.get("first_published") or job.get("updated_at")),
            raw={k: v for k, v in job.items() if k != "content"},
        )


class LeverSource:
    name = "lever"

    def __init__(self, client: httpx.AsyncClient, companies: list[str]) -> None:
        self._client = client
        self._companies = companies

    async def fetch(self) -> AsyncIterator[RawOpportunity]:
        for company in self._companies:
            try:
                data = await get_json(
                    self._client, LEVER_URL.format(company=company), params={"mode": "json"}
                )
            except ExternalToolError as exc:
                logger.warning("lever site %s skipped: %s", company, exc)
                continue
            for posting in data or []:
                yield self._normalize(company, posting)

    def _normalize(self, company: str, p: dict[str, Any]) -> RawOpportunity:
        parts = [p.get("descriptionPlain") or html_to_text(p.get("description"))]
        for section in p.get("lists") or []:
            parts.append(f"{section.get('text', '')}\n{html_to_text(section.get('content'))}")
        parts.append(p.get("additionalPlain") or html_to_text(p.get("additional")))
        text = "\n\n".join(x.strip() for x in parts if x and x.strip())
        categories = p.get("categories") or {}
        return RawOpportunity(
            source=self.name,
            external_id=f"{company}:{p['id']}",
            url=p.get("hostedUrl") or p.get("applyUrl"),
            title=str(p.get("text") or ""),
            organization=company,
            employment_type=infer_employment_type(categories.get("commitment"), text),
            text=text,
            location=categories.get("location"),
            posted_at=parse_datetime(p.get("createdAt")),
            raw={k: v for k, v in p.items() if k not in ("description", "lists", "additional")},
        )


class AshbySource:
    name = "ashby"

    def __init__(self, client: httpx.AsyncClient, boards: list[str]) -> None:
        self._client = client
        self._boards = boards

    async def fetch(self) -> AsyncIterator[RawOpportunity]:
        for board in self._boards:
            try:
                data = await get_json(
                    self._client,
                    ASHBY_URL.format(name=board),
                    params={"includeCompensation": "true"},
                )
            except ExternalToolError as exc:
                logger.warning("ashby board %s skipped: %s", board, exc)
                continue
            for job in data.get("jobs") or []:
                if job.get("isListed") is False:  # direct-link-only jobs stay unlisted
                    continue
                yield self._normalize(board, job)

    def _normalize(self, board: str, job: dict[str, Any]) -> RawOpportunity:
        text = job.get("descriptionPlain") or html_to_text(job.get("descriptionHtml"))
        return RawOpportunity(
            source=self.name,
            external_id=f"{board}:{job['id']}",
            url=job.get("jobUrl") or job.get("applyUrl"),
            title=str(job.get("title") or ""),
            organization=board,
            employment_type=infer_employment_type(job.get("employmentType"), text),
            text=text,
            location=job.get("location"),
            posted_at=parse_datetime(job.get("publishedAt")),
            raw={k: v for k, v in job.items() if k not in ("descriptionHtml", "descriptionPlain")},
        )
