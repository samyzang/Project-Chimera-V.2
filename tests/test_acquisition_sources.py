"""Source adapters, against hand-written fixtures and httpx.MockTransport (no network)."""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import date
from pathlib import Path
from typing import Any

import httpx
import pytest
from pydantic import SecretStr

from chimera.acquisition.settings import AcquisitionSettings
from chimera.acquisition.sources import (
    AdzunaSource,
    AshbySource,
    GreenhouseSource,
    LeverSource,
    OpportunitySource,
    RawOpportunity,
    SamGovApiSource,
    SamGovCsvSource,
    SourcePolicyError,
    UsaJobsSource,
    build_sources,
    ensure_fetch_allowed,
    is_link_out_only,
)
from chimera.acquisition.sources.base import get_json, html_to_text
from chimera.core.enums import EmploymentType
from chimera.core.errors import ExternalToolError

FIXTURES = Path(__file__).parent / "fixtures" / "acquisition"


def fixture(name: str) -> Any:
    return json.loads((FIXTURES / name).read_text())


def mock_client(handler: Callable[[httpx.Request], httpx.Response]) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


async def collect(source: OpportunitySource) -> list[RawOpportunity]:
    return [item async for item in source.fetch()]


@pytest.mark.parametrize(
    ("url", "blocked"),
    [
        ("https://www.linkedin.com/jobs/view/1", True),
        ("https://linkedin.com/x", True),
        ("https://uk.indeed.com/viewjob?jk=1", True),
        ("https://wellfound.com/jobs/1", True),
        ("https://acme.wd5.myworkdayjobs.com/en-US/careers", True),
        ("https://www.workday.com/", True),
        ("https://notlinkedin.com/", False),
        ("https://boards-api.greenhouse.io/v1/boards/acme/jobs", False),
    ],
)
def test_link_out_only(url: str, blocked: bool) -> None:
    assert is_link_out_only(url) is blocked
    if blocked:
        with pytest.raises(SourcePolicyError):
            ensure_fetch_allowed(url)


async def test_get_json_never_fetches_link_out_domains() -> None:
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(200, json={})

    async with mock_client(handler) as client:
        with pytest.raises(SourcePolicyError):
            await get_json(client, "https://www.linkedin.com/jobs/search")
    assert calls == []


async def test_get_json_error_does_not_leak_api_key() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, json={"error": "quota"})

    async with mock_client(handler) as client:
        with pytest.raises(ExternalToolError) as info:
            await get_json(client, "https://api.sam.gov/x", params={"api_key": "SECRET123"})
    assert "SECRET123" not in str(info.value)


def test_html_to_text_handles_escaped_markup() -> None:
    assert html_to_text("&lt;p&gt;A &amp;amp; B&lt;/p&gt;&lt;li&gt;C&lt;/li&gt;") == "A & B\n\nC"


async def test_greenhouse() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/boards/acme/jobs"
        assert request.url.params["content"] == "true"
        return httpx.Response(200, json=fixture("greenhouse_jobs.json"))

    async with mock_client(handler) as client:
        items = await collect(GreenhouseSource(client, ["acme"]))
    [job] = items
    assert job.key == ("greenhouse", "acme:4001")
    assert job.employment_type is EmploymentType.CONTRACT
    assert "reports from tickets with acceptance criteria" in job.text
    assert "<" not in job.text
    assert job.organization == "Acme Analytics"
    assert job.posted_at is not None and job.posted_at.year == 2026


async def test_greenhouse_skips_a_failing_board() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if "missing" in request.url.path:
            return httpx.Response(404)
        return httpx.Response(200, json=fixture("greenhouse_jobs.json"))

    async with mock_client(handler) as client:
        items = await collect(GreenhouseSource(client, ["missing", "acme"]))
    assert len(items) == 1


async def test_lever() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "api.lever.co"
        assert request.url.params["mode"] == "json"
        return httpx.Response(200, json=fixture("lever_postings.json"))

    async with mock_client(handler) as client:
        [job] = await collect(LeverSource(client, ["globex"]))
    assert job.external_id == "globex:a1b2c3"
    assert job.employment_type is EmploymentType.W2
    assert "Escribir pruebas automatizadas" in job.text
    assert job.location == "Madrid"


async def test_ashby_skips_unlisted_jobs() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/posting-api/job-board/initech"
        return httpx.Response(200, json=fixture("ashby_board.json"))

    async with mock_client(handler) as client:
        items = await collect(AshbySource(client, ["initech"]))
    assert [i.external_id for i in items] == ["initech:job-1"]
    assert items[0].employment_type is EmploymentType.CONTRACT


async def test_sam_api_paginates_by_page_index() -> None:
    offsets: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        params = request.url.params
        assert params["postedFrom"] == "12/07/2026"
        assert params["postedTo"] == "12/09/2026"
        assert params["api_key"] == "k"
        offsets.append(params["offset"])
        page = "sam_search_page0.json" if params["offset"] == "0" else "sam_search_page1.json"
        return httpx.Response(200, json=fixture(page))

    async with mock_client(handler) as client:
        source = SamGovApiSource(
            client,
            api_key=SecretStr("k"),
            posted_from=date(2026, 12, 7),
            posted_to=date(2026, 12, 9),
            page_size=2,
            max_requests=5,
        )
        items = await collect(source)
    assert offsets == ["0", "1"]
    assert [i.external_id for i in items] == ["abc123", "def456", "ghi789"]
    first = items[0]
    assert first.employment_type is EmploymentType.GOVCON
    assert first.naics == "541511"
    assert first.set_aside == "SBA"
    assert first.location == "Arlington, VA, USA"
    assert first.deadline is not None and first.deadline.day == 30
    assert "W912-26-Q-0001" in first.text
    # resourceLinks: listed, null (none) and absent (unknown).
    assert first.attachment_links == [
        "https://sam.gov/api/prod/opps/v3/opportunities/resources/files/f1/download?api_key=null&token="
    ]
    assert items[1].attachment_links == []
    assert items[2].attachment_links is None
    # The description is a link that was not fetched: recorded, so the gate holds it.
    assert any("description not retrieved" in i for i in first.document_issues)
    assert items[2].document_issues == []  # empty description, nothing to fetch


async def test_sam_api_respects_request_budget() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(200, json=fixture("sam_search_page0.json"))

    async with mock_client(handler) as client:
        source = SamGovApiSource(
            client,
            api_key=SecretStr("k"),
            posted_from=date(2026, 12, 7),
            posted_to=date(2026, 12, 9),
            page_size=2,
            max_requests=1,
            fetch_descriptions=True,  # would cost more requests; budget forbids them
        )
        items = await collect(source)
    assert calls == 1
    assert len(items) == 2
    assert all(
        "description not retrieved: SAM.gov request budget used up" in i.document_issues
        for i in items
    )


async def test_sam_api_fetches_descriptions_within_budget() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("noticedesc"):
            return httpx.Response(200, json={"description": "<p>Clean the data.</p>"})
        return httpx.Response(200, json=fixture("sam_search_page1.json") | {"totalRecords": 1})

    async with mock_client(handler) as client:
        source = SamGovApiSource(
            client,
            api_key=SecretStr("k"),
            posted_from=date(2026, 12, 7),
            posted_to=date(2026, 12, 9),
            max_requests=3,
            fetch_descriptions=True,
        )
        items = await collect(source)
    assert len(items) == 1
    assert source.budget.used == 1  # empty description field: no extra request


def test_sam_api_rejects_window_over_a_year() -> None:
    with pytest.raises(ValueError, match="one year"):
        SamGovApiSource(
            httpx.AsyncClient(),
            api_key=SecretStr("k"),
            posted_from=date(2025, 1, 1),
            posted_to=date(2026, 12, 9),
        )


async def test_sam_csv_from_file_filters_rows() -> None:
    source = SamGovCsvSource(
        FIXTURES / "sam_opportunities.csv", posted_since=date(2026, 12, 1), encoding="utf-8"
    )
    [item] = await collect(source)
    assert item.key == ("sam_gov", "n-001")
    assert item.set_aside == "SBA"
    assert "acceptance criteria" in item.text
    assert item.location == "Washington, DC"
    assert item.posted_at is not None and item.posted_at.day == 5


async def test_sam_csv_from_url() -> None:
    body = (FIXTURES / "sam_opportunities.csv").read_bytes()

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=body)

    async with mock_client(handler) as client:
        source = SamGovCsvSource(
            "https://falextracts.example.gov/ContractOpportunitiesFullCSV.csv",
            client=client,
            active_only=False,
        )
        items = await collect(source)
    assert [i.external_id for i in items] == ["n-001", "n-002", "n-003"]


async def test_usajobs_sends_key_headers() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["Authorization-Key"] == "uj-key"
        assert request.headers["User-Agent"] == "me@example.com"
        assert request.url.params["Keyword"] == "data"
        return httpx.Response(200, json=fixture("usajobs_search.json"))

    async with mock_client(handler) as client:
        source = UsaJobsSource(
            client, api_key=SecretStr("uj-key"), user_agent="me@example.com", keywords=["data"]
        )
        [job] = await collect(source)
    assert job.external_id == "800001"
    assert job.employment_type is EmploymentType.W2
    assert "Clean data" in job.text
    assert job.deadline is not None and job.deadline.day == 15


async def test_adzuna() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/api/jobs/us/search/1"
        assert request.url.params["app_id"] == "id"
        return httpx.Response(200, json=fixture("adzuna_search.json"))

    async with mock_client(handler) as client:
        source = AdzunaSource(client, app_id="id", app_key=SecretStr("key"), keywords=["data"])
        [job] = await collect(source)
    assert job.title == "Data Entry Contractor"
    assert job.employment_type is EmploymentType.CONTRACT
    assert job.external_id == "us:5550001"


@pytest.mark.parametrize(
    ("payload", "active", "excluded"),
    [
        (
            {
                "entityData": [
                    {
                        "entityRegistration": {
                            "registrationStatus": "Active",
                            "exclusionStatusFlag": "N",
                        }
                    }
                ]
            },
            True,
            False,
        ),
        (
            {
                "entityData": [
                    {
                        "entityRegistration": {
                            "registrationStatus": "Active",
                            "exclusionStatusFlag": "D",
                        }
                    }
                ]
            },
            True,
            True,
        ),
        (
            # v3 returns Y (debarred) or N (https://open.gsa.gov/api/entity-api/).
            {
                "entityData": [
                    {
                        "entityRegistration": {
                            "registrationStatus": "Active",
                            "exclusionStatusFlag": "Y",
                        }
                    }
                ]
            },
            True,
            True,
        ),
        (
            {"entityData": [{"entityRegistration": {"registrationStatus": "Active"}}]},
            True,
            True,
        ),
        ({"totalRecords": 0, "entityData": []}, False, False),
    ],
)
async def test_sam_entity_lookup(payload: dict[str, Any], active: bool, excluded: bool) -> None:
    from chimera.acquisition.exclusions import SamEntityLookup

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.params["ueiSAM"] == "ABCDEF123456"
        return httpx.Response(200, json=payload)

    async with mock_client(handler) as client:
        lookup = SamEntityLookup(client, api_key=SecretStr("k"))
        status = await lookup.status("ABCDEF123456", today=date(2026, 12, 9))
    assert status is not None
    assert status.registration_active is active
    assert status.active_exclusion is excluded


async def test_sam_entity_lookup_failure_or_no_budget_is_unknown() -> None:
    from chimera.acquisition.exclusions import SamEntityLookup
    from chimera.acquisition.sources.sam_gov import RequestBudget

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500)

    async with mock_client(handler) as client:
        failing = SamEntityLookup(client, api_key=SecretStr("k"))
        assert await failing.status("ABCDEF123456", today=date(2026, 12, 9)) is None
        broke = SamEntityLookup(client, api_key=SecretStr("k"), budget=RequestBudget(0))
        assert await broke.status("ABCDEF123456", today=date(2026, 12, 9)) is None


def test_build_sources_uses_only_configured_sources() -> None:
    settings = AcquisitionSettings(
        _env_file=None,  # type: ignore[call-arg]
        greenhouse_boards=["acme"],
        ashby_boards=[],
        adzuna_app_id="id",
        adzuna_app_key=SecretStr("key"),
    )
    names = [s.name for s in build_sources(settings, httpx.AsyncClient(), today=date(2026, 12, 9))]
    assert names == ["greenhouse", "adzuna"]
