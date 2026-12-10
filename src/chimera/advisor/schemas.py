"""Structured outputs of the research agents and the advisor chat.

The research agent reports findings through the ``record_findings`` tool, whose
input schema is :class:`RecordFindings`. Everything in it is untrusted: it is
validated here, then scrubbed and neutralised before storage.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

FindingKindLiteral = Literal["security", "fact_change", "new_tool", "improvement", "deprecation"]


class Provenance(BaseModel):
    """Facts about a package or tool a finding suggests adopting. Gathered, never acted on."""

    model_config = ConfigDict(extra="forbid")

    repository: str | None = Field(description="https URL of the source repository.")
    package: str | None = Field(description="Package name in its registry, if any.")
    ecosystem: str | None = Field(description="pip, npm, ... or null.")
    license: str | None = Field(description="SPDX id as published by the repository.")
    maintainers: list[str] = Field(description="Public maintainer handles or organisation.")
    last_release: str | None = Field(description="Latest release tag or version.")
    last_release_date: str | None = Field(description="ISO date of the latest release.")
    stars: int | None = Field(description="GitHub stars when checked.")
    open_advisories: int | None = Field(description="Open security advisories found.")


class FindingIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(max_length=300, description="One line naming the change or fact.")
    kind: FindingKindLiteral
    summary: str = Field(max_length=4000, description="What changed and why it matters here.")
    sources: list[str] = Field(
        min_length=1, max_length=20, description="Primary-source URLs you actually read."
    )
    confidence: float = Field(ge=0, le=1, description="0 to 1; how sure, given the sources.")
    affected: list[str] = Field(
        max_length=30, description="Repository files or modules affected, e.g. src/chimera/x.py."
    )
    proposed_change: str = Field(
        max_length=8000, description="Prose; may include a short patch sketch. Never applied."
    )
    effort: Literal["small", "medium", "large"]
    risk: Literal["low", "medium", "high"]
    verification_steps: list[str] = Field(max_length=20)
    touches_invariant: bool = Field(
        description="True if the change would alter or relax any CLAUDE.md invariant."
    )
    invariant_ids: list[str] = Field(description="Which invariants, by id from the brief.")
    provenance: Provenance | None = Field(
        description="Required for new_tool findings and any suggested package; else null."
    )


class RecordFindings(BaseModel):
    """Input of the ``record_findings`` tool."""

    model_config = ConfigDict(extra="forbid")

    findings: list[FindingIn] = Field(min_length=1, max_length=10)


# --------------------------------------------------------------------------- chat


class Citation(BaseModel):
    kind: Literal["finding", "proposal", "doc"]
    ref: str = Field(description="Finding or proposal id, or the doc path, exactly as given.")


class ResearchRequest(BaseModel):
    title: str = Field(max_length=200)
    brief: str = Field(max_length=2000, description="What to research, in public terms only.")


class AdvisorAnswer(BaseModel):
    answer: str
    citations: list[Citation]
    start_research: ResearchRequest | None = Field(
        description="Only when the user asks for new research on a topic; otherwise null."
    )
