"""SAM.gov Contract Opportunities: Get Opportunities v2 API and the Data Services CSV.

The API quota is tight (10 requests a day for a non-federal key without a SAM
role), so :class:`SamGovApiSource` spends at most ``max_requests`` per run and
stops early when the budget runs out. Nightly bulk ingestion should use
:class:`SamGovCsvSource`, which does not count against the API quota.
"""

from __future__ import annotations

import csv
import io
import logging
import tempfile
from collections.abc import AsyncIterator, Iterator
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import anyio
import httpx
from pydantic import SecretStr

from chimera.acquisition.sources.base import (
    RawOpportunity,
    ensure_fetch_allowed,
    get_json,
    html_to_text,
    parse_datetime,
)
from chimera.core.enums import EmploymentType
from chimera.core.errors import ExternalToolError

logger = logging.getLogger(__name__)

SOURCE_API = "sam_gov"
SOURCE_CSV = "sam_gov"  # same notice ids, so API and CSV rows dedupe together
_UI_LINK = "https://sam.gov/opp/{notice_id}/view"


class RequestBudget:
    """Counts requests against a per-run cap."""

    def __init__(self, limit: int) -> None:
        self.limit = limit
        self.used = 0

    def take(self) -> bool:
        if self.used >= self.limit:
            return False
        self.used += 1
        return True


def _place(pop: dict[str, Any] | None) -> str | None:
    if not pop:
        return None
    city = (pop.get("city") or {}).get("name")
    state = (pop.get("state") or {}).get("code")
    country = (pop.get("country") or {}).get("code")
    parts = [p for p in (city, state, country) if p]
    return ", ".join(parts) or None


def _metadata_text(fields: dict[str, Any]) -> str:
    return "\n".join(f"{k}: {v}" for k, v in fields.items() if v not in (None, ""))


def resource_links(record: dict[str, Any]) -> tuple[list[str] | None, list[str]]:
    """Attachment URLs from a v2 record's ``resourceLinks``, and any problems reading them.

    The API documents ``resourceLinks`` as "Direct URL to download attachments in the
    opportunity", an array of strings, null when there are none
    (https://open.gsa.gov/api/get-opportunities-public-api/). Objects with a ``link``,
    ``url`` or ``href`` are also accepted. A record without the field returns
    ``None`` (unknown), which the GovCon gate does not clear.
    """
    if "resourceLinks" not in record:
        return None, []
    raw = record["resourceLinks"]
    if raw is None:
        return [], []
    if not isinstance(raw, list):
        return [], ["resourceLinks has an unexpected shape; attachments not checked"]
    links: list[str] = []
    issues: list[str] = []
    for entry in raw:
        url = entry
        if isinstance(entry, dict):
            url = entry.get("link") or entry.get("url") or entry.get("href")
        if isinstance(url, str) and url.startswith("http"):
            links.append(url.strip())
        else:
            issues.append("an attachment link could not be read; attachments not all checked")
    return links, issues


class SamGovApiSource:
    """Incremental pull from the Get Opportunities v2 API."""

    name = SOURCE_API

    def __init__(
        self,
        client: httpx.AsyncClient,
        *,
        api_key: SecretStr,
        base_url: str = "https://api.sam.gov/opportunities/v2/search",
        posted_from: date,
        posted_to: date,
        page_size: int = 1000,
        max_requests: int = 3,
        fetch_descriptions: bool = False,
        extra_params: dict[str, str] | None = None,
    ) -> None:
        if posted_to < posted_from or posted_to - posted_from > timedelta(days=365):
            raise ValueError("SAM.gov needs a posted-date window of one year or less")
        self._client = client
        self._key = api_key
        self._base_url = base_url
        self._from = posted_from
        self._to = posted_to
        self._page_size = page_size
        self.budget = RequestBudget(max_requests)
        self._fetch_descriptions = fetch_descriptions
        self._extra = extra_params or {}

    async def fetch(self) -> AsyncIterator[RawOpportunity]:
        page = 0
        while self.budget.take():
            params = {
                "api_key": self._key.get_secret_value(),
                "postedFrom": self._from.strftime("%m/%d/%Y"),
                "postedTo": self._to.strftime("%m/%d/%Y"),
                "limit": str(self._page_size),
                "offset": str(page),  # page index, not record offset
                **self._extra,
            }
            data = await get_json(self._client, self._base_url, params=params)
            records: list[dict[str, Any]] = data.get("opportunitiesData") or []
            for record in records:
                yield await self._normalize(record)
            total = int(data.get("totalRecords") or 0)
            page += 1
            if not records or page * self._page_size >= total:
                return
        logger.warning(
            "SAM.gov request budget (%d) exhausted; remaining pages left for the next run",
            self.budget.limit,
        )

    async def _description(self, url: str) -> tuple[str, str | None]:
        """The description text, or ``("", reason)`` when it was not retrieved."""
        if not self.budget.take():
            return "", "description not retrieved: SAM.gov request budget used up"
        ensure_fetch_allowed(url)
        try:
            response = await self._client.get(url, params={"api_key": self._key.get_secret_value()})
            response.raise_for_status()
        except httpx.HTTPError as exc:
            logger.warning("SAM.gov description fetch failed: %s", type(exc).__name__)
            return "", f"description not retrieved: {type(exc).__name__}"
        try:
            body = response.json()
            text = html_to_text(str(body.get("description", "")))
        except ValueError:
            text = html_to_text(response.text)
        return text, None

    async def _normalize(self, r: dict[str, Any]) -> RawOpportunity:
        notice_id = str(r["noticeId"])
        # Per the API docs, "description" is a link that needs the API key appended.
        description = str(r.get("description") or "")
        if description.lower() == "null":
            description = ""
        body = ""
        issues: list[str] = []
        if description.startswith("http"):
            if self._fetch_descriptions:
                body, issue = await self._description(description)
                issues.extend([issue] if issue else [])
            else:
                issues.append(
                    "description not retrieved (CHIMERA_SAM_GOV_FETCH_DESCRIPTIONS is off)"
                )
        elif description:
            body = html_to_text(description)
        links, link_issues = resource_links(r)
        issues.extend(link_issues)
        meta = _metadata_text(
            {
                "Solicitation number": r.get("solicitationNumber"),
                "Notice type": r.get("type"),
                "Agency": r.get("fullParentPathName"),
                "NAICS": r.get("naicsCode"),
                "PSC": r.get("classificationCode"),
                "Set-aside": r.get("typeOfSetAsideDescription"),
                "Response deadline": r.get("responseDeadLine"),
            }
        )
        return RawOpportunity(
            source=SOURCE_API,
            external_id=notice_id,
            url=r.get("uiLink") or _UI_LINK.format(notice_id=notice_id),
            title=str(r.get("title") or notice_id),
            organization=r.get("fullParentPathName"),
            employment_type=EmploymentType.GOVCON,
            text="\n\n".join(p for p in (meta, body) if p),
            location=_place(r.get("placeOfPerformance")),
            posted_at=parse_datetime(r.get("postedDate")),
            deadline=parse_datetime(r.get("responseDeadLine")),
            naics=(str(r["naicsCode"])[:6] if r.get("naicsCode") else None),
            set_aside=r.get("typeOfSetAside") or None,
            attachment_links=links,
            document_issues=issues,
            raw=r,
        )


# Column names in SAM Data Services' ContractOpportunitiesFullCSV.csv.
_CSV_FIELDS = {
    "notice_id": "NoticeId",
    "title": "Title",
    "solicitation": "Sol#",
    "agency": "Department/Ind.Agency",
    "office": "Office",
    "posted": "PostedDate",
    "type": "Type",
    "set_aside_code": "SetASideCode",
    "set_aside": "SetASide",
    "deadline": "ResponseDeadLine",
    "naics": "NaicsCode",
    "psc": "ClassificationCode",
    "pop_city": "PopCity",
    "pop_state": "PopState",
    "pop_country": "PopCountry",
    "active": "Active",
    "link": "Link",
    "description": "Description",
}


class SamGovCsvSource:
    """Loader for SAM's Contract Opportunities bulk CSV, from a file or a URL.

    Args:
        location: Local path or ``https://`` URL of the CSV.
        client: Needed only for a URL; the file is streamed to a temp file first.
        posted_since: Skip notices posted before this date.
        active_only: Skip rows whose ``Active`` column is not ``Yes``.
        naics_prefixes: Keep only these NAICS codes or prefixes (all if empty).
    """

    name = SOURCE_CSV

    def __init__(
        self,
        location: str | Path,
        *,
        client: httpx.AsyncClient | None = None,
        posted_since: date | None = None,
        active_only: bool = True,
        naics_prefixes: tuple[str, ...] = (),
        encoding: str = "cp1252",
    ) -> None:
        self._location = str(location)
        self._client = client
        self._since = posted_since
        self._active_only = active_only
        self._naics = naics_prefixes
        self._encoding = encoding

    async def fetch(self) -> AsyncIterator[RawOpportunity]:
        if self._location.startswith(("http://", "https://")):
            with tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / "opportunities.csv"
                await self._download(path)
                for item in self._read(path):
                    yield item
        else:
            for item in self._read(Path(self._location)):
                yield item

    async def _download(self, path: Path) -> None:
        if self._client is None:
            raise ValueError("an httpx client is required to download the SAM CSV")
        ensure_fetch_allowed(self._location)
        try:
            async with self._client.stream("GET", self._location) as response:
                response.raise_for_status()
                async with await anyio.open_file(path, "wb") as out:
                    async for chunk in response.aiter_bytes():
                        await out.write(chunk)
        except httpx.HTTPError as exc:
            raise ExternalToolError(f"SAM CSV download failed: {type(exc).__name__}") from exc

    def _read(self, path: Path) -> Iterator[RawOpportunity]:
        with path.open(encoding=self._encoding, errors="replace", newline="") as fh:
            yield from self.parse(fh)

    def parse(self, fh: io.TextIOBase | Any) -> Iterator[RawOpportunity]:
        """Yield opportunities from an open CSV text stream."""
        f = _CSV_FIELDS
        for row in csv.DictReader(fh):
            row = {k.strip().lstrip("﻿"): (v or "").strip() for k, v in row.items() if k}
            notice_id = row.get(f["notice_id"])
            if not notice_id:
                continue
            if self._active_only and row.get(f["active"], "").lower() not in ("yes", "true"):
                continue
            posted = parse_datetime(row.get(f["posted"]))
            if self._since and (posted is None or posted.date() < self._since):
                continue
            naics = row.get(f["naics"]) or None
            if self._naics and not (naics and naics.startswith(self._naics)):
                continue
            yield self._normalize(row, notice_id, posted, naics)

    @staticmethod
    def _normalize(
        row: dict[str, str], notice_id: str, posted: datetime | None, naics: str | None
    ) -> RawOpportunity:
        f = _CSV_FIELDS
        meta = _metadata_text(
            {
                "Solicitation number": row.get(f["solicitation"]),
                "Notice type": row.get(f["type"]),
                "Agency": row.get(f["agency"]),
                "Office": row.get(f["office"]),
                "NAICS": naics,
                "PSC": row.get(f["psc"]),
                "Set-aside": row.get(f["set_aside"]),
                "Response deadline": row.get(f["deadline"]),
            }
        )
        body = html_to_text(row.get(f["description"]))
        place = ", ".join(
            p for p in (row.get(f["pop_city"]), row.get(f["pop_state"])) if p
        ) or row.get(f["pop_country"])
        return RawOpportunity(
            source=SOURCE_CSV,
            external_id=notice_id,
            url=row.get(f["link"]) or _UI_LINK.format(notice_id=notice_id),
            title=row.get(f["title"]) or notice_id,
            organization=row.get(f["agency"]) or None,
            employment_type=EmploymentType.GOVCON,
            text="\n\n".join(p for p in (meta, body) if p),
            location=place or None,
            posted_at=posted,
            deadline=parse_datetime(row.get(f["deadline"])),
            naics=naics[:6] if naics else None,
            set_aside=row.get(f["set_aside_code"]) or None,
            raw={k: v for k, v in row.items() if k != f["description"]},
        )
