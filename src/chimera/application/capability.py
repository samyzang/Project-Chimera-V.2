"""GovCon capability statement from the LLC profile and the verified vault.

Company data (UEI, CAGE, NAICS, set-asides) comes from the LLC compliance
profile, never from the model: a wrong size or set-aside claim to the
government is a false statement. The model writes only the competencies,
differentiators and past-performance lines, each grounded in vault facts, and
the call carries the GovCon engagement policy.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

from pydantic import BaseModel, Field

from chimera.application.formats import Item, Layout, Section, render_docx, render_markdown
from chimera.application.guard import Claim, check_grounded, check_no_false_statements
from chimera.application.policy import govcon_policy
from chimera.application.vault import ProfessionalHistory
from chimera.core.llm import StructuredLLM
from chimera.core.policy import EngagementPolicy
from chimera.core.prompts import PromptLoader, get_prompt_loader
from chimera.db.models import LLCComplianceProfile

SYSTEM_PROMPT = "application/system"
CAPABILITY_PROMPT = "application/capability_statement"


class LLCSnapshot(BaseModel):
    """Database-independent copy of the LLC's verified registration data."""

    entity_name: str
    uei: str = Field(min_length=12, max_length=12)
    cage_code: str = Field(min_length=5, max_length=5)
    sam_expiration_date: date
    naics_codes: list[str] = Field(default_factory=list)
    verified_set_asides: list[str] = Field(default_factory=list)

    @classmethod
    def from_profile(cls, profile: LLCComplianceProfile) -> LLCSnapshot:
        return cls(
            entity_name=profile.entity_name,
            uei=profile.uei,
            cage_code=profile.cage_code,
            sam_expiration_date=profile.sam_expiration_date,
            naics_codes=list(profile.naics_codes),
            verified_set_asides=list(profile.verified_set_asides),
        )


class LLMCapabilityStatement(BaseModel):
    """Schema the model fills."""

    core_competencies: list[Claim] = Field(description="Three to six short competency lines.")
    differentiators: list[Claim] = Field(description="Two to four lines on what sets us apart.")
    past_performance: list[Claim] = Field(
        description="Relevant past work, stated exactly as the facts allow."
    )


class CapabilityStatement(BaseModel):
    llc: LLCSnapshot
    contact_name: str
    contact_email: str
    contact_phone: str | None
    core_competencies: list[str]
    differentiators: list[str]
    past_performance: list[str]

    def layout(self) -> Layout:
        company = [
            f"UEI: {self.llc.uei}",
            f"CAGE: {self.llc.cage_code}",
            f"NAICS: {', '.join(self.llc.naics_codes) or 'none recorded'}",
        ]
        if self.llc.verified_set_asides:
            company.append(f"Verified set-asides: {', '.join(self.llc.verified_set_asides)}")
        contact = ", ".join(
            x for x in (self.contact_name, self.contact_email, self.contact_phone) if x
        )
        return Layout(
            title=self.llc.entity_name,
            subtitle="Capability Statement",
            sections=[
                Section(heading="Core Competencies", items=[Item(bullets=self.core_competencies)]),
                Section(heading="Differentiators", items=[Item(bullets=self.differentiators)]),
                Section(heading="Past Performance", items=[Item(bullets=self.past_performance)]),
                Section(heading="Company Data", items=[Item(bullets=company)]),
                Section(heading="Contact", items=[Item(text=contact)]),
            ],
        )

    def markdown(self) -> str:
        return render_markdown(self.layout())

    def write_docx(self, path: Path) -> Path:
        return render_docx(self.layout(), path)


async def generate_capability_statement(
    llm: StructuredLLM,
    llc: LLCSnapshot,
    vault: ProfessionalHistory,
    *,
    target: str | None = None,
    workload_policy: EngagementPolicy | None = None,
    prompts: PromptLoader | None = None,
) -> CapabilityStatement:
    """Draft a capability statement, optionally aimed at one agency or solicitation.

    Raises:
        DataPolicyError: No permitted AI-use policy for GovCon text.
        FalseStatementError, UngroundedClaimError: The draft failed a check.
    """
    policy = govcon_policy(entity_key=llc.uei, workload_policy=workload_policy)
    prompts = prompts or get_prompt_loader()
    raw = await llm.generate(
        system=prompts.render(SYSTEM_PROMPT),
        user=prompts.render(
            CAPABILITY_PROMPT,
            entity_name=llc.entity_name,
            naics_codes=", ".join(llc.naics_codes) or "(none)",
            target=target or "(general statement, no specific target)",
            facts=vault.facts_block() or "(no verified facts)",
        ),
        schema=LLMCapabilityStatement,
        policy=policy,
    )
    claims = [*raw.core_competencies, *raw.differentiators, *raw.past_performance]
    check_no_false_statements([], claims)
    check_grounded(claims, vault.verified_facts())
    ident = vault.identity
    return CapabilityStatement(
        llc=llc,
        contact_name=ident.full_name,
        contact_email=ident.email,
        contact_phone=ident.phone,
        core_competencies=[c.text for c in raw.core_competencies],
        differentiators=[c.text for c in raw.differentiators],
        past_performance=[c.text for c in raw.past_performance],
    )
