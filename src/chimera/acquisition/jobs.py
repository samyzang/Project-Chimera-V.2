"""Celery jobs for Module 1 (queue ``acquisition``)."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from datetime import UTC, date, datetime
from typing import Any

import httpx
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from chimera.acquisition.attachments import AttachmentFetcher, AttachmentLimits
from chimera.acquisition.compliance import ComplianceCredentials, load_credentials
from chimera.acquisition.exclusions import ExclusionLookup, SamEntityLookup
from chimera.acquisition.language import GoogleTranslatorAdapter
from chimera.acquisition.pipeline import AcquisitionPipeline
from chimera.acquisition.settings import AcquisitionSettings, get_acquisition_settings
from chimera.acquisition.sources import OpportunitySource, SamGovApiSource, SamGovCsvSource
from chimera.acquisition.sources import build_sources as build_configured_sources
from chimera.acquisition.sources.sam_gov import RequestBudget
from chimera.core.config import get_settings
from chimera.core.errors import ComplianceViolationError
from chimera.core.llm import AnthropicLLM
from chimera.workers.celery_app import celery_app

logger = logging.getLogger(__name__)

_USER_AGENT = "chimera-sourcing/0.1"


async def _run(
    acq: AcquisitionSettings,
    build: Callable[[httpx.AsyncClient], list[OpportunitySource]],
    *,
    today: date,
    rescore: bool = False,
) -> dict[str, Any]:
    settings = get_settings()
    engine = create_async_engine(settings.database_url, poolclass=NullPool)
    try:
        async with httpx.AsyncClient(
            timeout=acq.http_timeout_s, headers={"User-Agent": _USER_AGENT}
        ) as client:
            sources: list[OpportunitySource] = build(client)
            async with async_sessionmaker(engine, expire_on_commit=False)() as session:
                credentials: ComplianceCredentials | None = None
                if acq.llc_profile_id is not None:
                    try:
                        credentials = await load_credentials(session, acq.llc_profile_id)
                    except ComplianceViolationError as exc:
                        logger.warning("GovCon gate will fail closed: %s", exc)
                lookup: ExclusionLookup | None = None
                if acq.sam_gov_api_key is not None:
                    sam = next((s for s in sources if isinstance(s, SamGovApiSource)), None)
                    lookup = SamEntityLookup(
                        client,
                        api_key=acq.sam_gov_api_key,
                        base_url=acq.sam_entity_api_url,
                        budget=sam.budget if sam else None,
                    )
                # Attachments are downloaded here, in the worker, never at API request time.
                fetcher = AttachmentFetcher(
                    client,
                    api_key=acq.sam_gov_api_key,
                    limits=AttachmentLimits.from_settings(acq),
                    budget=RequestBudget(acq.sam_gov_attachment_max_downloads_per_run),
                )
                pipeline = AcquisitionPipeline(
                    session=session,
                    llm=AnthropicLLM(settings),
                    translator=GoogleTranslatorAdapter(),
                    settings=acq,
                    today=today,
                    credentials=credentials,
                    exclusion_lookup=lookup,
                    rescore=rescore,
                    attachment_fetcher=fetcher,
                )
                result = await pipeline.run(sources)
    finally:
        await engine.dispose()
    return result.model_dump()


@celery_app.task(name="chimera.acquisition.run_sourcing")  # type: ignore[untyped-decorator]
def run_sourcing_job(rescore: bool = False) -> dict[str, Any]:
    """Pull every configured source (SAM API within its budget, ATS boards, aggregators)."""
    acq = get_acquisition_settings()
    today = datetime.now(UTC).date()
    return asyncio.run(
        _run(
            acq,
            lambda client: build_configured_sources(acq, client, today=today),
            today=today,
            rescore=rescore,
        )
    )


@celery_app.task(name="chimera.acquisition.import_sam_csv")  # type: ignore[untyped-decorator]
def import_sam_csv_job(
    location: str | None = None, posted_since: str | None = None
) -> dict[str, Any]:
    """Ingest SAM's Contract Opportunities bulk CSV (does not use the API quota).

    Args:
        location: File path or URL; defaults to ``CHIMERA_SAM_GOV_BULK_CSV_URL``.
        posted_since: ISO date; older notices are skipped.
    """
    acq = get_acquisition_settings()
    target = location or acq.sam_gov_bulk_csv_url
    if not target:
        raise ValueError("no CSV location given and CHIMERA_SAM_GOV_BULK_CSV_URL is not set")
    since = date.fromisoformat(posted_since) if posted_since else None
    today = datetime.now(UTC).date()
    return asyncio.run(
        _run(
            acq,
            lambda client: [SamGovCsvSource(target, client=client, posted_since=since)],
            today=today,
        )
    )
