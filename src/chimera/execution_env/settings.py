"""Settings owned by the execution environment (Module 4)."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

from chimera.core.config import PROJECT_ROOT


class ExecutionSettings(BaseSettings):
    """Module 4 configuration, read from ``CHIMERA_*`` environment variables or ``.env``."""

    model_config = SettingsConfigDict(
        env_prefix="CHIMERA_", env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    # --- Workspaces --------------------------------------------------------
    cui_enclave_enabled: bool = Field(
        default=False,
        description="Set only when a FedRAMP Moderate+ CUI enclave host is in place.",
    )
    enclave_runtime: str | None = Field(
        default=None, description="Container runtime for the CUI enclave, e.g. 'runsc'."
    )
    workspace_mem_limit: str = "2g"
    workspace_cpus: float = Field(default=1.0, gt=0)
    workspace_pids_limit: int = Field(default=256, gt=0)
    workspace_network: str | None = Field(
        default=None,
        description="Docker network whose egress proxy enforces the allowlist; "
        "None means no network at all.",
    )
    workspace_egress_allowlist: list[str] = Field(default_factory=list)

    # --- Interceptors ------------------------------------------------------
    interceptors_config: Path = Field(
        default=PROJECT_ROOT / "config" / "interceptors.json",
        description="JSON map of workload id -> list of source configs.",
    )
    interceptor_batch_size: int = Field(default=50, ge=1, le=500)

    # --- Review gate -------------------------------------------------------
    review_min_labels: int = Field(default=50, ge=1)
    review_max_labels: int = Field(default=2000, ge=1)
    review_target_error: float = Field(default=0.05, gt=0, lt=1)
    review_delta: float = Field(default=0.1, gt=0, lt=1)
    review_audit_rate: float = Field(default=0.05, ge=0, le=1)
    review_precedent_bonus: float = Field(default=0.05, ge=0, le=1)
    review_calibration_epoch: str = Field(
        default="1",
        description="Bump when the model, prompt or memory changes; older labels stop counting.",
    )
    material_edit_min_similarity: float = Field(
        default=0.9,
        gt=0,
        le=1,
        description="An edit whose normalised similarity to the draft is below this is material.",
    )

    # --- Approvals ---------------------------------------------------------
    approval_ttl_hours: float = Field(default=48.0, gt=0)
    clarification_max_rounds: int = Field(
        default=3,
        ge=1,
        le=10,
        description="Most times one inbound item is re-run after a clarification answer.",
    )

    # --- Corroborated lessons ---------------------------------------------
    lesson_min_corroborations: int = Field(
        default=3,
        ge=2,
        description="Independent corrections (from distinct tasks) that must agree before a "
        "lesson is retained in memory. Never 1: a single edit is never a lesson.",
    )
    lesson_max_chars: int = Field(
        default=500,
        ge=20,
        le=5000,
        description="Longer changes are task-specific rewrites, not reusable lessons.",
    )

    # --- Swarm tool runners (read-only) ------------------------------------
    tool_runners_config: Path = Field(
        default=PROJECT_ROOT / "config" / "tool_runners.json",
        description="JSON map of workload id -> test command and Jira projects for the "
        "read-only swarm tools.",
    )
    tool_read_max_bytes: int = Field(default=65_536, ge=1024, le=10_485_760)
    tool_list_max_entries: int = Field(default=200, ge=1, le=5000)
    tool_output_max_chars: int = Field(default=20_000, ge=1000, le=1_000_000)
    test_timeout_s: float = Field(default=600.0, gt=0, le=3600)
    web_search_url: str = "https://api.search.brave.com/res/v1/web/search"
    web_search_api_key: SecretStr | None = None
    web_search_key_header: str = Field(default="X-Subscription-Token", min_length=1)
    web_search_max_results: int = Field(default=5, ge=1, le=20)
    web_search_timeout_s: float = Field(default=15.0, gt=0, le=120)
    jira_read_max_comments: int = Field(default=10, ge=0, le=100)

    # --- Presence and disclosure ------------------------------------------
    presence_idle_minutes: float = Field(default=10.0, gt=0)
    presence_max_clock_skew_s: float = Field(default=120.0, ge=0)
    ai_disclosure_label: str = "-- Drafted with AI assistance; reviewed and sent by me."
    ai_disclosure_always: bool = False

    # --- Compliance panel --------------------------------------------------
    subcontracting_file: Path | None = Field(
        default=None,
        description="JSON map of workload id -> {'paid_total': n, 'paid_to_others': n}.",
    )
    sam_expiry_alert_days: int = Field(default=60, ge=0)
    eu_reference_weeks: int = Field(default=17, ge=1)


@lru_cache(maxsize=1)
def get_execution_settings() -> ExecutionSettings:
    """Process-wide Module 4 settings (cached)."""
    return ExecutionSettings()
