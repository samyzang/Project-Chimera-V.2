"""Application settings.

All configuration comes from environment variables or a local ``.env`` file via
pydantic-settings. Secrets are typed as :class:`~pydantic.SecretStr` so they are
never echoed in logs or ``repr`` output. Nothing in this module may hold a
hard-coded credential.
"""

from __future__ import annotations

from enum import StrEnum
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from chimera.core.policy import LLMRoute

PROJECT_ROOT = Path(__file__).resolve().parents[3]


class Environment(StrEnum):
    """Deployment environment."""

    DEVELOPMENT = "development"
    TEST = "test"
    PRODUCTION = "production"


class Settings(BaseSettings):
    """Typed, validated runtime configuration for every Chimera service."""

    model_config = SettingsConfigDict(
        env_prefix="CHIMERA_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # --- Runtime -----------------------------------------------------------
    environment: Environment = Environment.DEVELOPMENT
    log_level: str = "INFO"
    api_host: str = "127.0.0.1"
    api_port: int = 8000
    api_token: SecretStr | None = Field(
        default=None,
        description="Bearer token for every API call except /health. Required in production "
        "and whenever the API listens on anything but loopback.",
    )

    # --- Storage -----------------------------------------------------------
    database_url: str = Field(
        default="postgresql+asyncpg://chimera:chimera@localhost:5432/chimera",
        description="SQLAlchemy async URL. Must use the asyncpg driver.",
    )
    redis_url: str = "redis://localhost:6379/0"
    beat_schedule_path: str = Field(
        default="celerybeat-schedule",
        description="Where the beat scheduler keeps its last-run times; must be writable.",
    )

    # --- LLM ---------------------------------------------------------------
    anthropic_api_key: SecretStr | None = None
    llm_model: str = "claude-opus-5-5"
    llm_effort: Literal["low", "medium", "high", "xhigh", "max"] = "high"
    llm_max_tokens: int = 16000
    llm_refusal_fallbacks: bool = Field(
        default=True,
        description="Use server-side fallbacks so a policy decline is retried on another model.",
    )

    # --- Agentic infrastructure ------------------------------------------
    hindsight_enabled: bool = Field(
        default=True,
        description="Off: swarms run without long-term memory (no recall, no lesson promotion).",
    )
    hindsight_base_url: str = "http://localhost:8888"
    hindsight_api_key: SecretStr | None = None
    hindsight_llm_route: LLMRoute = Field(
        default=LLMRoute.COMMERCIAL,
        description="Where the Hindsight server's own LLM runs (it extracts facts on retain). "
        "Must match HINDSIGHT_API_LLM_PROVIDER; set LOCAL or GOV_CLOUD to retain CUI.",
    )
    hindsight_tool_name: str = "hindsight"

    # --- Sourcing (Module 1) -----------------------------------------------
    sam_gov_api_key: SecretStr | None = None
    sam_gov_base_url: str = "https://api.sam.gov/opportunities/v2/search"
    # Source lists, budgets and fit weights: chimera.acquisition.settings.

    # --- Applications (Module 2) ------------------------------------------
    vault_path: Path = Field(
        default=PROJECT_ROOT / "vault" / "professional_history.json",
        description="Local JSON vault with the user's verified professional history.",
    )
    form_fill_min_delay_s: float = Field(default=0.4, ge=0)
    form_fill_max_delay_s: float = Field(default=1.2, ge=0)

    # --- Execution environment (Module 4) ---------------------------------
    workspace_image: str = "python:3.12-slim"
    workspace_root: Path = PROJECT_ROOT / "workspaces"
    # Review gate, workspace limits and compliance inputs: chimera.execution_env.settings.

    # --- Paths ---------------------------------------------------------------
    prompts_dir: Path = PROJECT_ROOT / "prompts"
    ui_dist_dir: Path = Field(
        default=PROJECT_ROOT / "frontend" / "dist",
        description="Built dashboard (npm run build). Served at /ui when it holds index.html.",
    )

    @field_validator("database_url")
    @classmethod
    def _require_asyncpg(cls, value: str) -> str:
        if not value.startswith("postgresql+asyncpg://"):
            raise ValueError("database_url must use the 'postgresql+asyncpg://' driver")
        return value

    @property
    def sync_database_url(self) -> str:
        """The same database, through the synchronous psycopg driver (Alembic, Celery)."""
        return self.database_url.replace("postgresql+asyncpg://", "postgresql+psycopg://", 1)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return the process-wide settings instance (cached)."""
    return Settings()
