"""Pipeline: dedupe, CUI quarantine, language, GovCon gate or fit score, persistence."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, date, datetime, timedelta
from typing import Any, TypeVar, cast

import pytest
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from chimera.acquisition.compliance import (
    ComplianceCredentials,
    SamEntityStatus,
    SolicitationRequirements,
)
from chimera.acquisition.pipeline import AcquisitionPipeline
from chimera.acquisition.scoring import FitAssessment
from chimera.acquisition.settings import AcquisitionSettings, FitWeights
from chimera.acquisition.sources import Attachment, RawOpportunity
from chimera.core.enums import EmploymentType, OpportunityStatus
from chimera.core.errors import LLMError
from chimera.core.policy import EngagementPolicy

T = TypeVar("T", bound=BaseModel)
TODAY = date(2026, 12, 9)
SETTINGS = AcquisitionSettings(_env_file=None, fit_score_threshold=70)  # type: ignore[call-arg]
WEIGHTS = FitWeights(_env_file=None)  # type: ignore[call-arg]
SPANISH = (
    "Buscamos un analista de datos que prepare los informes semanales de nuestra empresa "
    "y que trabaje con el equipo de ventas."
)


class FakeLLM:
    def __init__(self, responses: dict[type[BaseModel], BaseModel | Exception]) -> None:
        self.responses = responses
        self.calls: list[dict[str, Any]] = []

    async def generate(
        self,
        *,
        system: str,
        user: str,
        schema: type[T],
        policy: EngagementPolicy | None = None,
    ) -> T:
        self.calls.append({"user": user, "schema": schema})
        response = self.responses[schema]
        if isinstance(response, Exception):
            raise response
        return cast(T, response)

    def schemas(self) -> list[type[BaseModel]]:
        return [c["schema"] for c in self.calls]


class FakeTranslator:
    def __init__(self) -> None:
        self.calls: list[str] = []

    def translate(self, text: str, *, source: str) -> str:
        self.calls.append(text)
        return "We are looking for a data analyst to prepare weekly reports from tickets."


class FakeExclusions:
    def __init__(self, status: SamEntityStatus | None) -> None:
        self.status_value = status
        self.calls = 0

    async def status(self, uei: str, *, today: date) -> SamEntityStatus | None:
        self.calls += 1
        return self.status_value


class ListSource:
    def __init__(self, name: str, items: list[RawOpportunity]) -> None:
        self.name = name
        self.items = items

    async def fetch(self) -> AsyncIterator[RawOpportunity]:
        for item in self.items:
            yield item


def good_assessment(score: float = 90) -> FitAssessment:
    return FitAssessment(
        automatability=score,
        workflow_compatibility=score,
        financial_upside=score,
        exclusivity_conflict_risk=10,
        employment_arrangement="SOW",
        rationale="Reports with acceptance criteria.",
    )


def credentials(**overrides: Any) -> ComplianceCredentials:
    base: dict[str, Any] = {
        "entity_name": "Example LLC",
        "uei": "ABCDEF123456",
        "cage_code": "1AB23",
        "sam_expiration_date": TODAY + timedelta(days=365),
        "naics_codes": frozenset({"541511"}),
        "verified_set_asides": ["SMALL_BUSINESS"],
        "sam_status": SamEntityStatus(
            registration_active=True, active_exclusion=False, checked_on=TODAY
        ),
        "size": {"average_annual_receipts_usd": "2500000", "verified": True},
    }
    base.update(overrides)
    return ComplianceCredentials.model_validate(base)


def job(external_id: str = "acme:1", text: str = "Weekly reports from tickets.") -> RawOpportunity:
    return RawOpportunity(
        source="greenhouse",
        external_id=external_id,
        url=f"https://boards.greenhouse.io/acme/jobs/{external_id}",
        title="Data Analyst",
        organization="Acme",
        employment_type=EmploymentType.CONTRACT,
        text=text,
        posted_at=datetime(2026, 12, 1, tzinfo=UTC),
    )


def notice(text: str = "Data cleaning services.", **kw: Any) -> RawOpportunity:
    base: dict[str, Any] = {
        "source": "sam_gov",
        "external_id": "abc123",
        "title": "Data Cleaning Services",
        "organization": "DEPT OF THE ARMY",
        "employment_type": EmploymentType.GOVCON,
        "text": text,
        "naics": "541511",
        "set_aside": "SBA",
        "deadline": datetime(2026, 12, 30, 22, tzinfo=UTC),
        "attachment_links": [],  # SAM listed no attachments
    }
    base.update(kw)
    return RawOpportunity.model_validate(base)


def pipeline(
    llm: FakeLLM,
    *,
    session: AsyncSession | None = None,
    translator: FakeTranslator | None = None,
    creds: ComplianceCredentials | None = None,
    exclusions: FakeExclusions | None = None,
    rescore: bool = False,
) -> AcquisitionPipeline:
    from chimera.acquisition.scoring import FitScorer

    return AcquisitionPipeline(
        session=cast(AsyncSession, session),
        llm=llm,
        translator=translator,
        settings=SETTINGS,
        today=TODAY,
        credentials=creds,
        exclusion_lookup=exclusions,
        fit_scorer=FitScorer(llm, weights=WEIGHTS),
        rescore=rescore,
    )


REQS = SolicitationRequirements(solicitation_id="ignored", naics_code="541511")


# --- process(): no database ----------------------------------------------------


async def test_cui_marked_attachment_is_quarantined_before_any_llm_or_translation() -> None:
    llm = FakeLLM({})
    translator = FakeTranslator()
    item = notice(
        text=SPANISH, attachments=[Attachment(name="drawings.pdf", text="CUI//SP-CTI\nPart 7")]
    )
    processed = await pipeline(llm, translator=translator, creds=credentials()).process(item)
    assert llm.calls == []
    assert translator.calls == []
    assert processed.status is OpportunityStatus.NEW
    assert processed.decision is not None
    assert processed.decision.quarantined and processed.decision.manual_review
    assert processed.score is None


async def test_cui_marking_in_a_public_job_posting_is_also_quarantined() -> None:
    llm = FakeLLM({})
    processed = await pipeline(llm).process(job(text="CONTROLLED UNCLASSIFIED INFORMATION"))
    assert llm.calls == []
    assert processed.decision is not None and processed.decision.quarantined


async def test_govcon_without_llc_profile_fails_closed_without_llm() -> None:
    llm = FakeLLM({})
    processed = await pipeline(llm, creds=None).process(notice())
    assert llm.calls == []
    assert processed.status is OpportunityStatus.DISCARDED
    assert processed.discard_reason == "no LLC compliance profile is configured"


async def test_eligible_govcon_is_fit_scored_and_shortlisted() -> None:
    llm = FakeLLM({SolicitationRequirements: REQS, FitAssessment: good_assessment()})
    processed = await pipeline(llm, creds=credentials()).process(notice())
    assert llm.schemas() == [SolicitationRequirements, FitAssessment]
    assert processed.requirements is not None
    assert processed.requirements.solicitation_id == "abc123"
    assert processed.requirements.set_aside == "SMALL_BUSINESS"  # SAM code mapped
    assert processed.requirements.response_deadline == date(2026, 12, 30)
    assert processed.decision is not None and processed.decision.eligible
    assert processed.status is OpportunityStatus.SHORTLISTED


async def test_facility_clearance_in_text_stops_govcon_before_scoring() -> None:
    llm = FakeLLM({SolicitationRequirements: REQS, FitAssessment: good_assessment()})
    item = notice(text="Offeror must hold a Top Secret facility clearance. DD Form 254 applies.")
    processed = await pipeline(llm, creds=credentials()).process(item)
    assert llm.schemas() == [SolicitationRequirements]  # never scored
    assert processed.status is OpportunityStatus.DISCARDED
    assert processed.discard_reason is not None
    assert processed.discard_reason.startswith("HARD STOP")


async def test_c3pao_requirement_goes_to_manual_review() -> None:
    reqs = REQS.model_copy(update={"cmmc_level": 2, "cmmc_c3pao": True})
    llm = FakeLLM({SolicitationRequirements: reqs})
    held = {"SPRS": {"verified": True}, "CMMC_L2_SELF": {"verified": True}}
    processed = await pipeline(llm, creds=credentials(credentials=held)).process(notice())
    assert processed.status is OpportunityStatus.NEW
    assert processed.decision is not None and processed.decision.manual_review
    assert processed.discard_reason is None


async def test_exclusion_lookup_runs_once_and_fills_missing_status() -> None:
    llm = FakeLLM({SolicitationRequirements: REQS, FitAssessment: good_assessment()})
    lookup = FakeExclusions(
        SamEntityStatus(registration_active=True, active_exclusion=True, checked_on=TODAY)
    )
    p = pipeline(llm, creds=credentials(sam_status=None), exclusions=lookup)
    first = await p.process(notice())
    await p.process(notice(external_id="other"))
    assert lookup.calls == 1
    assert first.decision is not None
    assert "the LLC has an active exclusion in SAM" in first.decision.reasons


async def test_failed_exclusion_lookup_stays_closed() -> None:
    llm = FakeLLM({SolicitationRequirements: REQS})
    p = pipeline(llm, creds=credentials(sam_status=None), exclusions=FakeExclusions(None))
    processed = await p.process(notice())
    assert processed.status is OpportunityStatus.DISCARDED


async def test_non_english_posting_is_translated_before_scoring() -> None:
    llm = FakeLLM({FitAssessment: good_assessment()})
    translator = FakeTranslator()
    processed = await pipeline(llm, translator=translator).process(job(text=SPANISH))
    assert processed.language.language == "es"
    assert processed.language.original_text == SPANISH
    assert "weekly reports" in llm.calls[0]["user"]
    assert SPANISH not in llm.calls[0]["user"]


async def test_low_fit_is_discarded_with_reason() -> None:
    llm = FakeLLM({FitAssessment: good_assessment(score=30)})
    processed = await pipeline(llm).process(job())
    assert processed.status is OpportunityStatus.DISCARDED
    assert processed.discard_reason is not None and "not above 70" in processed.discard_reason
    assert processed.score is not None


def test_celery_tasks_are_registered() -> None:
    from chimera.acquisition import jobs

    assert jobs.run_sourcing_job.name == "chimera.acquisition.run_sourcing"
    assert jobs.import_sam_csv_job.name == "chimera.acquisition.import_sam_csv"


# --- run(): PostgreSQL ------------------------------------------------------------


@pytest.mark.postgres
async def test_run_persists_scores_and_dedupes(session: AsyncSession) -> None:
    from chimera.db.models import Opportunity

    llm = FakeLLM({FitAssessment: good_assessment()})
    items = [job("acme:1"), job("acme:1"), job("acme:2", text="Short.")]
    result = await pipeline(llm, session=session).run([ListSource("greenhouse", items)])
    assert result.fetched == 3
    assert result.duplicates == 1
    assert result.persisted == 2
    assert result.shortlisted == 2

    rows = (await session.scalars(select(Opportunity).order_by(Opportunity.external_id))).all()
    assert [r.external_id for r in rows] == ["acme:1", "acme:2"]
    row = rows[0]
    assert row.status is OpportunityStatus.SHORTLISTED
    assert row.fit_score is not None and row.fit_score > 70
    assert row.score_breakdown is not None
    assert row.score_breakdown["scorer"] == "fit"
    assert row.score_breakdown["weights"]["automatability"] == WEIGHTS.automatability
    assert row.raw["_chimera"]["translation_error"] is None

    # Second run: already stored, so not re-scored.
    llm2 = FakeLLM({FitAssessment: good_assessment()})
    again = await pipeline(llm2, session=session).run([ListSource("greenhouse", items[:1])])
    assert again.duplicates == 1 and llm2.calls == []


@pytest.mark.postgres
async def test_rescore_updates_scores_but_keeps_user_progress(session: AsyncSession) -> None:
    from chimera.db.models import Opportunity

    await pipeline(FakeLLM({FitAssessment: good_assessment()}), session=session).run(
        [ListSource("greenhouse", [job("acme:1")])]
    )
    row = await session.scalar(select(Opportunity))
    assert row is not None
    row.status = OpportunityStatus.APPLYING
    await session.commit()

    await pipeline(
        FakeLLM({FitAssessment: good_assessment(score=20)}), session=session, rescore=True
    ).run([ListSource("greenhouse", [job("acme:1")])])
    session.expire_all()
    row = await session.scalar(select(Opportunity))
    assert row is not None
    assert row.status is OpportunityStatus.APPLYING
    assert row.fit_score is not None and row.fit_score < 70
    assert row.discard_reason is not None


@pytest.mark.postgres
async def test_run_records_compliance_and_quarantine(session: AsyncSession) -> None:
    from chimera.db.models import Opportunity

    llm = FakeLLM({SolicitationRequirements: REQS, FitAssessment: good_assessment()})
    items = [
        notice(),
        notice(
            external_id="cui1",
            attachments=[Attachment(name="spec.pdf", text="CUI\nSpecification")],
        ),
        notice(external_id="fcl1", text="A Secret facility clearance is required."),
    ]
    result = await pipeline(llm, session=session, creds=credentials()).run(
        [ListSource("sam_gov", items)]
    )
    assert result.persisted == 3
    assert result.quarantined == 1 and result.manual_review == 1
    assert result.shortlisted == 1 and result.discarded == 1

    rows = {r.external_id: r for r in await session.scalars(select(Opportunity))}
    ok = rows["abc123"]
    assert ok.compliance_decision is not None and ok.compliance_decision["eligible"]
    assert ok.compliance_decision["requirements"]["set_aside"] == "SMALL_BUSINESS"
    cui = rows["cui1"]
    assert cui.status is OpportunityStatus.NEW
    assert cui.compliance_decision is not None and cui.compliance_decision["quarantined"]
    assert [a["name"] for a in cui.raw["_chimera"]["attachments"]] == ["spec.pdf"]
    assert "Specification" not in str(cui.raw)
    fcl = rows["fcl1"]
    assert fcl.status is OpportunityStatus.DISCARDED
    assert fcl.discard_reason is not None and "HARD STOP" in fcl.discard_reason
    assert fcl.fit_score is None


@pytest.mark.postgres
async def test_llm_failure_is_not_persisted_so_the_next_run_retries(
    session: AsyncSession,
) -> None:
    from chimera.db.models import Opportunity

    llm = FakeLLM({FitAssessment: LLMError("rate limited")})
    result = await pipeline(llm, session=session).run([ListSource("greenhouse", [job()])])
    assert result.persisted == 0
    assert result.errors and "rate limited" in result.errors[0]
    assert (await session.scalar(select(Opportunity))) is None
