"""Module 6a settings, read from ``CHIMERA_ENTITIES_*`` environment variables or ``.env``.

The owner's contact fields fill filing packets; they are personal data, not
secrets, and never include an SSN or ITIN (the human gives those to the IRS or
the provider directly). Provider keys are :class:`~pydantic.SecretStr`.
"""

from __future__ import annotations

from decimal import Decimal
from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class EntitiesSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="CHIMERA_ENTITIES_", env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    # --- Planner -------------------------------------------------------------
    home_state: str | None = Field(
        default=None,
        pattern=r"^[A-Z]{2}$",
        description="Where the user lives and works; the default formation state.",
    )
    sam_lead_time_days: int = Field(
        default=30,
        ge=0,
        description="Days a new entity needs for SAM registration (UEI, CAGE, notarized letter).",
    )
    formation_timeline_days: int = Field(default=10, ge=0)
    max_new_entities_per_month: int = Field(default=1, ge=0)
    registered_agent_annual_cost: Decimal = Field(
        default=Decimal("149"), ge=0, description="FileForms/CorpNet list price per state."
    )

    # --- Affiliation register (aggregate size) ------------------------------
    size_max_age_days: int = Field(
        default=365, ge=1, description="Size figures older than this make aggregate_size fail."
    )
    register_review_max_age_days: int = Field(
        default=90, ge=1, description="The register must be reviewed at least this often."
    )

    # --- Compliance calendar ------------------------------------------------
    deadline_notice_days: int = Field(
        default=30, ge=0, description="Open the filing action this many days before it is due."
    )

    # --- Formation provider ---------------------------------------------------
    formation_provider: Literal["manual", "corpnet"] = "manual"
    corpnet_api_key: SecretStr | None = None
    corpnet_base_url: str = "https://api.corpnet.com/api"
    corpnet_api_user_pid: str | None = Field(
        default=None, description="Partner id CorpNet issues at onboarding."
    )
    corpnet_package_id: str | None = Field(
        default=None, description="packageId from GET /business-formation-v2/package."
    )
    corpnet_product_ids: list[str] = Field(default_factory=list)
    corpnet_order_total_price: str | None = Field(
        default=None, description="The package price you accepted, as CorpNet expects it."
    )
    corpnet_use_corpnet_agent: bool = True
    http_timeout_s: float = Field(default=30.0, gt=0)

    # --- Filing packet contact (personal data, not secrets; never an SSN) ---
    owner_first_name: str | None = None
    owner_last_name: str | None = None
    owner_email: str | None = None
    owner_phone: str | None = Field(default=None, description="XXX-XXX-XXXX")
    business_address_line1: str | None = None
    business_address_line2: str | None = None
    business_address_city: str | None = None
    business_address_state: str | None = None
    business_address_zip: str | None = None
    business_category: str = "Professional services"


@lru_cache(maxsize=1)
def get_entities_settings() -> EntitiesSettings:
    return EntitiesSettings()
