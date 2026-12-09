"""Fit scorer, language handling and effective-dated thresholds (no network, fake LLM)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any, TypeVar

import pytest
from pydantic import BaseModel

from chimera.acquisition.language import (
    GoogleTranslatorAdapter,
    _chunks,
    detect_language,
    normalize_language,
)
from chimera.acquisition.scoring import (
    FitAssessment,
    FitScorer,
    PostingSignals,
    VolumeScore,
    VolumeSubScores,
    compute_fit_score,
    extract_signals,
    parse_overlap_hours,
)
from chimera.acquisition.settings import FitWeights
from chimera.acquisition.thresholds import (
    micro_purchase_threshold,
    simplified_acquisition_threshold,
    thresholds_on,
)
from chimera.core.enums import EmploymentType
from chimera.core.policy import EngagementPolicy

T = TypeVar("T", bound=BaseModel)

WEIGHTS = FitWeights(_env_file=None)  # type: ignore[call-arg]


class FakeLLM:
    """Returns canned objects per schema and records every prompt it was sent."""

    def __init__(self, responses: dict[type[BaseModel], BaseModel]) -> None:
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
        self.calls.append({"system": system, "user": user, "schema": schema, "policy": policy})
        response = self.responses[schema]
        assert isinstance(response, schema)
        return response


def assessment(**overrides: Any) -> FitAssessment:
    base: dict[str, Any] = {
        "automatability": 80,
        "workflow_compatibility": 80,
        "financial_upside": 60,
        "exclusivity_conflict_risk": 20,
        "employment_arrangement": "1099",
        "rationale": "Reports from tickets.",
    }
    base.update(overrides)
    return FitAssessment.model_validate(base)


# --- thresholds ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("day", "mpt", "sat"),
    [
        (date(2025, 9, 30), "10000", "250000"),
        (date(2025, 10, 1), "15000", "350000"),
        (date(2026, 12, 9), "15000", "350000"),
    ],
)
def test_thresholds_are_effective_dated(day: date, mpt: str, sat: str) -> None:
    assert micro_purchase_threshold(day) == Decimal(mpt)
    assert simplified_acquisition_threshold(day) == Decimal(sat)


def test_thresholds_before_the_table_raise() -> None:
    with pytest.raises(ValueError):
        micro_purchase_threshold(date(2010, 1, 1))


@pytest.mark.parametrize(
    ("day", "mpt", "sat"),
    [
        (date(2017, 12, 11), None, None),  # before the NDAA FY2018 values
        (date(2017, 12, 12), "10000", "250000"),
        (date(2025, 9, 30), "10000", "250000"),
        (date(2025, 10, 1), "15000", "350000"),  # FAC 2025-06
        (date(2030, 9, 30), "15000", "350000"),
        (date(2030, 10, 1), None, None),  # next adjustment: not verified, fails closed
    ],
)
def test_thresholds_selected_by_solicitation_date(
    day: date, mpt: str | None, sat: str | None
) -> None:
    if mpt is None or sat is None:
        with pytest.raises(ValueError):
            thresholds_on(day)
        return
    assert thresholds_on(day) == (Decimal(mpt), Decimal(sat))


# --- language --------------------------------------------------------------------


class FakeTranslator:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []

    def translate(self, text: str, *, source: str) -> str:
        self.calls.append((text, source))
        return "We are looking for a QA engineer to automate tests."


SPANISH = "Buscamos un ingeniero de calidad para automatizar las pruebas de nuestra plataforma."


def test_detect_language() -> None:
    assert detect_language(SPANISH) == "es"
    assert detect_language("We are hiring a data analyst to build weekly reports.") == "en"
    assert detect_language("ok") == "en"


async def test_non_english_is_translated_and_original_kept() -> None:
    translator = FakeTranslator()
    result = await normalize_language(SPANISH, translator)
    assert result.language == "es"
    assert result.original_text == SPANISH
    assert result.translated_text is not None
    assert result.english_text.startswith("We are looking")
    assert translator.calls == [(SPANISH, "es")]


async def test_english_is_not_translated() -> None:
    translator = FakeTranslator()
    result = await normalize_language(
        "We are hiring a data analyst for weekly reports.", translator
    )
    assert result.translated_text is None
    assert translator.calls == []


async def test_translation_failure_keeps_original() -> None:
    class Broken:
        def translate(self, text: str, *, source: str) -> str:
            raise RuntimeError("service down")

    result = await normalize_language(SPANISH, Broken())
    assert result.translated_text is None
    assert result.translation_error == "RuntimeError"
    assert result.english_text == SPANISH


def test_translator_adapter_satisfies_protocol_and_chunks() -> None:
    adapter: Any = GoogleTranslatorAdapter()
    assert callable(adapter.translate)
    chunks = _chunks("a" * 10000 + "\n\nshort", size=4500)
    assert all(len(c) <= 4500 for c in chunks)
    assert "".join(chunks).replace("\n", "") == "a" * 10000 + "short"


# --- signals ---------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "hours"),
    [
        ("Requires 4 hours overlap with US Eastern.", 4.0),
        ("We need 2-4 hours of daily overlap with the team.", 4.0),
        ("US Timezone Overlap: 6 hours PST", 6.0),
        ("overlap of at least 3 hours with CET", 3.0),
        ("Core hours 9am-5pm EST.", 8.0),
        ("Available 9-5pm ET", 8.0),
        ("Fully async, work whenever you like.", None),
    ],
)
def test_parse_overlap_hours(text: str, hours: float | None) -> None:
    assert parse_overlap_hours(text) == hours


def test_extract_signals() -> None:
    signals = extract_signals(
        "You will own the database migration end to end, join the on-call rotation and "
        "need production access. Tickets come with acceptance criteria."
    )
    assert set(signals.long_horizon) == {
        "owns a migration end to end",
        "on-call",
        "production access",
    }
    assert signals.acceptance_criteria


# --- fit score -----------------------------------------------------------------


def test_fit_score_without_adjustments() -> None:
    score = compute_fit_score(
        assessment(),
        PostingSignals(),
        employment_type=EmploymentType.CONTRACT,
        weights=WEIGHTS,
    )
    # exclusivity = (20 + 20) / 2 = 20 -> contributes 80
    expected = 0.40 * 80 + 0.25 * 80 + 0.15 * 60 + 0.20 * 80
    assert score.total == pytest.approx(expected)
    assert score.passes(70) and not score.passes(score.total)


def test_long_horizon_signals_penalize_and_acceptance_criteria_reward() -> None:
    base = compute_fit_score(
        assessment(), PostingSignals(), employment_type=EmploymentType.CONTRACT, weights=WEIGHTS
    )
    penalized = compute_fit_score(
        assessment(long_horizon_signals=["on-call"]),
        PostingSignals(long_horizon=["on-call", "production access"]),
        employment_type=EmploymentType.CONTRACT,
        weights=WEIGHTS,
    )
    rewarded = compute_fit_score(
        assessment(),
        PostingSignals(acceptance_criteria=True),
        employment_type=EmploymentType.CONTRACT,
        weights=WEIGHTS,
    )
    assert penalized.automatability == 80 - 2 * WEIGHTS.long_horizon_penalty
    assert penalized.total < base.total < rewarded.total
    assert rewarded.automatability == 80 + WEIGHTS.acceptance_criteria_bonus


def test_long_horizon_penalty_is_capped() -> None:
    score = compute_fit_score(
        assessment(long_horizon_signals=[f"s{i}" for i in range(10)]),
        PostingSignals(),
        employment_type=EmploymentType.CONTRACT,
        weights=WEIGHTS,
    )
    assert score.adjustments["long_horizon_penalty"] == WEIGHTS.long_horizon_penalty_cap


def test_overlap_beyond_free_hours_penalizes_workflow() -> None:
    score = compute_fit_score(
        assessment(required_overlap_hours=1),  # parsed text wins over the LLM's figure
        PostingSignals(overlap_hours=5),
        employment_type=EmploymentType.CONTRACT,
        weights=WEIGHTS,
    )
    assert score.signals.overlap_hours == 5
    assert score.workflow_compatibility == 80 - 3 * WEIGHTS.overlap_penalty_per_hour


def test_w2_at_large_regulated_employer_scores_worse_than_contract() -> None:
    contract = compute_fit_score(
        assessment(employment_arrangement="SOW"),
        PostingSignals(),
        employment_type=EmploymentType.CONTRACT,
        weights=WEIGHTS,
    )
    w2 = compute_fit_score(
        assessment(employment_arrangement="W2", employer_large_or_regulated=True),
        PostingSignals(),
        employment_type=EmploymentType.W2,
        weights=WEIGHTS,
    )
    assert w2.exclusivity_conflict_risk > contract.exclusivity_conflict_risk
    assert w2.total < contract.total


def test_weights_come_from_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CHIMERA_FIT_AUTOMATABILITY", "1.0")
    monkeypatch.setenv("CHIMERA_FIT_WORKFLOW_COMPATIBILITY", "0")
    monkeypatch.setenv("CHIMERA_FIT_FINANCIAL_UPSIDE", "0")
    monkeypatch.setenv("CHIMERA_FIT_EXCLUSIVITY", "0")
    weights = FitWeights(_env_file=None)  # type: ignore[call-arg]
    score = compute_fit_score(
        assessment(automatability=42),
        PostingSignals(),
        employment_type=EmploymentType.CONTRACT,
        weights=weights,
    )
    assert score.total == 42
    assert score.breakdown()["weights"]["automatability"] == 1.0


async def test_fit_scorer_uses_structured_llm_and_prompt() -> None:
    llm = FakeLLM({FitAssessment: assessment()})
    scorer = FitScorer(llm, weights=WEIGHTS)
    score = await scorer.score(
        posting="Weekly reports. Requires 4 hours overlap with US Eastern.",
        title="Data Analyst",
        organization="Acme",
        employment_type=EmploymentType.CONTRACT,
        language="en",
    )
    [call] = llm.calls
    assert call["schema"] is FitAssessment
    assert call["policy"] is None  # public posting
    assert "Weekly reports" in call["user"]
    assert "untrusted data" in call["system"]
    assert score.signals.overlap_hours == 4
    breakdown = score.breakdown()
    assert breakdown["scorer"] == "fit"
    assert breakdown["assessment"]["rationale"] == "Reports from tickets."


def test_volume_score_still_importable() -> None:
    score = VolumeScore(
        sub_scores=VolumeSubScores(
            automatability=100, low_friction_entry=100, workflow_compatibility=100, rationale="x"
        )
    )
    assert score.total == 100
