"""Module 1 pipeline: fetch, dedupe, language, GovCon gate or fit score, persist.

Order matters for data handling:

1. Dedupe on ``(source, external_id)`` within the run and against the database.
2. Download the attachments a GovCon notice lists (PDF, DOCX, TXT, within strict
   limits) and extract their text. A link that cannot be fetched or parsed is
   recorded as a document issue, which holds the notice for manual review.
3. Scan the posting and its attachments for CUI markings *before* translation or
   any LLM call. A marked opportunity is quarantined: stored for manual review,
   never translated, extracted or scored.
4. Detect the language locally and translate non-English text (original kept).
5. GovCon notices go through the fail-closed gate, which also reads the
   deterministic clearance and set-aside scan of the description and attachments;
   only eligible ones are fit scored. Everything else is fit scored.
6. Upsert an :class:`~chimera.db.models.Opportunity` with the score breakdown,
   compliance decision, discard reason and status. Every score is persisted so
   the weights can be refit against outcomes.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable
from datetime import date
from typing import Any

from pydantic import BaseModel, Field
from sqlalchemy import case, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from chimera.acquisition.attachments import AttachmentFetcher, redact_url
from chimera.acquisition.compliance import (
    ComplianceCredentials,
    ComplianceDecision,
    SolicitationRequirements,
    evaluate_eligibility,
    extract_requirements,
    quarantine_decision,
)
from chimera.acquisition.exclusions import ExclusionLookup
from chimera.acquisition.govcon_scan import TextScanResult, scan_for_cui, scan_solicitation
from chimera.acquisition.language import LanguageResult, Translator, normalize_language
from chimera.acquisition.scoring import FitScore, FitScorer
from chimera.acquisition.settings import AcquisitionSettings
from chimera.acquisition.sources.base import OpportunitySource, RawOpportunity
from chimera.core.enums import EmploymentType, OpportunityStatus
from chimera.core.errors import ChimeraError
from chimera.core.llm import StructuredLLM
from chimera.core.prompts import PromptLoader
from chimera.db.models import Opportunity
from chimera.entities.hooks import queue_entity_plan

logger = logging.getLogger(__name__)

# SAM.gov set-aside codes -> names used in LLCComplianceProfile.verified_set_asides.
SAM_SET_ASIDE_CODES: dict[str, str] = {
    "SBA": "SMALL_BUSINESS",
    "SBP": "SMALL_BUSINESS",
    "8A": "8A",
    "8AN": "8A",
    "HZC": "HUBZONE",
    "HZS": "HUBZONE",
    "SDVOSBC": "SDVOSB",
    "SDVOSBS": "SDVOSB",
    "WOSB": "WOSB",
    "WOSBSS": "WOSB",
    "EDWOSB": "EDWOSB",
    "EDWOSBSS": "EDWOSB",
    "VSA": "VOSB",
    "VSS": "VOSB",
}
_PROTECTED_STATUSES = (OpportunityStatus.APPLYING, OpportunityStatus.CONVERTED)


class ProcessedOpportunity(BaseModel):
    """Everything the pipeline decided about one opportunity."""

    item: RawOpportunity
    language: LanguageResult
    status: OpportunityStatus
    decision: ComplianceDecision | None = None
    requirements: SolicitationRequirements | None = None
    scan: TextScanResult | None = None
    score: FitScore | None = None
    discard_reason: str | None = None


class PipelineResult(BaseModel):
    fetched: int = 0
    duplicates: int = 0
    persisted: int = 0
    quarantined: int = 0
    shortlisted: int = 0
    discarded: int = 0
    manual_review: int = 0
    errors: list[str] = Field(default_factory=list)


def _clip(value: str | None, size: int) -> str | None:
    return value[:size] if value else value


class AcquisitionPipeline:
    """Runs sources through the gate and scorer and stores the results.

    Args:
        session: Database session; committed after each opportunity.
        llm: Structured LLM (requirement extraction and fit scoring).
        translator: Translator for non-English text, or ``None`` to skip translation.
        settings: Module 1 settings (threshold, translation switch, exclusion age).
        credentials: The LLC's verified credentials; ``None`` fails every GovCon notice.
        exclusion_lookup: Refreshes a missing or stale SAM status once per run.
        attachment_fetcher: Downloads the attachments GovCon notices list; without
            one, a notice that lists attachments is held for manual review.
        today: Evaluation date.
        rescore: Re-process opportunities already in the database.
    """

    def __init__(
        self,
        *,
        session: AsyncSession,
        llm: StructuredLLM,
        translator: Translator | None,
        settings: AcquisitionSettings,
        today: date,
        credentials: ComplianceCredentials | None = None,
        exclusion_lookup: ExclusionLookup | None = None,
        fit_scorer: FitScorer | None = None,
        loader: PromptLoader | None = None,
        rescore: bool = False,
        attachment_fetcher: AttachmentFetcher | None = None,
    ) -> None:
        self._session = session
        self._llm = llm
        self._translator = translator
        self._settings = settings
        self._today = today
        self._credentials = credentials
        self._exclusion_lookup = exclusion_lookup
        self._exclusions_checked = False
        self._scorer = fit_scorer or FitScorer(llm, loader=loader)
        self._loader = loader
        self._rescore = rescore
        self._attachments = attachment_fetcher

    async def run(self, sources: Iterable[OpportunitySource]) -> PipelineResult:
        result = PipelineResult()
        seen: set[tuple[str, str]] = set()
        for source in sources:
            try:
                async for item in source.fetch():
                    result.fetched += 1
                    if item.key in seen or (not self._rescore and await self._exists(item)):
                        result.duplicates += 1
                        continue
                    seen.add(item.key)
                    await self._handle(item, result)
            except (ChimeraError, KeyError, ValueError) as exc:
                # A failing source (bad response, unexpected shape) must not stop the others.
                logger.warning("source %s stopped: %s", source.name, exc)
                result.errors.append(f"{source.name}: {exc}")
        return result

    async def _handle(self, item: RawOpportunity, result: PipelineResult) -> None:
        try:
            processed = await self.process(item)
        except ChimeraError as exc:
            # Not persisted, so the next run retries it.
            logger.warning("%s/%s not processed: %s", item.source, item.external_id, exc)
            result.errors.append(f"{item.source}/{item.external_id}: {exc}")
            return
        await self.upsert(processed)
        result.persisted += 1
        if processed.decision is not None and processed.decision.quarantined:
            result.quarantined += 1
        if processed.decision is not None and processed.decision.manual_review:
            result.manual_review += 1
        if processed.status is OpportunityStatus.SHORTLISTED:
            result.shortlisted += 1
            queue_entity_plan(item.source, item.external_id)  # Module 6: entity plan
        elif processed.status is OpportunityStatus.DISCARDED:
            result.discarded += 1

    async def _exists(self, item: RawOpportunity) -> bool:
        found = await self._session.scalar(
            select(Opportunity.id).where(
                Opportunity.source == item.source, Opportunity.external_id == item.external_id
            )
        )
        return found is not None

    async def _with_attachments(self, item: RawOpportunity) -> RawOpportunity:
        if item.employment_type is not EmploymentType.GOVCON or not item.attachment_links:
            return item
        if self._attachments is None:
            issue = (
                f"{len(item.attachment_links)} attachment(s) listed but not downloaded "
                "(no attachment fetcher configured)"
            )
            return item.model_copy(update={"document_issues": [*item.document_issues, issue]})
        return await self._attachments.collect(item)

    async def process(self, item: RawOpportunity) -> ProcessedOpportunity:
        """Decide one opportunity without touching the database (attachments are fetched)."""
        item = await self._with_attachments(item)
        markings = scan_for_cui(f"{item.title}\n{item.text}", item.attachments)
        if markings:
            return ProcessedOpportunity(
                item=item,
                # Local detection only: quarantined text never goes to a translator.
                language=await normalize_language(item.text, None),
                status=OpportunityStatus.NEW,
                decision=quarantine_decision(item.external_id, markings),
            )

        language = await normalize_language(
            item.text, self._translator, translate=self._settings.translate_non_english
        )
        if item.employment_type is EmploymentType.GOVCON:
            return await self._process_govcon(item, language)
        score = await self._score(item, language)
        return self._from_score(item, language, score)

    async def _score(self, item: RawOpportunity, language: LanguageResult) -> FitScore:
        return await self._scorer.score(
            posting=language.english_text,
            title=item.title,
            organization=item.organization,
            employment_type=item.employment_type,
            language=language.language,
        )

    def _from_score(
        self,
        item: RawOpportunity,
        language: LanguageResult,
        score: FitScore,
        **extra: Any,
    ) -> ProcessedOpportunity:
        threshold = self._settings.fit_score_threshold
        if score.passes(threshold):
            return ProcessedOpportunity(
                item=item,
                language=language,
                status=OpportunityStatus.SHORTLISTED,
                score=score,
                **extra,
            )
        return ProcessedOpportunity(
            item=item,
            language=language,
            status=OpportunityStatus.DISCARDED,
            score=score,
            discard_reason=f"fit score {score.total} is not above {threshold}",
            **extra,
        )

    async def _credentials_for_run(self) -> ComplianceCredentials | None:
        creds = self._credentials
        if creds is None or self._exclusion_lookup is None or self._exclusions_checked:
            return creds
        self._exclusions_checked = True
        max_age = self._settings.exclusion_check_max_age_days
        status = creds.sam_status
        if status is None or (self._today - status.checked_on).days > max_age:
            fresh = await self._exclusion_lookup.status(creds.uei, today=self._today)
            if fresh is not None:
                creds = creds.model_copy(update={"sam_status": fresh})
                self._credentials = creds
        return creds

    async def _process_govcon(
        self, item: RawOpportunity, language: LanguageResult
    ) -> ProcessedOpportunity:
        credentials = await self._credentials_for_run()
        if credentials is None:
            decision = ComplianceDecision(
                solicitation_id=item.external_id,
                eligible=False,
                reasons=["no LLC compliance profile is configured"],
            )
            return ProcessedOpportunity(
                item=item,
                language=language,
                status=OpportunityStatus.DISCARDED,
                decision=decision,
                discard_reason=decision.reasons[0],
            )

        english = language.english_text
        scan = scan_solicitation(
            "\n\n".join(p for p in (item.title, item.text, language.translated_text) if p),
            item.attachments,
        )
        unchecked = list(item.document_issues)
        if item.attachment_links is None:
            unchecked.append("the source does not list the notice's attachments")
        document = "\n\n".join(
            [english, *(f"Attachment {a.name}:\n{a.text}" for a in item.attachments)]
        )
        limit = self._settings.govcon_llm_max_chars
        if len(document) > limit:
            unchecked.append(
                f"solicitation text is {len(document)} characters; requirement extraction "
                f"read only the first {limit}"
            )
            document = document[:limit]
        requirements = await extract_requirements(
            self._llm, solicitation_id=item.external_id, document=document, loader=self._loader
        )
        requirements = self._with_source_fields(requirements, item)
        decision = evaluate_eligibility(
            requirements,
            credentials,
            today=self._today,
            scan=scan,
            exclusion_max_age_days=self._settings.exclusion_check_max_age_days,
            unchecked_documents=unchecked,
            size_table_max_age_days=self._settings.sba_size_table_max_age_days,
        )
        extra: dict[str, Any] = {"decision": decision, "requirements": requirements, "scan": scan}
        if decision.eligible:
            score = await self._score(item, language)
            return self._from_score(item, language, score, **extra)
        if decision.manual_review:
            return ProcessedOpportunity(
                item=item, language=language, status=OpportunityStatus.NEW, **extra
            )
        return ProcessedOpportunity(
            item=item,
            language=language,
            status=OpportunityStatus.DISCARDED,
            discard_reason="; ".join(decision.reasons),
            **extra,
        )

    @staticmethod
    def _with_source_fields(
        requirements: SolicitationRequirements, item: RawOpportunity
    ) -> SolicitationRequirements:
        """Structured source data overrides what the LLM read from prose."""
        update: dict[str, Any] = {}
        if item.naics:
            update["naics_code"] = item.naics
        if item.set_aside:
            code = item.set_aside.strip().upper()
            update["set_aside"] = SAM_SET_ASIDE_CODES.get(code, code)
        if requirements.response_deadline is None and item.deadline is not None:
            update["response_deadline"] = item.deadline.date()
        return requirements.model_copy(update=update) if update else requirements

    async def upsert(self, processed: ProcessedOpportunity) -> None:
        """Insert or update the opportunity row, keeping user progress intact."""
        item = processed.item
        compliance: dict[str, Any] | None = None
        if processed.decision is not None:
            compliance = processed.decision.model_dump(mode="json")
            if processed.requirements is not None:
                compliance["requirements"] = processed.requirements.model_dump(mode="json")
            if processed.scan is not None:
                compliance["scan"] = processed.scan.model_dump(mode="json")
        quarantined = processed.decision is not None and processed.decision.quarantined
        keep = 0 if quarantined else self._settings.sam_gov_attachment_store_chars
        raw = dict(item.raw)
        raw["_chimera"] = {
            # Text of quarantined (CUI-marked) attachments is not stored.
            "attachments": [
                {**a.model_dump(mode="json", exclude={"text"}), "text": a.text[:keep]}
                for a in item.attachments
            ],
            "attachment_links": (
                None
                if item.attachment_links is None
                else [redact_url(u) for u in item.attachment_links]
            ),
            "document_issues": item.document_issues,
            "translation_error": processed.language.translation_error,
        }
        values: dict[str, Any] = {
            "source": item.source[:32],
            "external_id": item.external_id[:255],
            "url": item.url,
            "title": item.title,
            "organization": _clip(item.organization, 255),
            "employment_type": item.employment_type,
            "status": processed.status,
            "language": processed.language.language[:16],
            "original_text": item.text,
            "translated_text": processed.language.translated_text,
            "location": _clip(item.location, 255),
            "posted_at": item.posted_at,
            "response_deadline": item.deadline,
            "naics_code": _clip(item.naics, 6),
            "set_aside": _clip(item.set_aside, 32),
            "fit_score": processed.score.total if processed.score else None,
            "score_breakdown": processed.score.breakdown() if processed.score else None,
            "compliance_decision": compliance,
            "discard_reason": processed.discard_reason,
            "manual_review": bool(
                processed.decision is not None
                and (processed.decision.manual_review or processed.decision.quarantined)
            ),
            "raw": raw,
        }
        stmt = insert(Opportunity).values(**values)
        updates: dict[str, Any] = {
            k: stmt.excluded[k] for k in values if k not in ("source", "external_id")
        }
        updates["status"] = case(
            (Opportunity.status.in_(_PROTECTED_STATUSES), Opportunity.status),
            else_=stmt.excluded.status,
        )
        await self._session.execute(
            stmt.on_conflict_do_update(index_elements=["source", "external_id"], set_=updates)
        )
        await self._session.commit()
