"""Opportunity source adapters, all behind :class:`OpportunitySource`."""

from __future__ import annotations

from datetime import date, timedelta

import httpx

from chimera.acquisition.settings import AcquisitionSettings
from chimera.acquisition.sources.aggregators import AdzunaSource, UsaJobsSource
from chimera.acquisition.sources.ats import AshbySource, GreenhouseSource, LeverSource
from chimera.acquisition.sources.base import (
    LINK_OUT_ONLY,
    Attachment,
    OpportunitySource,
    RawOpportunity,
    SourcePolicyError,
    ensure_fetch_allowed,
    is_link_out_only,
)
from chimera.acquisition.sources.sam_gov import SamGovApiSource, SamGovCsvSource

__all__ = [
    "LINK_OUT_ONLY",
    "AdzunaSource",
    "AshbySource",
    "Attachment",
    "GreenhouseSource",
    "LeverSource",
    "OpportunitySource",
    "RawOpportunity",
    "SamGovApiSource",
    "SamGovCsvSource",
    "SourcePolicyError",
    "UsaJobsSource",
    "build_sources",
    "ensure_fetch_allowed",
    "is_link_out_only",
]


def build_sources(
    settings: AcquisitionSettings, client: httpx.AsyncClient, *, today: date
) -> list[OpportunitySource]:
    """Every source that is configured in settings (a missing key skips that source)."""
    sources: list[OpportunitySource] = []
    if settings.sam_gov_api_key and settings.sam_gov_max_requests_per_run > 0:
        sources.append(
            SamGovApiSource(
                client,
                api_key=settings.sam_gov_api_key,
                base_url=settings.sam_gov_base_url,
                posted_from=today - timedelta(days=settings.sam_gov_lookback_days),
                posted_to=today,
                page_size=settings.sam_gov_page_size,
                max_requests=settings.sam_gov_max_requests_per_run,
                fetch_descriptions=settings.sam_gov_fetch_descriptions,
            )
        )
    if settings.greenhouse_boards:
        sources.append(GreenhouseSource(client, settings.greenhouse_boards))
    if settings.lever_companies:
        sources.append(LeverSource(client, settings.lever_companies))
    if settings.ashby_boards:
        sources.append(AshbySource(client, settings.ashby_boards))
    if settings.usajobs_api_key and settings.usajobs_user_agent:
        sources.append(
            UsaJobsSource(
                client,
                api_key=settings.usajobs_api_key,
                user_agent=settings.usajobs_user_agent,
                keywords=settings.usajobs_keywords,
                max_pages=settings.usajobs_max_pages,
            )
        )
    if settings.adzuna_app_id and settings.adzuna_app_key:
        sources.append(
            AdzunaSource(
                client,
                app_id=settings.adzuna_app_id,
                app_key=settings.adzuna_app_key,
                country=settings.adzuna_country,
                keywords=settings.adzuna_keywords,
                max_pages=settings.adzuna_max_pages,
            )
        )
    return sources
