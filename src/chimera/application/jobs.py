"""Celery jobs for Module 2. Drafting only: nothing here submits anything."""

from __future__ import annotations

import asyncio
import logging
import uuid
from pathlib import Path

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from chimera.application.drafter import (
    ApplicationDrafter,
    OpportunityBrief,
    attach_draft,
    open_draft_log,
)
from chimera.application.settings import get_application_settings
from chimera.application.vault import ProfessionalHistory, load_vault
from chimera.core.config import get_settings
from chimera.core.db import get_sessionmaker
from chimera.core.enums import EmploymentType
from chimera.core.errors import ChimeraError
from chimera.core.llm import AnthropicLLM, StructuredLLM
from chimera.core.policy import EngagementPolicy
from chimera.db.models import LLCComplianceProfile, Opportunity, WorkloadProfile
from chimera.workers.celery_app import celery_app

logger = logging.getLogger(__name__)


async def draft_application(
    workload_id: uuid.UUID,
    opportunity_id: uuid.UUID,
    *,
    llm: StructuredLLM | None = None,
    vault: ProfessionalHistory | None = None,
    sessionmaker: async_sessionmaker[AsyncSession] | None = None,
    output_dir: Path | None = None,
) -> dict[str, str]:
    """Draft resume and cover letter for an opportunity and record them for review.

    The application row is created in DRAFTING first, so a refused draft leaves
    an audit trail with the reason in ``notes``.
    """
    drafter = ApplicationDrafter(llm or AnthropicLLM(get_settings()), vault or load_vault())
    output_dir = output_dir or get_application_settings().application_output_dir
    async with (sessionmaker or get_sessionmaker())() as session:
        opportunity = await session.get(Opportunity, opportunity_id)
        workload = await session.get(WorkloadProfile, workload_id)
        if opportunity is None or workload is None:
            raise LookupError("opportunity or workload not found")
        log = await open_draft_log(session, workload_id=workload_id, ats_portal_url=opportunity.url)
        await session.commit()
        # Postings and the user's own vault belong to no engagement; GovCon text is FCI+.
        policy: EngagementPolicy | None = None
        llc_key: str | None = None
        if workload.employment_type is EmploymentType.GOVCON:
            policy = EngagementPolicy.from_workload(workload)
            llc = await session.get(LLCComplianceProfile, workload.llc_profile_id)
            llc_key = llc.uei if llc else None
        try:
            draft = await drafter.draft(
                OpportunityBrief.from_opportunity(opportunity),
                policy=policy,
                govcon_entity_key=llc_key,
            )
        except ChimeraError as exc:
            log.notes = f"Draft refused: {exc}"
            await session.commit()
            raise
        draft.write_files(output_dir / str(log.id))
        attach_draft(log, draft)
        await session.commit()
        return {"application_id": str(log.id), "status": log.status.value}


@celery_app.task(name="chimera.application.draft_application")  # type: ignore[untyped-decorator]
def draft_application_job(workload_id: str, opportunity_id: str) -> dict[str, str]:
    """Background wrapper around :func:`draft_application`."""
    logger.info("drafting application for workload %s", workload_id)
    return asyncio.run(draft_application(uuid.UUID(workload_id), uuid.UUID(opportunity_id)))
