"""Module 6b settings, read from ``CHIMERA_TREASURY_*`` environment variables or ``.env``.

Bank tokens are never settings: each :class:`~chimera.db.models.BankAccount`
names the environment variable that holds its entity's own token.
"""

from __future__ import annotations

from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class TreasurySettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="CHIMERA_TREASURY_", env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    mercury_base_url: str = "https://api.mercury.com/api/v1"
    http_timeout_s: float = Field(default=30.0, gt=0)
    payee_cooling_off_days: int = Field(
        default=3,
        ge=0,
        description="No payment to a payee until this long after it first appeared or its "
        "bank details last changed.",
    )
    poll_lookback_days: int = Field(default=7, ge=1, le=90)


@lru_cache(maxsize=1)
def get_treasury_settings() -> TreasurySettings:
    return TreasurySettings()
