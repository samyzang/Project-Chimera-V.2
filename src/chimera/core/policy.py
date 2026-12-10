"""Per-engagement policy profile and the data-routing rules derived from it.

Every place that sends a workload's data to a model (the drafting LLM,
Hindsight's fact extraction, tracing exporters) must call
:func:`require_llm_route_allowed` first. The rules fail closed:

* An engagement whose AI policy is ``PROHIBITED`` or still ``UNKNOWN`` sends
  nothing to any model.
* ``APPROVED_TOOLS_ONLY`` allows only the tools named in ``approved_ai_tools``.
* A commercial cloud endpoint also needs ``allow_cloud_llm``.
* CUI may only go to a FedRAMP Moderate-or-higher government endpoint or a
  local model, never to a commercial API.
"""

from __future__ import annotations

import uuid
from enum import StrEnum
from typing import TYPE_CHECKING

from pydantic import BaseModel, ConfigDict

from chimera.core.enums import AIUsePolicy, DataClass, EmploymentType, PayBasis
from chimera.core.errors import DataPolicyError

if TYPE_CHECKING:
    from chimera.db.models import WorkloadProfile


class LLMRoute(StrEnum):
    """Where a model call would run."""

    COMMERCIAL = "COMMERCIAL"  # e.g. the public Anthropic API
    GOV_CLOUD = "GOV_CLOUD"  # FedRAMP Moderate+ endpoint, e.g. Bedrock in AWS GovCloud
    LOCAL = "LOCAL"  # model running on the user's own hardware


class EngagementPolicy(BaseModel):
    """Database-independent snapshot of a workload's policy profile."""

    model_config = ConfigDict(frozen=True)

    workload_id: uuid.UUID
    employment_type: EmploymentType
    data_class: DataClass = DataClass.PUBLIC
    pay_basis: PayBasis = PayBasis.SALARIED
    government_funded: bool = False
    exclusivity_clause: bool = False
    disclosure_required: bool = False
    ai_use_policy: AIUsePolicy = AIUsePolicy.UNKNOWN
    approved_ai_tools: frozenset[str] = frozenset()
    allow_cloud_llm: bool = False
    jurisdiction: str = "US"

    @classmethod
    def from_workload(cls, workload: WorkloadProfile) -> EngagementPolicy:
        return cls(
            workload_id=workload.id,
            employment_type=workload.employment_type,
            data_class=workload.data_class,
            pay_basis=workload.pay_basis,
            government_funded=workload.government_funded,
            exclusivity_clause=workload.exclusivity_clause,
            disclosure_required=workload.disclosure_required,
            ai_use_policy=workload.ai_use_policy,
            approved_ai_tools=frozenset(t.lower() for t in workload.approved_ai_tools),
            allow_cloud_llm=workload.allow_cloud_llm,
            jurisdiction=workload.jurisdiction,
        )

    @property
    def hours_are_billable(self) -> bool:
        """True when hours worked are certified to the payer (no-overlap zone)."""
        return self.government_funded or self.pay_basis in (
            PayBasis.HOURLY,
            PayBasis.TIME_AND_MATERIALS,
        )


def require_llm_route_allowed(policy: EngagementPolicy, route: LLMRoute, *, tool: str) -> None:
    """Refuse a model call this engagement's policy does not permit.

    Args:
        policy: The engagement whose data would be sent.
        route: Where the model runs.
        tool: Name of the AI tool or provider (e.g. ``"anthropic"``, ``"hindsight"``),
            checked against ``approved_ai_tools``.

    Raises:
        DataPolicyError: If the data must not go there.
    """
    if policy.ai_use_policy is AIUsePolicy.PROHIBITED:
        raise DataPolicyError("engagement prohibits AI tools")
    if policy.ai_use_policy is AIUsePolicy.UNKNOWN:
        raise DataPolicyError("set this engagement's AI-use policy before using AI on its data")
    if (
        policy.ai_use_policy is AIUsePolicy.APPROVED_TOOLS_ONLY
        and tool.lower() not in policy.approved_ai_tools
    ):
        raise DataPolicyError(f"'{tool}' is not an approved AI tool for this engagement")
    if policy.data_class is DataClass.CUI and route is LLMRoute.COMMERCIAL:
        raise DataPolicyError("CUI may only go to a FedRAMP Moderate+ or local model")
    if route is LLMRoute.COMMERCIAL and not policy.allow_cloud_llm:
        raise DataPolicyError("engagement does not permit sending its data to a cloud LLM")
