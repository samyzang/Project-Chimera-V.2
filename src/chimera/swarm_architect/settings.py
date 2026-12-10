"""Module 3 settings (``CHIMERA_SWARM_*``), kept apart from the core settings."""

from __future__ import annotations

from functools import lru_cache

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class SwarmSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="CHIMERA_", env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    swarm_checkpoint_key: SecretStr | None = Field(
        default=None,
        description="Base64 AES key (16, 24 or 32 bytes). When set, LangGraph checkpoints "
        "(which hold client email and Slack content) are encrypted at rest with AES-GCM.",
    )
    swarm_recursion_limit: int = Field(default=100, ge=10, le=1000)
    swarm_free_form_max_nodes: int = Field(default=12, ge=2, le=40)
    swarm_free_form_max_agents: int = Field(default=6, ge=1, le=20)


@lru_cache(maxsize=1)
def get_swarm_settings() -> SwarmSettings:
    return SwarmSettings()
