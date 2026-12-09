"""Grounded resume and cover-letter drafting for one opportunity.

The model sees only verified vault facts and the posting. It returns claims,
each citing the fact ids it relies on; :func:`assemble_draft` then refuses the
draft if any claim cites nothing verified or if any text denies outside work.
Headers, dates, employers and education come straight from the vault, never
from the model.

Drafts are recorded as :class:`~chimera.db.models.ApplicationLog` rows in
DRAFTING, then AWAITING_REVIEW (ready for the user). Only
:func:`mark_submitted_by_user` sets SUBMITTED, and only with the user's
explicit confirmation; the database constraint enforces the same rule.
"""

from __future__ import annotations

import hashlib
import uuid
from datetime import UTC, datetime
from pathlib import Path

from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from chimera.application.errors import SubmissionNotConfirmedError, UngroundedClaimError
from chimera.application.formats import (
    CoverLetterDocument,
    EducationEntry,
    ExperienceEntry,
    LanguageEntry,
    RegionalFormat,
    ResumeDocument,
    choose_format,
    layout_cover_letter,
    layout_resume,
    render_docx,
    render_markdown,
)
from chimera.application.guard import Claim, check_grounded, check_no_false_statements
from chimera.application.policy import govcon_policy
from chimera.application.vault import ProfessionalHistory
from chimera.core.enums import ApplicationStatus, EmploymentType
from chimera.core.llm import StructuredLLM
from chimera.core.policy import EngagementPolicy
from chimera.core.prompts import PromptLoader, get_prompt_loader
from chimera.db.models import ApplicationLog, Opportunity

SYSTEM_PROMPT = "application/system"
DRAFTER_PROMPT = "application/drafter"


class OpportunityBrief(BaseModel):
    """The parts of an opportunity the drafter needs, independent of the database."""

    title: str
    organization: str | None = None
    location: str | None = None
    language: str = "en"
    text: str
    employment_type: EmploymentType = EmploymentType.W2
    url: str | None = None

    @classmethod
    def from_opportunity(cls, opp: Opportunity) -> OpportunityBrief:
        return cls(
            title=opp.title,
            organization=opp.organization,
            location=opp.location,
            language=opp.language,
            text=opp.translated_text or opp.original_text,
            employment_type=opp.employment_type,
            url=opp.url,
        )


# --- LLM output schema -------------------------------------------------------


class ExperienceHighlight(BaseModel):
    experience_id: str = Field(description="Id of a verified experience fact.")
    bullets: list[Claim] = Field(description="Tailored bullets for this role, most relevant first.")


class CoverLetterDraft(BaseModel):
    opening: str = Field(description="Why this role and organization. No factual claims.")
    body: list[Claim] = Field(description="Paragraphs that make factual claims, each grounded.")
    closing: str = Field(description="Short close. No factual claims, no availability promises.")


class LLMApplicationDraft(BaseModel):
    """Schema the model fills. Every factual statement is a :class:`Claim`."""

    summary: list[Claim] = Field(description="Two to four summary sentences.")
    experience: list[ExperienceHighlight]
    skill_ids: list[str] = Field(description="Ids of verified skill facts to feature.")
    cover_letter: CoverLetterDraft


# --- Result ------------------------------------------------------------------


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class ApplicationDraft(BaseModel):
    """A checked draft, ready for the user to review."""

    opportunity: OpportunityBrief
    format: RegionalFormat
    resume: ResumeDocument
    cover_letter: CoverLetterDocument
    claims: list[Claim]

    def resume_markdown(self) -> str:
        return render_markdown(layout_resume(self.resume, self.format))

    def cover_letter_markdown(self) -> str:
        return render_markdown(layout_cover_letter(self.cover_letter, self.format))

    @property
    def resume_version(self) -> str:
        return _sha(self.resume_markdown())

    @property
    def cover_letter_version(self) -> str:
        return _sha(self.cover_letter_markdown())

    def write_files(self, directory: Path) -> dict[str, Path]:
        """Write Markdown and ``.docx`` versions of both documents."""
        directory.mkdir(parents=True, exist_ok=True)
        resume_layout = layout_resume(self.resume, self.format)
        letter_layout = layout_cover_letter(self.cover_letter, self.format)
        paths = {
            "resume_md": directory / "resume.md",
            "cover_letter_md": directory / "cover_letter.md",
        }
        paths["resume_md"].write_text(render_markdown(resume_layout), encoding="utf-8")
        paths["cover_letter_md"].write_text(render_markdown(letter_layout), encoding="utf-8")
        paths["resume_docx"] = render_docx(resume_layout, directory / "resume.docx")
        paths["cover_letter_docx"] = render_docx(letter_layout, directory / "cover_letter.docx")
        return paths


def assemble_draft(
    raw: LLMApplicationDraft,
    vault: ProfessionalHistory,
    opportunity: OpportunityBrief,
    fmt: RegionalFormat,
) -> ApplicationDraft:
    """Check the model's output and build the documents from vault data.

    Raises:
        FalseStatementError: Any text denies or hides other employment.
        UngroundedClaimError: A claim, role or skill is not backed by a verified fact.
    """
    facts = vault.verified_facts()
    claims = [
        *raw.summary,
        *(b for h in raw.experience for b in h.bullets),
        *raw.cover_letter.body,
    ]
    check_no_false_statements([raw.cover_letter.opening, raw.cover_letter.closing], claims)
    check_grounded(claims, facts)

    roles = {e.id: e for e in vault.verified_experience()}
    skills = {s.id: s for s in vault.skills if s.verified}
    unknown = [f"role {h.experience_id}" for h in raw.experience if h.experience_id not in roles]
    unknown += [f"skill {sid}" for sid in raw.skill_ids if sid not in skills]
    if unknown:
        raise UngroundedClaimError(unknown)

    bullets = {h.experience_id: [b.text for b in h.bullets] for h in raw.experience}
    identity = vault.identity
    resume = ResumeDocument(
        full_name=identity.full_name,
        email=identity.email,
        phone=identity.phone,
        location=identity.location,
        links=[x for x in (identity.linkedin_url, identity.website) if x],
        summary=[c.text for c in raw.summary],
        experience=[
            ExperienceEntry(
                title=e.title,
                company=e.company,
                start=e.start,
                end=e.end,
                location=e.location,
                bullets=bullets.get(e.id) or [a.text for a in e.achievements if a.verified],
            )
            for e in roles.values()
        ],
        education=[
            EducationEntry(degree=ed.degree, institution=ed.institution, year=ed.year)
            for ed in vault.education
            if ed.verified
        ],
        skills=[skills[sid].name for sid in raw.skill_ids],
        certifications=[c.name for c in vault.certifications if c.verified],
        languages=[
            LanguageEntry(language=lg.language, level=lg.level)
            for lg in vault.languages
            if lg.verified
        ],
    )
    letter = CoverLetterDocument(
        full_name=identity.full_name,
        email=identity.email,
        phone=identity.phone,
        organization=opportunity.organization,
        role=opportunity.title,
        paragraphs=[
            raw.cover_letter.opening,
            *(c.text for c in raw.cover_letter.body),
            raw.cover_letter.closing,
        ],
    )
    return ApplicationDraft(
        opportunity=opportunity, format=fmt, resume=resume, cover_letter=letter, claims=claims
    )


class ApplicationDrafter:
    """Drafts a tailored resume and cover letter from the verified vault."""

    def __init__(
        self,
        llm: StructuredLLM,
        vault: ProfessionalHistory,
        prompts: PromptLoader | None = None,
    ) -> None:
        self._llm = llm
        self._vault = vault
        self._prompts = prompts or get_prompt_loader()

    async def draft(
        self,
        opportunity: OpportunityBrief,
        *,
        policy: EngagementPolicy | None = None,
        govcon_entity_key: str | None = None,
    ) -> ApplicationDraft:
        """Draft and check documents for ``opportunity``.

        Args:
            policy: The engagement's policy, if a workload already exists.
            govcon_entity_key: LLC UEI; needed for a GovCon opportunity without ``policy``.

        Raises:
            DataPolicyError: GovCon text with no permitted AI-use policy.
            FalseStatementError, UngroundedClaimError: The draft failed a check.
            LLMError: The model call failed.
        """
        if opportunity.employment_type is EmploymentType.GOVCON:
            policy = govcon_policy(
                entity_key=govcon_entity_key or "unknown-llc", workload_policy=policy
            )
        fmt = choose_format(opportunity.location, opportunity.language)
        user = self._prompts.render(
            DRAFTER_PROMPT,
            role=opportunity.title,
            organization=opportunity.organization or "(not stated)",
            location=opportunity.location or "(not stated)",
            language=opportunity.language,
            region_format=fmt.value,
            posting=opportunity.text,
            facts=self._vault.facts_block() or "(no verified facts)",
        )
        raw = await self._llm.generate(
            system=self._prompts.render(SYSTEM_PROMPT),
            user=user,
            schema=LLMApplicationDraft,
            policy=policy,
        )
        return assemble_draft(raw, self._vault, opportunity, fmt)


# --- ApplicationLog lifecycle ------------------------------------------------


async def open_draft_log(
    session: AsyncSession, *, workload_id: uuid.UUID, ats_portal_url: str | None = None
) -> ApplicationLog:
    """Create an application row in DRAFTING."""
    log = ApplicationLog(
        workload_id=workload_id,
        status=ApplicationStatus.DRAFTING,
        ats_portal_url=ats_portal_url,
        user_verified_submission=False,
    )
    session.add(log)
    await session.flush()
    return log


def attach_draft(log: ApplicationLog, draft: ApplicationDraft) -> ApplicationLog:
    """Record a checked draft and move the row to AWAITING_REVIEW (ready for the user)."""
    if log.status not in (ApplicationStatus.DRAFTING, ApplicationStatus.AWAITING_REVIEW):
        raise ValueError(f"cannot attach a draft to an application in {log.status}")
    log.resume_version = draft.resume_version
    log.cover_letter_version = draft.cover_letter_version
    log.draft_content = draft.model_dump(mode="json")
    log.regional_format = draft.format.value
    log.status = ApplicationStatus.AWAITING_REVIEW
    log.notes = (
        f"Draft ready for review ({draft.format.value}, {len(draft.claims)} grounded claims). "
        "Review, edit and submit it yourself."
    )
    return log


async def mark_submitted_by_user(
    session: AsyncSession, log_id: uuid.UUID, *, confirmed: bool
) -> ApplicationLog:
    """Record that the user submitted the application themselves.

    This is the only code path that sets SUBMITTED. It is called from an explicit
    user action and requires ``confirmed=True``.

    Raises:
        SubmissionNotConfirmedError: ``confirmed`` is not True.
        LookupError: No such application.
        ValueError: The application is not awaiting review.
    """
    if confirmed is not True:
        raise SubmissionNotConfirmedError("the user must confirm they submitted the application")
    log = await session.get(ApplicationLog, log_id)
    if log is None:
        raise LookupError(f"no application {log_id}")
    if log.status is not ApplicationStatus.AWAITING_REVIEW:
        raise ValueError(f"application {log_id} is {log.status}, not awaiting review")
    log.user_verified_submission = True
    log.submitted_at = datetime.now(UTC)
    log.status = ApplicationStatus.SUBMITTED
    await session.flush()
    return log
