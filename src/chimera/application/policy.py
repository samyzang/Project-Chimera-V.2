"""Data-policy helpers for GovCon text handled before a workload exists.

Solicitations, quotes and capability statements are Federal Contract
Information at least. Every model call on them passes an
:class:`~chimera.core.policy.EngagementPolicy`: the workload's own when there
is one, otherwise one built here from the LLC context and settings. With the
AI-use policy still UNKNOWN this refuses, so nothing is sent anywhere.
"""

from __future__ import annotations

import uuid

from chimera.application.settings import ApplicationSettings, get_application_settings
from chimera.core.enums import AIUsePolicy, DataClass, EmploymentType
from chimera.core.errors import DataPolicyError
from chimera.core.policy import EngagementPolicy

_LLC_NAMESPACE = uuid.UUID("4b0e8a52-6f0c-4f55-9a43-7d0f3c1f2a10")


def govcon_policy(
    *,
    entity_key: str,
    workload_policy: EngagementPolicy | None = None,
    settings: ApplicationSettings | None = None,
) -> EngagementPolicy:
    """Return the policy for GovCon text: the workload's, or an FCI policy for the LLC.

    Args:
        entity_key: Stable key for the LLC (its UEI), used to derive a policy id.
        workload_policy: The engagement's own policy, once a workload exists.

    Raises:
        DataPolicyError: No workload policy and ``CHIMERA_GOVCON_AI_USE_POLICY`` is
            UNKNOWN or PROHIBITED.
    """
    if workload_policy is not None:
        if workload_policy.data_class is DataClass.PUBLIC:
            raise DataPolicyError("GovCon data must be classed FCI or CUI, not PUBLIC")
        return workload_policy
    settings = settings or get_application_settings()
    if settings.govcon_ai_use_policy in (AIUsePolicy.UNKNOWN, AIUsePolicy.PROHIBITED):
        raise DataPolicyError(
            "set CHIMERA_GOVCON_AI_USE_POLICY before using AI on solicitation or quote text"
        )
    return EngagementPolicy(
        workload_id=uuid.uuid5(_LLC_NAMESPACE, entity_key),
        employment_type=EmploymentType.GOVCON,
        data_class=DataClass.FCI,
        government_funded=True,
        ai_use_policy=settings.govcon_ai_use_policy,
        approved_ai_tools=frozenset(t.lower() for t in settings.govcon_approved_ai_tools),
        allow_cloud_llm=settings.govcon_allow_cloud_llm,
    )
