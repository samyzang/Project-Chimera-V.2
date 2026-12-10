"""Swarm design review: see each version's graph and approve custom designs.

Template-based swarms are vetted in advance and activate on their own. A
free-form design (no template fitted) stays inactive until the user approves
it here, and only after it passed its dry run over every path.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import select

from chimera.api.deps import Session
from chimera.db.models import SwarmConfig, WorkloadProfile
from chimera.swarm_architect.blueprint import SwarmBlueprint, to_mermaid
from chimera.swarm_architect.versions import BlueprintNotApprovedError, approve_blueprint

router = APIRouter(prefix="/swarm", tags=["swarm"])


class SwarmVersion(BaseModel):
    id: uuid.UUID
    version: int
    is_active: bool
    blueprint_approved: bool
    template_id: str | None
    template_version: int | None
    created_at: datetime
    dry_run: dict[str, Any] | None
    mermaid: str


def _version(config: SwarmConfig) -> SwarmVersion:
    return SwarmVersion(
        id=config.id,
        version=config.version,
        is_active=config.is_active,
        blueprint_approved=config.blueprint_approved,
        template_id=config.template_id,
        template_version=config.template_version,
        created_at=config.created_at,
        dry_run=config.tools_config.get("dry_run"),
        mermaid=to_mermaid(SwarmBlueprint.model_validate(config.langgraph_json)),
    )


@router.get("/{workload_id}/versions", response_model=list[SwarmVersion])
async def list_versions(workload_id: uuid.UUID, session: Session) -> list[SwarmVersion]:
    """Every swarm version for a workload, newest first, with its graph as Mermaid."""
    if await session.get(WorkloadProfile, workload_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "workload not found")
    configs = await session.scalars(
        select(SwarmConfig)
        .where(SwarmConfig.workload_id == workload_id)
        .order_by(SwarmConfig.version.desc())
    )
    return [_version(c) for c in configs]


@router.post("/versions/{config_id}/approve", response_model=SwarmVersion)
async def approve_version(config_id: uuid.UUID, session: Session) -> SwarmVersion:
    """Approve a swarm design and make it the version new tasks run on."""
    try:
        config = await approve_blueprint(session, config_id)
    except LookupError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    except BlueprintNotApprovedError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    await session.commit()
    return _version(config)
