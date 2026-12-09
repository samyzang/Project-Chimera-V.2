"""Logging setup shared by the API, workers and CLI."""

from __future__ import annotations

import logging

from chimera.core.config import get_settings


def configure_logging() -> None:
    """Configure root logging once, at the level set by ``CHIMERA_LOG_LEVEL``."""
    logging.basicConfig(
        level=get_settings().log_level.upper(),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
