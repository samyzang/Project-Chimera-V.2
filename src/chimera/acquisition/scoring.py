"""Chimera Volume Scorer: weighted 0-100 score biased toward automatable, async roles.

The LLM produces the three sub-scores (see ``prompts/acquisition/volume_scorer.md``);
the weighting and the threshold are applied here in code so they stay
deterministic and auditable.
"""

from __future__ import annotations

from typing import Final

from pydantic import BaseModel, Field, computed_field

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
    """Final weighted score for one opportunity."""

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
