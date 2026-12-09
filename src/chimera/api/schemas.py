"""Response and request models for the HITL Command Center API."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from chimera.core.enums import EmploymentType, TaskStatus, WorkloadStatus

SwarmHealth = Literal["healthy", "degraded", "missing"]


class PortfolioItem(BaseModel):
    workload_id: uuid.UUID
    company: str
    role: str
    employment_type: EmploymentType
    status: WorkloadStatus
    timezone: str
    automatability_score: float | None
    tasks_handled: int = Field(description="Tasks approved or executed.")
    human_hours: float = Field(description="Human review time spent on those tasks.")
    automation_roi: float | None = Field(
        description="Tasks handled per human hour; null until review time is recorded."
    )
    swarm_health: SwarmHealth


class Portfolio(BaseModel):
    workloads: list[PortfolioItem]


class InboxItem(BaseModel):
    task_id: uuid.UUID
    workload_id: uuid.UUID
    employment_type: EmploymentType
    company: str
    source: str
    status: TaskStatus
    received_at: datetime
    payload: dict[str, Any]
    confidence_score: float | None


class UnifiedInbox(BaseModel):
    items: list[InboxItem]


class ApprovalRequest(BaseModel):
    edited_output: dict[str, Any] | None = Field(
        default=None, description="The human's edited version, if they changed the draft."
    )
    review_minutes: float = Field(default=0.0, ge=0, description="Time spent reviewing.")
    note: str | None = None


class ApprovalResponse(BaseModel):
    task_id: uuid.UUID
    status: TaskStatus
    approved_at: datetime


class RecompileResponse(BaseModel):
    workload_id: uuid.UUID
    job_id: str
    status: Literal["queued"] = "queued"
