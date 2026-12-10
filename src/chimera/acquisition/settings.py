"""Module 1 settings.

Read from the same ``CHIMERA_*`` environment variables and ``.env`` file as
:class:`chimera.core.config.Settings`. List-valued settings take JSON in the
environment, e.g. ``CHIMERA_GREENHOUSE_BOARDS='["acme", "globex"]'``.
"""

from __future__ import annotations

import uuid
from functools import lru_cache

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class FitWeights(BaseSettings):
    """Weights and adjustments of the fit score. Refit these from logged outcomes."""

    model_config = SettingsConfigDict(
        env_prefix="CHIMERA_FIT_", env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    automatability: float = Field(default=0.40, ge=0)
    workflow_compatibility: float = Field(default=0.25, ge=0)
    financial_upside: float = Field(default=0.15, ge=0)
    exclusivity: float = Field(
        default=0.20, ge=0, description="Weight of (100 - exclusivity_conflict_risk)."
    )
    long_horizon_penalty: float = Field(default=8.0, ge=0, description="Points per signal.")
    long_horizon_penalty_cap: float = Field(default=30.0, ge=0)
    acceptance_criteria_bonus: float = Field(default=5.0, ge=0)
    overlap_free_hours: float = Field(
        default=2.0, ge=0, description="Daily overlap hours that cost nothing."
    )
    overlap_penalty_per_hour: float = Field(default=6.0, ge=0)


class AcquisitionSettings(BaseSettings):
    """Sourcing, gate and scoring configuration for Module 1."""

    model_config = SettingsConfigDict(
        env_prefix="CHIMERA_", env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    # --- SAM.gov -------------------------------------------------------------
    sam_gov_api_key: SecretStr | None = None
    sam_gov_base_url: str = "https://api.sam.gov/opportunities/v2/search"
    sam_gov_max_requests_per_run: int = Field(
        default=3,
        ge=0,
        description="Request budget per run. A non-federal key without a SAM role gets "
        "10 requests a day, shared with the entity lookup.",
    )
    sam_gov_page_size: int = Field(default=1000, ge=1, le=1000)
    sam_gov_lookback_days: int = Field(default=2, ge=1, le=365)
    sam_gov_fetch_descriptions: bool = Field(
        default=False, description="Fetch each notice's description (one request each)."
    )
    sam_gov_bulk_csv_url: str | None = Field(
        default=None, description="SAM Data Services Contract Opportunities CSV URL."
    )
    sam_entity_api_url: str = "https://api.sam.gov/entity-information/v3/entities"

    # --- SAM.gov attachments (downloaded by the pipeline, never at API request time) --
    sam_gov_attachment_max_bytes: int = Field(
        default=25 * 1024 * 1024, gt=0, description="Larger attachments are not downloaded."
    )
    sam_gov_attachment_timeout_s: float = Field(
        default=60.0, gt=0, description="Wall-clock limit for one attachment download."
    )
    sam_gov_attachment_max_per_notice: int = Field(default=15, ge=0)
    sam_gov_attachment_max_downloads_per_run: int = Field(
        default=25,
        ge=0,
        description="Downloads per run across all notices. They may count against the SAM "
        "API key's daily quota.",
    )
    sam_gov_attachment_max_pdf_pages: int = Field(default=500, gt=0)
    sam_gov_attachment_max_text_chars: int = Field(
        default=2_000_000, gt=0, description="An attachment with more text is not scanned."
    )
    sam_gov_attachment_store_chars: int = Field(
        default=50_000,
        ge=0,
        description="Characters of each attachment's text kept in the opportunity's raw JSON.",
    )
    govcon_llm_max_chars: int = Field(
        default=400_000,
        gt=0,
        description="Longest solicitation text sent for requirement extraction; a longer one "
        "is cut and held for manual review.",
    )
    sba_size_table_max_age_days: int = Field(
        default=180,
        ge=0,
        description="Hold small-business set-asides for review when the packaged SBA size "
        "standards table was last confirmed current longer ago than this.",
    )

    # --- ATS public job boards ----------------------------------------------
    greenhouse_boards: list[str] = Field(default_factory=list)
    lever_companies: list[str] = Field(default_factory=list)
    ashby_boards: list[str] = Field(default_factory=list)

    # --- Aggregators -----------------------------------------------------------
    usajobs_api_key: SecretStr | None = None
    usajobs_user_agent: str | None = Field(
        default=None, description="Email address the USAJOBS key was issued to."
    )
    usajobs_keywords: list[str] = Field(default_factory=list)
    usajobs_max_pages: int = Field(default=1, ge=1)
    adzuna_app_id: str | None = None
    adzuna_app_key: SecretStr | None = None
    adzuna_country: str = "us"
    adzuna_keywords: list[str] = Field(default_factory=list)
    adzuna_max_pages: int = Field(default=1, ge=1)

    # --- Pipeline -------------------------------------------------------------
    http_timeout_s: float = Field(default=30.0, gt=0)
    translate_non_english: bool = True
    fit_score_threshold: float = Field(default=70.0, ge=0, le=100)
    llc_profile_id: uuid.UUID | None = Field(
        default=None, description="LLC compliance profile used for the GovCon gate."
    )
    exclusion_check_max_age_days: int = Field(default=30, ge=0)


@lru_cache(maxsize=1)
def get_acquisition_settings() -> AcquisitionSettings:
    return AcquisitionSettings()


@lru_cache(maxsize=1)
def get_fit_weights() -> FitWeights:
    return FitWeights()
