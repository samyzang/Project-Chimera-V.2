"""Calibrated, risk-controlled review gate (replaces the flat 90% confidence gate).

Target event: a draft is *ready* when the human approves it without a material
edit. For each draft we collect features (self-confidence, optional sample
agreement, optional verifier score, memory precedent) and reduce them to a
monotone raw score. Per task type:

1. An isotonic calibrator (pool-adjacent-violators) maps the raw score to an
   estimated P(ready). It is shown to the reviewer; it does not set the threshold.
2. The threshold is chosen Learn-then-Test style over a fixed grid on the raw
   score: a threshold is certified when the Clopper-Pearson upper bound on the
   error rate among labelled items at or above it is <= ``target_error`` at
   level ``delta / len(grid)`` (Bonferroni); the smallest certified one is used.
   With probability at least ``1 - delta`` the error rate of items routed as
   ready is <= target.

Until a task type has ``min_labels`` labels, every draft is NEEDS_HUMAN. A random
audit sample of drafts that pass stays flagged, so unbiased labels keep coming.

"Ready" only means "queued as ready for review". Every draft still goes through
a human approval; nothing here can send anything.
"""

from __future__ import annotations

import bisect
import difflib
import math
import random
import re
from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from chimera.core.enums import ApprovalStatus, TaskStatus
from chimera.db.models import Approval, TaskQueue
from chimera.execution_env.settings import ExecutionSettings


class Route(StrEnum):
    READY_FOR_REVIEW = "READY_FOR_REVIEW"
    NEEDS_HUMAN = "NEEDS_HUMAN"


ROUTE_TO_STATUS = {
    Route.READY_FOR_REVIEW: TaskStatus.AWAITING_APPROVAL,
    Route.NEEDS_HUMAN: TaskStatus.NEEDS_HUMAN,
}


class DraftFeatures(BaseModel):
    """Signals about one draft. Each is only a feature; none is trusted on its own."""

    self_confidence: float = Field(ge=0, le=1)
    sample_agreement: float | None = Field(default=None, ge=0, le=1)
    verifier_score: float | None = Field(default=None, ge=0, le=1)
    memory_precedent: bool = False

    @classmethod
    def from_mapping(cls, data: dict[str, Any]) -> DraftFeatures:
        return cls.model_validate(
            {k: data[k] for k in cls.model_fields if k in data and data[k] is not None}
        )


def raw_score(features: DraftFeatures, precedent_bonus: float) -> float:
    """Monotone combination of the available signals, in [0, 1]."""
    signals = [features.self_confidence]
    signals += [s for s in (features.sample_agreement, features.verifier_score) if s is not None]
    score = sum(signals) / len(signals)
    if features.memory_precedent:
        score += precedent_bonus * (1 - score)
    return min(1.0, max(0.0, score))


# --- statistics -------------------------------------------------------------


def _binom_cdf(k: int, n: int, p: float) -> float:
    """P(X <= k) for X ~ Binomial(n, p)."""
    if p <= 0:
        return 1.0
    if p >= 1:
        return 1.0 if k >= n else 0.0
    log_p, log_q = math.log(p), math.log1p(-p)
    total = 0.0
    for i in range(k + 1):
        log_term = (
            math.lgamma(n + 1)
            - math.lgamma(i + 1)
            - math.lgamma(n - i + 1)
            + i * log_p
            + (n - i) * log_q
        )
        total += math.exp(log_term)
    return min(1.0, total)


def clopper_pearson_upper(errors: int, n: int, delta: float) -> float:
    """One-sided (1 - delta) Clopper-Pearson upper bound on a binomial rate."""
    if n <= 0:
        return 1.0
    if errors >= n:
        return 1.0
    lo, hi = errors / n, 1.0
    for _ in range(80):
        mid = (lo + hi) / 2
        if _binom_cdf(errors, n, mid) > delta:
            lo = mid
        else:
            hi = mid
    return hi


def fit_isotonic(scores: Sequence[float], labels: Sequence[bool]) -> IsotonicCalibrator:
    """Pool-adjacent-violators fit of a non-decreasing step function."""
    pairs = sorted(zip(scores, labels, strict=True), key=lambda p: p[0])
    blocks: list[list[float]] = []  # [sum_y, weight, min_x]
    for x, y in pairs:
        blocks.append([float(y), 1.0, x])
        while len(blocks) > 1 and blocks[-2][0] / blocks[-2][1] > blocks[-1][0] / blocks[-1][1]:
            y2, w2, _ = blocks.pop()
            blocks[-1][0] += y2
            blocks[-1][1] += w2
    return IsotonicCalibrator(
        thresholds=[b[2] for b in blocks], values=[b[0] / b[1] for b in blocks]
    )


@dataclass(frozen=True)
class IsotonicCalibrator:
    thresholds: list[float]
    values: list[float]

    def predict(self, score: float) -> float:
        i = bisect.bisect_right(self.thresholds, score) - 1
        return self.values[max(i, 0)]


THRESHOLD_GRID: tuple[float, ...] = tuple(round(i * 0.05, 2) for i in range(20))


def choose_threshold(
    scores: Sequence[float],
    labels: Sequence[bool],
    *,
    target_error: float,
    delta: float,
    grid: Sequence[float] = THRESHOLD_GRID,
) -> tuple[float | None, float | None]:
    """Learn-then-Test threshold on the raw score.

    Each grid threshold is a hypothesis "error rate at or above it > target",
    rejected when its Clopper-Pearson upper bound at level ``delta / len(grid)``
    (Bonferroni) is <= target. Every rejected threshold is then valid with
    probability >= ``1 - delta``; the smallest one is returned, so as many
    drafts as possible are queued as ready.

    Returns ``(threshold, error_upper_bound)``, or ``(None, None)`` when no
    threshold can be certified yet.
    """
    level = delta / len(grid)
    for threshold in sorted(grid):
        n = errors = 0
        for score, label in zip(scores, labels, strict=True):
            if score >= threshold:
                n += 1
                errors += 0 if label else 1
        bound = clopper_pearson_upper(errors, n, level)
        if bound <= target_error:
            return threshold, bound
    return None, None


# --- labels and decisions -------------------------------------------------


@dataclass(frozen=True)
class GateModel:
    """A fitted gate for one task type."""

    task_type: str
    n_labels: int
    calibrator: IsotonicCalibrator | None
    threshold: float | None
    error_bound: float | None


class RouteDecision(BaseModel):
    route: Route
    raw_score: float
    calibrated: float | None
    threshold: float | None
    error_bound: float | None
    n_labels: int
    audit: bool = False
    reason: str

    @property
    def status(self) -> TaskStatus:
        return ROUTE_TO_STATUS[self.route]


def fit_gate(
    task_type: str,
    scores: Sequence[float],
    labels: Sequence[bool],
    settings: ExecutionSettings,
) -> GateModel:
    n = len(scores)
    if n < settings.review_min_labels:
        return GateModel(task_type, n, None, None, None)
    threshold, bound = choose_threshold(
        scores, labels, target_error=settings.review_target_error, delta=settings.review_delta
    )
    return GateModel(task_type, n, fit_isotonic(scores, labels), threshold, bound)


def decide(
    model: GateModel,
    features: DraftFeatures,
    settings: ExecutionSettings,
    rng: random.Random | None = None,
) -> RouteDecision:
    """Route one draft. Defaults to NEEDS_HUMAN whenever anything is missing."""
    score = raw_score(features, settings.review_precedent_bonus)
    common: dict[str, Any] = {
        "raw_score": round(score, 6),
        "calibrated": (
            round(model.calibrator.predict(score), 6) if model.calibrator is not None else None
        ),
        "threshold": model.threshold,
        "error_bound": model.error_bound,
        "n_labels": model.n_labels,
    }
    if model.n_labels < settings.review_min_labels:
        reason = f"only {model.n_labels}/{settings.review_min_labels} labels for this task type"
        return RouteDecision(route=Route.NEEDS_HUMAN, reason=reason, **common)
    if model.threshold is None:
        reason = "no threshold meets the error target yet"
        return RouteDecision(route=Route.NEEDS_HUMAN, reason=reason, **common)
    if score < model.threshold:
        reason = f"score {score:.3f} below threshold {model.threshold:.3f}"
        return RouteDecision(route=Route.NEEDS_HUMAN, reason=reason, **common)
    if (rng or random.SystemRandom()).random() < settings.review_audit_rate:
        return RouteDecision(
            route=Route.NEEDS_HUMAN, audit=True, reason="random audit sample", **common
        )
    return RouteDecision(
        route=Route.READY_FOR_REVIEW,
        reason=f"queued as ready for review (error <= {settings.review_target_error:.0%} "
        f"at {1 - settings.review_delta:.0%} confidence); human approval still required",
        **common,
    )


def is_ready_label(task: TaskQueue) -> bool | None:
    """The calibration label: approved without a material edit. None if unlabelled."""
    if task.status is TaskStatus.REJECTED:
        return False
    if task.status in (TaskStatus.APPROVED, TaskStatus.EXECUTED) and task.material_edit is not None:
        return not task.material_edit
    return None


async def load_gate(
    session: AsyncSession, task_type: str, settings: ExecutionSettings
) -> GateModel:
    """Fit the gate for ``task_type`` from reviewed tasks of the current epoch."""
    rows = await session.scalars(
        select(TaskQueue)
        .where(
            TaskQueue.task_type == task_type,
            TaskQueue.calibration_features.is_not(None),
            TaskQueue.calibration_features["epoch"].astext == settings.review_calibration_epoch,
            or_(
                TaskQueue.status == TaskStatus.REJECTED,
                TaskQueue.status.in_([TaskStatus.APPROVED, TaskStatus.EXECUTED])
                & TaskQueue.material_edit.is_not(None),
            ),
        )
        .order_by(TaskQueue.updated_at.desc())
        .limit(settings.review_max_labels)
    )
    scores: list[float] = []
    labels: list[bool] = []
    for task in rows:
        label = is_ready_label(task)
        try:
            feats = DraftFeatures.from_mapping(task.calibration_features or {})
        except ValueError:
            continue
        if label is None:
            continue
        scores.append(raw_score(feats, settings.review_precedent_bonus))
        labels.append(label)
    return fit_gate(task_type, scores, labels, settings)


# --- material edits -------------------------------------------------------

_WS = re.compile(r"\s+")


def _normalise(text: str) -> str:
    return _WS.sub(" ", text).strip().casefold()


def edit_similarity(original: str, edited: str) -> float:
    """Normalised similarity ratio in [0, 1] (1 means unchanged up to case/whitespace)."""
    a, b = _normalise(original), _normalise(edited)
    if a == b:
        return 1.0
    return difflib.SequenceMatcher(None, a, b, autojunk=False).ratio()


def is_material_edit(original: str, edited: str, min_similarity: float) -> bool:
    return edit_similarity(original, edited) < min_similarity


# --- applying the gate to a task ------------------------------------------

ROUTABLE = (
    TaskStatus.PENDING,
    TaskStatus.RUNNING,
    TaskStatus.AWAITING_APPROVAL,
    TaskStatus.NEEDS_HUMAN,
)
DEFAULT_TASK_TYPE = "default"


def features_for(task: TaskQueue) -> DraftFeatures:
    """Features from the task's calibration features or its ``AgentOutput``.

    A draft without a usable self-confidence scores 0, so it is flagged.
    """
    data = {**(task.output_data or {}), **(task.calibration_features or {})}
    try:
        return DraftFeatures.from_mapping(data)
    except ValueError:
        return DraftFeatures(self_confidence=0.0)


async def route_task(
    session: AsyncSession,
    task: TaskQueue,
    settings: ExecutionSettings,
    rng: random.Random | None = None,
) -> RouteDecision | None:
    """Apply the gate to a finished draft and update the task and its pending approvals.

    Returns None (and changes nothing) when the task was already decided.
    The caller commits.
    """
    if task.status not in ROUTABLE:
        return None
    features = features_for(task)
    model = await load_gate(session, task.task_type or DEFAULT_TASK_TYPE, settings)
    decision = decide(model, features, settings, rng)
    confidence = decision.calibrated if decision.calibrated is not None else decision.raw_score
    task.confidence_score = confidence
    task.calibration_features = {
        **features.model_dump(),
        "epoch": settings.review_calibration_epoch,
        "raw_score": decision.raw_score,
        "route": decision.route.value,
        "audit": decision.audit,
        "threshold": decision.threshold,
        "n_labels": decision.n_labels,
    }
    pending = list(
        await session.scalars(
            select(Approval).where(
                Approval.task_id == task.id, Approval.status == ApprovalStatus.PENDING
            )
        )
    )
    hard_flag = False
    for approval in pending:
        # Reasons the swarm itself raised (a clarification request, a failed
        # verifier, no confidence at all) are kept; the gate never clears them.
        graph_needs_human = bool(
            approval.payload.get("graph_needs_human", approval.payload.get("needs_human"))
        )
        graph_reason = str(approval.payload.get("graph_reason", approval.payload.get("reason", "")))
        hard_flag = hard_flag or graph_needs_human
        reasons = [r for r in (graph_reason if graph_needs_human else "", decision.reason) if r]
        approval.payload = {
            **approval.payload,
            "graph_needs_human": graph_needs_human,
            "graph_reason": graph_reason,
            "confidence": confidence,
            "needs_human": graph_needs_human or decision.route is Route.NEEDS_HUMAN,
            "reason": "; ".join(reasons),
        }
    task.status = TaskStatus.NEEDS_HUMAN if hard_flag else decision.status
    return decision
