"""Keyed aggregator APIs: USAJOBS and Adzuna."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from typing import Any

import httpx
from pydantic import SecretStr

from chimera.acquisition.sources.base import (
    RawOpportunity,
    get_json,
    html_to_text,
    infer_employment_type,
    parse_datetime,
)
from chimera.core.enums import EmploymentType

logger = logging.getLogger(__name__)

USAJOBS_URL = "https://data.usajobs.gov/api/search"
ADZUNA_URL = "https://api.adzuna.com/v1/api/jobs/{country}/search/{page}"


class UsaJobsSource:
    """USAJOBS search API. Federal positions are W-2 government employment."""

    name = "usajobs"

    def __init__(
        self,
        client: httpx.AsyncClient,
        *,
        api_key: SecretStr,
        user_agent: str,
        keywords: list[str],
        max_pages: int = 1,
        results_per_page: int = 500,
    ) -> None:
        self._client = client
        self._key = api_key
        self._user_agent = user_agent
        self._keywords = keywords or [""]
        self._max_pages = max_pages
        self._per_page = results_per_page

    async def fetch(self) -> AsyncIterator[RawOpportunity]:
        headers = {
            "Host": "data.usajobs.gov",
            "User-Agent": self._user_agent,
            "Authorization-Key": self._key.get_secret_value(),
        }
        for keyword in self._keywords:
            for page in range(1, self._max_pages + 1):
                params: dict[str, str] = {"ResultsPerPage": str(self._per_page), "Page": str(page)}
                if keyword:
                    params["Keyword"] = keyword
                data = await get_json(self._client, USAJOBS_URL, params=params, headers=headers)
                result = data.get("SearchResult") or {}
                items = result.get("SearchResultItems") or []
                for item in items:
                    yield self._normalize(item)
                pages = int(((result.get("UserArea") or {}).get("NumberOfPages")) or 1)
                if not items or page >= pages:
                    break

    def _normalize(self, item: dict[str, Any]) -> RawOpportunity:
        d = item.get("MatchedObjectDescriptor") or {}
        details = (d.get("UserArea") or {}).get("Details") or {}
        duties = details.get("MajorDuties") or []
        parts = [
            details.get("JobSummary"),
            d.get("QualificationSummary"),
            "\n".join(duties) if isinstance(duties, list) else str(duties),
        ]
        text = "\n\n".join(html_to_text(p) for p in parts if p)
        return RawOpportunity(
            source=self.name,
            external_id=str(item.get("MatchedObjectId") or d.get("PositionID")),
            url=d.get("PositionURI"),
            title=str(d.get("PositionTitle") or ""),
            organization=d.get("OrganizationName") or d.get("DepartmentName"),
            employment_type=EmploymentType.W2,
            text=text,
            location=d.get("PositionLocationDisplay"),
            posted_at=parse_datetime(d.get("PublicationStartDate")),
            deadline=parse_datetime(d.get("ApplicationCloseDate")),
            raw=d,
        )


class AdzunaSource:
    name = "adzuna"

    def __init__(
        self,
        client: httpx.AsyncClient,
        *,
        app_id: str,
        app_key: SecretStr,
        country: str = "us",
        keywords: list[str],
        max_pages: int = 1,
        results_per_page: int = 50,
    ) -> None:
        self._client = client
        self._id = app_id
        self._key = app_key
        self._country = country.lower()
        self._keywords = keywords or [""]
        self._max_pages = max_pages
        self._per_page = results_per_page

    async def fetch(self) -> AsyncIterator[RawOpportunity]:
        for keyword in self._keywords:
            for page in range(1, self._max_pages + 1):
                params = {
                    "app_id": self._id,
                    "app_key": self._key.get_secret_value(),
                    "results_per_page": str(self._per_page),
                    "content-type": "application/json",
                }
                if keyword:
                    params["what"] = keyword
                url = ADZUNA_URL.format(country=self._country, page=page)
                data = await get_json(self._client, url, params=params)
                results = data.get("results") or []
                for job in results:
                    yield self._normalize(job)
                if len(results) < self._per_page:
                    break

    def _normalize(self, job: dict[str, Any]) -> RawOpportunity:
        text = html_to_text(job.get("description"))
        return RawOpportunity(
            source=self.name,
            external_id=f"{self._country}:{job['id']}",
            url=job.get("redirect_url"),
            title=html_to_text(job.get("title")),
            organization=(job.get("company") or {}).get("display_name"),
            employment_type=infer_employment_type(job.get("contract_type"), text),
            text=text,
            location=(job.get("location") or {}).get("display_name"),
            posted_at=parse_datetime(job.get("created")),
            raw=job,
        )
