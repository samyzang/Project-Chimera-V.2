"""Opportunity scoring.

:class:`FitScore` (see ``prompts/acquisition/fit_scorer.md``) is the current
scorer: four dimensions (automatability, workflow compatibility, financial
upside, exclusivity/conflict risk) with deterministic adjustments and weights
from settings. :class:`VolumeScore` is the original Volume Scorer, kept for
backward compatibility. In both, the LLM produces sub-scores and the weighting
and threshold are applied here in code so they stay deterministic and auditable.
"""

from __future__ import annotations

import re
from typing import Any, Final, Literal

from pydantic import BaseModel, Field, computed_field

from chimera.acquisition.settings import FitWeights, get_fit_weights
from chimera.core.enums import EmploymentType
from chimera.core.llm import StructuredLLM
from chimera.core.prompts import PromptLoader, get_prompt_loader

WEIGHT_AUTOMATABILITY: Final = 0.50
WEIGHT_LOW_FRICTION: Final = 0.30
WEIGHT_WORKFLOW: Final = 0.20


class VolumeSubScores(BaseModel):
    """Sub-scores returned by the LLM, each 0-100, with the evidence behind them."""

    automatability: float = Field(ge=0, le=100)
    low_friction_entry: float = Field(ge=0, le=100)
    workflow_compatibility: float = Field(ge=0, le=100)
    rationale: str = Field(description="Short justification citing the posting text.")


class VolumeScore(BaseModel):
    """Final weighted score for one opportunity (legacy; use :class:`FitScore`)."""

    sub_scores: VolumeSubScores

    @computed_field  # type: ignore[prop-decorator]
    @property
    def total(self) -> float:
        s = self.sub_scores
        raw = (
            WEIGHT_AUTOMATABILITY * s.automatability
            + WEIGHT_LOW_FRICTION * s.low_friction_entry
            + WEIGHT_WORKFLOW * s.workflow_compatibility
        )
        return round(raw, 2)

    def passes(self, threshold: float) -> bool:
        """True if the score is strictly above ``threshold`` (the spec says '>85')."""
        return self.total > threshold


# --- Fit scorer ---------------------------------------------------------------

FIT_SCORER_VERSION: Final = 1


class FitAssessment(BaseModel):
    """What the LLM reads from a posting. Sub-scores are 0-100."""

    automatability: float = Field(
        ge=0, le=100, description="How much of the work AI agents could draft for human review."
    )
    workflow_compatibility: float = Field(
        ge=0, le=100, description="How asynchronous and output-measured the work is."
    )
    financial_upside: float = Field(
        ge=0, le=100, description="Pay relative to the effort, from stated compensation."
    )
    exclusivity_conflict_risk: float = Field(
        ge=0,
        le=100,
        description="Risk that the engagement forbids or detects concurrent work (high = bad).",
    )
    employment_arrangement: Literal["W2", "1099", "B2B", "SOW", "UNKNOWN"] = "UNKNOWN"
    employer_large_or_regulated: bool = Field(
        default=False,
        description="Large employer or regulated industry (finance, health, defense, government).",
    )
    long_horizon_signals: list[str] = Field(
        default_factory=list,
        description="Phrases such as on-call duty, owning a migration end to end, production "
        "access or stakeholder management.",
    )
    has_acceptance_criteria: bool = Field(
        default=False,
        description="Work arrives as tickets or deliverables with acceptance criteria.",
    )
    required_overlap_hours: float | None = Field(
        default=None, ge=0, le=24, description="Explicit daily time-zone overlap required, if any."
    )
    rationale: str = Field(description="Short justification citing the posting text.")


class PostingSignals(BaseModel):
    """Signals found in the posting text by deterministic patterns."""

    long_horizon: list[str] = Field(default_factory=list)
    acceptance_criteria: bool = False
    overlap_hours: float | None = None


_LONG_HORIZON: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("on-call", re.compile(r"\bon[- ]call\b|\bpager(duty)?\b", re.I)),
    (
        "owns a migration end to end",
        re.compile(
            r"\bown\w*\b[^.\n]{0,60}\bmigration\b|\bmigration\b[^.\n]{0,40}end[- ]to[- ]end", re.I
        ),
    ),
    ("end-to-end ownership", re.compile(r"\bend[- ]to[- ]end ownership\b", re.I)),
    ("production access", re.compile(r"\bproduction (access|support|environments?)\b", re.I)),
    ("stakeholder management", re.compile(r"\bstakeholder (management|alignment)\b", re.I)),
)
_ACCEPTANCE = re.compile(
    r"\bacceptance criteria\b|\bdefinition of done\b|"
    r"\bwell[- ]defined (tickets|tasks|deliverables)\b",
    re.I,
)
_NUM = r"(\d+(?:\.\d+)?)"
_OVERLAP_TAIL = r"\s*(?:\+\s*)?hours?\s+(?:of\s+)?(?:daily\s+)?(?:time\s*zone\s+)?overlap"
_OVERLAP_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(_NUM + r"\s*(?:-|to|\u2013)\s*" + _NUM + _OVERLAP_TAIL, re.I),
    re.compile(_NUM + _OVERLAP_TAIL, re.I),
    re.compile(r"overlap[:\s]+(?:of\s+)?(?:at\s+least\s+)?" + _NUM + r"\s*(?:\+\s*)?hours?", re.I),
)
_CORE_HOURS = re.compile(
    r"\b(\d{1,2})(?::\d\d)?\s*(am|pm)?\s*(?:-|to|\u2013)\s*(\d{1,2})(?::\d\d)?\s*(am|pm)\s*"
    r"\(?(?:[ECMP][SD]?T|UTC|GMT|CET|CEST|BST|IST)\b",
    re.I,
)


def _clock(hour: int, meridiem: str | None) -> int:
    if meridiem is None:
        return hour
    hour %= 12
    return hour + 12 if meridiem.lower() == "pm" else hour


def parse_overlap_hours(text: str) -> float | None:
    """Largest explicit daily overlap requirement in ``text`` (fixed hours count fully)."""
    found: list[float] = []
    for pattern in _OVERLAP_PATTERNS:
        for match in pattern.finditer(text):
            found.append(max(float(g) for g in match.groups() if g is not None))
    for m in _CORE_HOURS.finditer(text):
        end_meridiem = m.group(4)
        start = _clock(int(m.group(1)), m.group(2) or end_meridiem)
        end = _clock(int(m.group(3)), end_meridiem)
        if m.group(2) is None and start >= end:  # "9-5pm" means 9am to 5pm
            start = _clock(int(m.group(1)), "am")
        if end > start:
            found.append(float(end - start))
    hours = [h for h in found if 0 < h <= 24]
    return max(hours, default=None)


def extract_signals(text: str) -> PostingSignals:
    """Deterministic long-horizon, acceptance-criteria and overlap signals."""
    return PostingSignals(
        long_horizon=[label for label, pattern in _LONG_HORIZON if pattern.search(text)],
        acceptance_criteria=bool(_ACCEPTANCE.search(text)),
        overlap_hours=parse_overlap_hours(text),
    )


def exclusivity_baseline(employment_type: EmploymentType, assessment: FitAssessment) -> float:
    """Rule-based exclusivity/conflict risk: W-2 at a large or regulated employer is worst."""
    arrangement = assessment.employment_arrangement
    if employment_type is not EmploymentType.W2 or arrangement in ("1099", "B2B", "SOW"):
        return 20.0
    if assessment.employer_large_or_regulated:
        return 85.0
    return 50.0 if arrangement == "UNKNOWN" else 60.0


def _clamp(value: float) -> float:
    return max(0.0, min(100.0, value))


class FitScore(BaseModel):
    """Final fit score for one opportunity, with every input needed to refit the weights."""

    assessment: FitAssessment
    signals: PostingSignals
    weights: dict[str, float]
    automatability: float
    workflow_compatibility: float
    financial_upside: float
    exclusivity_conflict_risk: float
    adjustments: dict[str, float]
    total: float = Field(ge=0, le=100)

    def passes(self, threshold: float) -> bool:
        """True if the score is strictly above ``threshold``."""
        return self.total > threshold

    def breakdown(self) -> dict[str, Any]:
        """JSON-ready record for ``Opportunity.score_breakdown``."""
        return {"scorer": "fit", "version": FIT_SCORER_VERSION, **self.model_dump(mode="json")}


def compute_fit_score(
    assessment: FitAssessment,
    signals: PostingSignals,
    *,
    employment_type: EmploymentType,
    weights: FitWeights,
) -> FitScore:
    """Apply deterministic adjustments and the configured weights to the LLM's assessment.

    * automatability loses ``long_horizon_penalty`` per long-horizon signal (capped)
      and gains ``acceptance_criteria_bonus`` when work has acceptance criteria;
    * workflow compatibility loses ``overlap_penalty_per_hour`` for each required
      overlap hour beyond ``overlap_free_hours``;
    * exclusivity risk averages the LLM's view with :func:`exclusivity_baseline`
      and counts as ``100 - risk``.
    """
    long_horizon = sorted({*signals.long_horizon, *assessment.long_horizon_signals})
    long_penalty = min(
        weights.long_horizon_penalty_cap, weights.long_horizon_penalty * len(long_horizon)
    )
    ac_bonus = (
        weights.acceptance_criteria_bonus
        if signals.acceptance_criteria or assessment.has_acceptance_criteria
        else 0.0
    )
    overlap = signals.overlap_hours
    if overlap is None:
        overlap = assessment.required_overlap_hours
    overlap_penalty = weights.overlap_penalty_per_hour * max(
        0.0, (overlap or 0.0) - weights.overlap_free_hours
    )
    automatability = _clamp(assessment.automatability - long_penalty + ac_bonus)
    workflow = _clamp(assessment.workflow_compatibility - overlap_penalty)
    exclusivity = _clamp(
        (assessment.exclusivity_conflict_risk + exclusivity_baseline(employment_type, assessment))
        / 2
    )
    w = {
        "automatability": weights.automatability,
        "workflow_compatibility": weights.workflow_compatibility,
        "financial_upside": weights.financial_upside,
        "exclusivity": weights.exclusivity,
    }
    weight_sum = sum(w.values()) or 1.0
    raw = (
        w["automatability"] * automatability
        + w["workflow_compatibility"] * workflow
        + w["financial_upside"] * assessment.financial_upside
        + w["exclusivity"] * (100.0 - exclusivity)
    ) / weight_sum
    return FitScore(
        assessment=assessment,
        signals=signals.model_copy(update={"long_horizon": long_horizon, "overlap_hours": overlap}),
        weights=dict(weights.model_dump()),
        automatability=round(automatability, 2),
        workflow_compatibility=round(workflow, 2),
        financial_upside=round(assessment.financial_upside, 2),
        exclusivity_conflict_risk=round(exclusivity, 2),
        adjustments={
            "long_horizon_penalty": long_penalty,
            "acceptance_criteria_bonus": ac_bonus,
            "overlap_penalty": overlap_penalty,
        },
        total=round(_clamp(raw), 2),
    )


class FitScorer:
    """Scores public postings with the LLM plus deterministic adjustments.

    Postings are public data, so no engagement policy applies. Never pass
    quarantined (CUI-marked) text.
    """

    def __init__(
        self,
        llm: StructuredLLM,
        *,
        weights: FitWeights | None = None,
        loader: PromptLoader | None = None,
    ) -> None:
        self._llm = llm
        self._weights = weights or get_fit_weights()
        self._loader = loader or get_prompt_loader()

    async def score(
        self,
        *,
        posting: str,
        title: str,
        organization: str | None,
        employment_type: EmploymentType,
        language: str,
    ) -> FitScore:
        assessment = await self._llm.generate(
            system=self._loader.render("acquisition/system"),
            user=self._loader.render(
                "acquisition/fit_scorer",
                title=title,
                organization=organization or "unknown",
                employment_type=employment_type.value,
                language=language,
                posting=posting,
            ),
            schema=FitAssessment,
        )
        return compute_fit_score(
            assessment,
            extract_signals(posting),
            employment_type=employment_type,
            weights=self._weights,
        )
