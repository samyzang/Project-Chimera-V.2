"""Shared contract between swarm runs (Module 3) and human review (Modules 4-5).

A swarm's ``human_approval`` node calls LangGraph ``interrupt`` with an
:class:`ApprovalRequest`; the runtime stores it as an ``Approval`` row. The
API records the human's :class:`ApprovalDecision` on that row and queues
``RESUME_TASK``, which resumes the thread with ``Command(resume=decision)``.
"""

from __future__ import annotations

import uuid
from typing import Literal

from pydantic import BaseModel, Field

RESUME_TASK = "chimera.swarm.resume"
"""Celery task name: ``resume(approval_id: str)``. Implemented in Module 3."""

START_TASK = "chimera.swarm.start"
"""Celery task name: ``start(task_id: str)``. Implemented in Module 3."""


class AgentOutput(BaseModel):
    """What every agent node returns to the graph."""

    output: str = Field(description="The draft deliverable or reply.")
    self_confidence: float = Field(ge=0, le=1, description="The agent's own estimate.")
    rationale: str = Field(default="", description="Why, briefly, for the reviewer.")


class ApprovalRequest(BaseModel):
    """What the human is shown at a ``human_approval`` node."""

    task_id: uuid.UUID
    workload_id: uuid.UUID
    node_id: str
    draft: str
    action: str = Field(description="What approving does, e.g. 'send Slack reply to #qa'.")
    recipient: str | None = None
    confidence: float | None = Field(default=None, ge=0, le=1)
    needs_human: bool = Field(
        default=False, description="True when the review gate flagged it below threshold."
    )
    reason: str = ""
    purpose: Literal["review", "clarification"] = Field(
        default="review",
        description="clarification: ``draft`` is the agent's question; answer it with "
        "``POST /approvals/{id}/answer``, which re-runs the task with the answer.",
    )


class ApprovalDecision(BaseModel):
    """The human's answer; the value passed to ``Command(resume=...)``."""

    action: Literal["approve", "edit", "reject"]
    edited_output: str | None = None
    note: str | None = None
    minutes_spent: float = Field(default=0.0, ge=0)

    @property
    def final_output(self) -> str | None:
        return self.edited_output if self.action == "edit" else None
