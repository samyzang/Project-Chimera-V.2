"""Persistent swarm memory backed by Hindsight (hindsightai/hindsight).

Each workload gets its own memory bank (``chimera-<workload_id>``), so one
engagement's swarm never recalls another's memories. Banks separate workloads
inside one Hindsight deployment; they are not a security boundary between
different *users*. Chimera is single-user, so a deployment serves one person.
Run a separate Hindsight deployment (or a schema-per-tenant extension) before
serving more than one person.

Hindsight calls its own LLM to extract facts whenever it retains content, and
again when it reflects. That LLM is configured on the Hindsight server, not
here, so every retain and reflect is checked against the engagement's policy
using the route given by ``CHIMERA_HINDSIGHT_LLM_ROUTE``. Recall is search
only and sends no data to an LLM.
"""

from __future__ import annotations

import uuid
from typing import Any

from hindsight_client import Hindsight

from chimera.core.config import Settings
from chimera.core.errors import ExternalToolError
from chimera.core.policy import EngagementPolicy, require_llm_route_allowed

_HTTP_CONFLICT = 409


def bank_id_for(workload_id: uuid.UUID) -> str:
    """The one Hindsight bank a workload may read and write."""
    return f"chimera-{workload_id}"


class SwarmMemory:
    """Workload-scoped, policy-checked wrapper around the Hindsight async client."""

    def __init__(self, settings: Settings, client: Hindsight | None = None) -> None:
        key = settings.hindsight_api_key
        self._client = client or Hindsight(
            base_url=settings.hindsight_base_url,
            api_key=key.get_secret_value() if key else None,
        )
        self._route = settings.hindsight_llm_route
        self._tool = settings.hindsight_tool_name

    def _check(self, policy: EngagementPolicy) -> None:
        require_llm_route_allowed(policy, self._route, tool=self._tool)

    async def ensure_bank(self, policy: EngagementPolicy, *, mission: str) -> str:
        """Create the workload's bank if it does not exist yet. Returns the bank id."""
        bank = bank_id_for(policy.workload_id)
        try:
            await self._client.acreate_bank(bank, name=bank, mission=mission)
        except Exception as exc:
            if getattr(exc, "status", None) != _HTTP_CONFLICT:
                raise ExternalToolError(f"hindsight: could not create bank {bank}: {exc}") from exc
        return bank

    async def record_lesson(
        self, policy: EngagementPolicy, *, lesson_key: str, content: str, support: int
    ) -> None:
        """Store a lesson that enough independent reviewer corrections agree on.

        Single corrections are never retained: see :mod:`chimera.execution_env.lessons`.
        Each lesson is one document (``lesson-<key>``), replaced if it is retained again.

        Raises:
            DataPolicyError: The engagement's policy forbids Hindsight's LLM route.
        """
        await self._retain(
            policy,
            content,
            context="hitl_lesson",
            document_id=f"lesson-{lesson_key}",
            tags=["hitl_lesson"],
            metadata={"support": str(support)},
            update_mode="replace",
        )

    async def record_outcome(self, policy: EngagementPolicy, *, summary: str) -> None:
        """Store the outcome of a completed swarm run."""
        await self._retain(policy, summary, context="swarm_run", tags=["swarm_run"])

    async def recall_guidance(
        self, policy: EngagementPolicy, query: str, *, max_tokens: int = 2048
    ) -> list[str]:
        """Return remembered facts relevant to ``query`` for this workload only."""
        try:
            response = await self._client.arecall(
                bank_id_for(policy.workload_id), query, max_tokens=max_tokens
            )
        except Exception as exc:
            raise ExternalToolError(f"hindsight recall failed: {exc}") from exc
        return [r.text for r in response.results]

    async def _retain(self, policy: EngagementPolicy, content: str, **kwargs: Any) -> None:
        self._check(policy)
        try:
            await self._client.aretain(bank_id_for(policy.workload_id), content, **kwargs)
        except Exception as exc:
            raise ExternalToolError(f"hindsight retain failed: {exc}") from exc

    async def aclose(self) -> None:
        await self._client.aclose()  # type: ignore[no-untyped-call]
