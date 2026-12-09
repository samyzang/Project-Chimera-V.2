"""SAM registration and exclusion lookup for the LLC's own UEI.

The result feeds :attr:`ComplianceCredentials.sam_status`. Any failure returns
``None``, which the gate treats as unverified (fail closed).
"""

from __future__ import annotations

import logging
from datetime import date
from typing import Protocol

import httpx
from pydantic import SecretStr

from chimera.acquisition.compliance import SamEntityStatus
from chimera.acquisition.sources.base import get_json
from chimera.acquisition.sources.sam_gov import RequestBudget
from chimera.core.errors import ExternalToolError

logger = logging.getLogger(__name__)


class ExclusionLookup(Protocol):
    """Looks up whether a UEI is actively registered and free of exclusions."""

    async def status(self, uei: str, *, today: date) -> SamEntityStatus | None: ...


class SamEntityLookup:
    """SAM.gov Entity Management API (public data). Costs one request of the quota."""

    def __init__(
        self,
        client: httpx.AsyncClient,
        *,
        api_key: SecretStr,
        base_url: str = "https://api.sam.gov/entity-information/v3/entities",
        budget: RequestBudget | None = None,
    ) -> None:
        self._client = client
        self._key = api_key
        self._url = base_url
        self._budget = budget

    async def status(self, uei: str, *, today: date) -> SamEntityStatus | None:
        if self._budget is not None and not self._budget.take():
            logger.warning("no SAM request budget left for the entity lookup")
            return None
        params = {
            "api_key": self._key.get_secret_value(),
            "ueiSAM": uei,
            "includeSections": "entityRegistration",
        }
        try:
            data = await get_json(self._client, self._url, params=params)
        except ExternalToolError as exc:
            logger.warning("SAM entity lookup failed: %s", exc)
            return None
        entities = data.get("entityData") or []
        if not entities:
            return SamEntityStatus(
                registration_active=False, active_exclusion=False, checked_on=today, source="sam"
            )
        registration = entities[0].get("entityRegistration") or {}
        flag = str(registration.get("exclusionStatusFlag") or "").upper()
        return SamEntityStatus(
            registration_active=str(registration.get("registrationStatus", "")).lower() == "active",
            active_exclusion=flag != "N",  # anything but an explicit "N" fails closed
            checked_on=today,
            source="sam",
        )
