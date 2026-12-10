"""Module 7 settings, read from ``CHIMERA_ADVISOR_*`` environment variables or ``.env``.

The advisor is off until ``CHIMERA_ADVISOR_ENABLED=true``: turn it on once an
Anthropic credential is configured. Every cap here is hard: a research run that
reaches one stops and records why. The GitHub token is optional and must be a
read-only token; Chimera only ever sends GET requests with it.
"""

from __future__ import annotations

import re
from decimal import Decimal
from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_DOMAIN = re.compile(r"^(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}(?:/[^\s]*)?$")

# Job boards Chimera never fetches (CLAUDE.md); research agents stay off them too.
DEFAULT_BLOCKED_DOMAINS = ["linkedin.com", "indeed.com", "wellfound.com"]


class AdvisorSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="CHIMERA_ADVISOR_", env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    enabled: bool = Field(
        default=False,
        description="Master switch for research runs and the advisor chat. Off until an "
        "Anthropic credential is configured.",
    )

    # --- Research agents -----------------------------------------------------
    agent_model: str = "claude-sonnet-5-5"
    agent_effort: Literal["low", "medium", "high", "xhigh", "max"] = "medium"
    agent_max_tokens_per_request: int = Field(default=16000, ge=1024, le=64000)
    agent_task_budget_tokens: int = Field(
        default=120_000,
        ge=0,
        description="Advisory token budget the model paces itself against (0 = off; the API "
        "minimum is 20000). The hard caps below still apply.",
    )
    max_turns_per_run: int = Field(default=24, ge=1, le=200)
    max_pause_resumes: int = Field(default=5, ge=0, le=50)
    web_max_uses_per_request: int = Field(default=5, ge=1, le=50)

    # --- Hard caps -------------------------------------------------------------
    max_runs_per_day: int = Field(default=6, ge=0)
    max_tool_calls_per_run: int = Field(
        default=40, ge=1, description="Web searches, web fetches and GitHub calls together."
    )
    max_tokens_per_run: int = Field(
        default=600_000,
        ge=10_000,
        description="Input (cached or not) plus output tokens across every request of a run.",
    )
    max_findings_per_run: int = Field(default=15, ge=1, le=100)
    daily_spend_ceiling_usd: Decimal = Field(
        default=Decimal("5.00"),
        ge=0,
        description="Research-run spend per UTC day, estimated from usage at the prices below.",
    )

    # --- Price table for the spend estimate (USD) -------------------------------
    price_input_per_mtok: Decimal = Field(default=Decimal("2.00"), ge=0)
    price_output_per_mtok: Decimal = Field(default=Decimal("10.00"), ge=0)
    price_cache_read_per_mtok: Decimal = Field(default=Decimal("0.10"), ge=0)
    price_cache_write_per_mtok: Decimal = Field(default=Decimal("2.50"), ge=0)
    price_web_search_per_1k: Decimal = Field(default=Decimal("10.00"), ge=0)

    # --- Web tools ------------------------------------------------------------
    search_allowed_domains: list[str] = Field(
        default_factory=list,
        description="If set, web search and fetch only reach these domains. Cannot be combined "
        "with search_blocked_domains (the API accepts one list or the other).",
    )
    search_blocked_domains: list[str] = Field(default_factory=lambda: list(DEFAULT_BLOCKED_DOMAINS))

    # --- GitHub (read only) -----------------------------------------------------
    github_api_url: str = "https://api.github.com"
    github_token: SecretStr | None = Field(
        default=None,
        description="Optional fine-grained token with read-only public access. Code search "
        "needs one; everything else works without.",
    )
    http_timeout_s: float = Field(default=30.0, gt=0)
    tool_result_max_chars: int = Field(default=12_000, ge=1000)

    # --- Proposals ---------------------------------------------------------------
    auto_promote_security_confidence: float = Field(
        default=0.8,
        ge=0,
        le=1,
        description="A SECURITY finding at or above this confidence becomes a proposal by itself.",
    )

    # --- Advisor chat --------------------------------------------------------------
    chat_context_max_chars: int = Field(default=60_000, ge=5_000)
    chat_history_messages: int = Field(default=12, ge=0, le=100)
    chat_findings_limit: int = Field(default=40, ge=0, le=500)

    @field_validator("search_allowed_domains", "search_blocked_domains")
    @classmethod
    def _domains(cls, value: list[str]) -> list[str]:
        cleaned = [d.strip().lower() for d in value if d.strip()]
        for domain in cleaned:
            if not _DOMAIN.match(domain):
                raise ValueError(f"not a plain host name: {domain!r}")
        return cleaned

    @model_validator(mode="after")
    def _one_domain_list(self) -> AdvisorSettings:
        if self.search_allowed_domains and self.search_blocked_domains:
            raise ValueError(
                "set CHIMERA_ADVISOR_SEARCH_ALLOWED_DOMAINS or CHIMERA_ADVISOR_SEARCH_BLOCKED_"
                "DOMAINS, not both (set the other to [])"
            )
        if 0 < self.agent_task_budget_tokens < 20_000:
            raise ValueError("agent_task_budget_tokens must be 0 or at least 20000")
        return self


@lru_cache(maxsize=1)
def get_advisor_settings() -> AdvisorSettings:
    return AdvisorSettings()
