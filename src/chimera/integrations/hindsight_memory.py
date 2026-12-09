"""Persistent swarm memory backed by vectorize-io/hindsight.

Each workload gets its own Hindsight memory bank (``chimera-<workload_id>``), so
memories never cross tenants. Swarms *retain* human corrections from the HITL
dashboard and *recall* them before drafting similar work, which is how a swarm
learns from review.
"""

from __future__ import annotations

import uuid
from typing import Any

from hindsight_client import Hindsight

from chimera.core.config import Settings
from chimera.core.errors import ExternalToolError

_HTTP_CONFLICT = 409


def bank_id_for(workload_id: uuid.UUID) -> str:
    """The one Hindsight bank a workload may read and write."""
    return f"chimera-{workload_id}"


class SwarmMemory:
    """Workload-scoped wrapper around the Hindsight async client."""

    def __init__(self, settings: Settings, client: Hindsight | None = None) -> None:
        key = settings.hindsight_api_key
        self._client = client or Hindsight(
            base_url=settings.hindsight_base_url,
            api_key=key.get_secret_value() if key else None,
        )

    async def ensure_bank(self, workload_id: uuid.UUID, *, mission: str) -> str:
        """Create the workload's bank if it does not exist yet. Returns the bank id."""
        bank = bank_id_for(workload_id)
        try:
            await self._client.acreate_bank(bank, name=bank, mission=mission)
        except Exception as exc:
            if getattr(exc, "status", None) != _HTTP_CONFLICT:
                raise ExternalToolError(f"hindsight: could not create bank {bank}: {exc}") from exc
        return bank

    async def record_correction(
        self,
        workload_id: uuid.UUID,
        *,
        task_id: uuid.UUID,
        draft: str,
        corrected: str,
        note: str | None = None,
    ) -> None:
        """Store how a human changed a draft so future runs can apply the lesson."""
        content = (
            f"Draft produced by the swarm:\n{draft}\n\n"
            f"Version approved by the human:\n{corrected}"
            + (f"\n\nReviewer note: {note}" if note else "")
        )
        await self._retain(
            workload_id,
            content,
            context="hitl_correction",
            document_id=f"task-{task_id}",
            tags=["hitl_correction"],
        )

    async def record_outcome(self, workload_id: uuid.UUID, *, summary: str) -> None:
        """Store the outcome of a completed swarm run."""
        await self._retain(workload_id, summary, context="swarm_run", tags=["swarm_run"])

    async def recall_guidance(
        self, workload_id: uuid.UUID, query: str, *, max_tokens: int = 2048
    ) -> list[str]:
        """Return remembered facts relevant to ``query`` for this workload only."""
        try:
            response = await self._client.arecall(
                bank_id_for(workload_id), query, max_tokens=max_tokens
            )
        except Exception as exc:
            raise ExternalToolError(f"hindsight recall failed: {exc}") from exc
        return [r.text for r in response.results]

    async def _retain(self, workload_id: uuid.UUID, content: str, **kwargs: Any) -> None:
        try:
            await self._client.aretain(bank_id_for(workload_id), content, **kwargs)
        except Exception as exc:
            raise ExternalToolError(f"hindsight retain failed: {exc}") from exc

    async def aclose(self) -> None:
        await self._client.aclose()  # type: ignore[no-untyped-call]
