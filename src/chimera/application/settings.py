"""Module 2 settings not yet in :mod:`chimera.core.config`.

Read from the same ``CHIMERA_``-prefixed environment and ``.env`` file. These
move into the core ``Settings`` class once that file is opened for changes.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from chimera.core.config import PROJECT_ROOT
from chimera.core.enums import AIUsePolicy


class ApplicationSettings(BaseSettings):
    """Settings for drafting, form filling and GovCon quoting."""

    model_config = SettingsConfigDict(
        env_prefix="CHIMERA_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    govcon_ai_use_policy: AIUsePolicy = Field(
        default=AIUsePolicy.UNKNOWN,
        description="AI-use policy for GovCon text before a workload exists. UNKNOWN refuses "
        "every model call on solicitation, quote and capability-statement text.",
    )
    govcon_approved_ai_tools: list[str] = Field(default_factory=list)
    govcon_allow_cloud_llm: bool = Field(
        default=False,
        description="Whether FCI from solicitations may go to a commercial cloud LLM.",
    )
    application_output_dir: Path = Field(
        default=PROJECT_ROOT / "workspaces" / "applications",
        description="Where rendered resumes, cover letters and quotes are written.",
    )


@lru_cache(maxsize=1)
def get_application_settings() -> ApplicationSettings:
    return ApplicationSettings()
