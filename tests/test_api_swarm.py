"""Swarm design review endpoints."""

from __future__ import annotations

import uuid

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from chimera.core.enums import EmploymentType
from chimera.db.models import WorkloadProfile
from chimera.swarm_architect.dry_run import dry_run
from chimera.swarm_architect.versions import store_blueprint
from test_swarm_support import template_blueprint

pytestmark = pytest.mark.postgres


async def test_free_form_design_needs_user_approval(
    api_client: AsyncClient, session: AsyncSession
) -> None:
    workload = WorkloadProfile(company="Acme", role="QA", employment_type=EmploymentType.CONTRACT)
    session.add(workload)
    await session.commit()
    bp = template_blueprint("draft_critic")
    report = await dry_run(bp)
    config = await store_blueprint(
        session,
        workload_id=workload.id,
        blueprint=bp,
        template_id=None,  # free-form: not a vetted template
        template_version=None,
        parameters=None,
        rationale="no template fitted",
        report=report,
    )
    await session.commit()

    (version,) = (await api_client.get(f"/swarm/{workload.id}/versions")).json()
    assert version["blueprint_approved"] is False and version["is_active"] is False
    assert version["mermaid"].startswith(("graph", "flowchart"))

    approved = await api_client.post(f"/swarm/versions/{config.id}/approve")
    assert approved.status_code == 200
    assert approved.json()["is_active"] is True and approved.json()["blueprint_approved"] is True

    missing = await api_client.post(f"/swarm/versions/{uuid.uuid4()}/approve")
    assert missing.status_code == 404
    assert (await api_client.get(f"/swarm/{uuid.uuid4()}/versions")).status_code == 404
