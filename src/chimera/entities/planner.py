"""Deterministic entity planner: which entity should an opportunity use?

No LLM is involved. The rules (``entities_and_formation.md`` sections 1, 5 and 8):

* A W-2 job is employment: no entity.
* Default: REUSE an ACTIVE entity in good standing.
* Escalate only as needed: a DBA for a new brand, then foreign qualification
  for on-site or in-state work in a state where the entity is not qualified.
  Remote work alone does not trigger foreign qualification (recorded as an
  assumption).
* NEW_ENTITY only for an allowlisted reason (LIABILITY_SEGREGATION,
  CLIENT_REQUIRES_SEPARATE_ENTITY, NO_ENTITY_YET). Forbidden purposes fail
  closed (BLOCKED). A new entity inherits no certification, set-aside, past
  performance or clearance.
* GovCon: a new entity needs SAM registration; if the response deadline is
  sooner than the SAM lead time, the plan says so and recommends the existing
  registered entity or no-bid.
* At most ``max_new_entities_per_month`` new entities.
* An entity not in good standing is fixed, not replaced.
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime
from decimal import Decimal

from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from chimera.core.enums import EmploymentType
from chimera.db.models import LegalEntity, Opportunity
from chimera.entities.enums import (
    BusinessReason,
    EntityActionKind,
    EntityOrigin,
    EntityStatus,
    PlanDecision,
)
from chimera.entities.errors import ForbiddenEntityReasonError
from chimera.entities.reasons import NEW_ENTITY_INHERITS_NOTHING, validate_new_entity_reason
from chimera.entities.settings import EntitiesSettings, get_entities_settings
from chimera.entities.standing import overdue_deadlines, standing_reasons
from chimera.entities.states import STATE_RULES, read_performance

_CLOSED = (EntityStatus.DISSOLVED, EntityStatus.REJECTED)
_IN_PROGRESS = (
    EntityStatus.PROPOSED,
    EntityStatus.APPROVED,
    EntityStatus.FILING,
    EntityStatus.FORMED,
)
REMOTE_ASSUMPTION = (
    "Remote work alone is not treated as transacting business in the client's state, so "
    "no foreign qualification is planned for it. If the work needs on-site presence, "
    "an office or employees in another state, qualify there."
)


class PlanRequest(BaseModel):
    """Optional human input to the plan."""

    reason: str | None = Field(default=None, description="Requested new-entity reason code.")
    reason_text: str | None = Field(default=None, max_length=2000)
    dba_name: str | None = Field(default=None, max_length=255)
    entity_id: uuid.UUID | None = Field(default=None, description="Entity to prefer.")


class PlannedAction(BaseModel):
    kind: EntityActionKind
    entity_id: uuid.UUID | None = Field(description="None means the entity this plan proposes.")
    summary: str
    state: str | None = None
    name: str | None = Field(default=None, description="The assumed name, for a DBA.")
    cost_estimate: Decimal | None = None
    annual_cost: Decimal | None = None
    follow_on: bool = Field(
        default=False, description="Opened automatically once the previous step completes."
    )


class EntityPlan(BaseModel):
    opportunity_id: uuid.UUID
    decision: PlanDecision
    entity_id: uuid.UUID | None = None
    entity_name: str | None = None
    business_reason: BusinessReason | None = None
    reason_text: str | None = None
    target_state: str | None = None
    reasons: list[str] = Field(default_factory=list)
    assumptions: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    recommendation: str | None = None
    actions: list[PlannedAction] = Field(default_factory=list)
    cost_estimate: Decimal | None = None
    annual_carrying_cost: Decimal | None = None
    timeline_days: int | None = None
    sam_lead_time_ok: bool | None = None


def _state_costs(state: str, settings: EntitiesSettings) -> tuple[Decimal | None, Decimal | None]:
    """(one-time filing fee, yearly state cost + registered agent) for one state."""
    rule = STATE_RULES.get(state)
    if rule is None or rule.formation_fee is None or rule.annual_state_cost is None:
        return None, None
    return rule.formation_fee, rule.annual_state_cost + settings.registered_agent_annual_cost


def _sum(values: list[Decimal | None]) -> Decimal | None:
    if any(v is None for v in values):
        return None
    return sum((v for v in values if v is not None), Decimal(0))


async def new_entities_this_month(session: AsyncSession, today: date) -> int:
    start = datetime(today.year, today.month, 1, tzinfo=UTC)
    count = await session.scalar(
        select(func.count())
        .select_from(LegalEntity)
        .where(
            LegalEntity.origin == EntityOrigin.CHIMERA,
            LegalEntity.status != EntityStatus.REJECTED,
            LegalEntity.created_at >= start,
        )
    )
    return int(count or 0)


def _sam_lead_time(
    plan: EntityPlan, opportunity: Opportunity, today: date, settings: EntitiesSettings
) -> None:
    deadline = opportunity.response_deadline
    lead = settings.sam_lead_time_days
    if deadline is None:
        plan.sam_lead_time_ok = None
        plan.warnings.append(
            f"No response deadline on the solicitation; SAM registration takes about {lead} days."
        )
        return
    days_left = (deadline.date() - today).days
    plan.sam_lead_time_ok = days_left >= lead
    if not plan.sam_lead_time_ok:
        plan.warnings.append(
            f"The response deadline is in {days_left} days, sooner than the {lead}-day SAM "
            "registration lead time (UEI, CAGE, entity administrator, notarized letter)."
        )


async def plan_for_opportunity(
    session: AsyncSession,
    opportunity: Opportunity,
    *,
    request: PlanRequest | None = None,
    settings: EntitiesSettings | None = None,
    today: date | None = None,
) -> EntityPlan:
    """Decide the entity path for one opportunity. Read-only; never commits."""
    settings = settings or get_entities_settings()
    today = today or datetime.now(UTC).date()
    request = request or PlanRequest()
    plan = EntityPlan(opportunity_id=opportunity.id, decision=PlanDecision.REUSE)

    if opportunity.employment_type is EmploymentType.W2:
        plan.decision = PlanDecision.NO_ENTITY_NEEDED
        plan.reasons.append("A W-2 job is employment of the person; no entity is involved.")
        return plan

    perf = read_performance(opportunity.location, opportunity.raw)
    performance_state = None if perf.remote else perf.state
    if perf.remote:
        plan.assumptions.append(REMOTE_ASSUMPTION)
        if perf.state:
            plan.assumptions.append(
                f"The posting is remote but names {perf.state}; treated as remote."
            )
    elif perf.state is None:
        plan.assumptions.append(
            "The posting names no place of performance; assumed to be the entity's own state."
        )

    entities = list(
        (
            await session.scalars(
                select(LegalEntity)
                .where(LegalEntity.status.not_in(_CLOSED))
                .order_by(LegalEntity.created_at)
            )
        ).all()
    )

    if request.reason:
        try:
            reason = validate_new_entity_reason(request.reason, request.reason_text)
        except ForbiddenEntityReasonError as exc:
            plan.decision = PlanDecision.BLOCKED
            plan.reasons += [*exc.reasons, NEW_ENTITY_INHERITS_NOTHING]
            return plan
        if reason is BusinessReason.NO_ENTITY_YET and entities:
            plan.decision = PlanDecision.BLOCKED
            plan.reasons.append("NO_ENTITY_YET does not apply: the register already has entities.")
            return plan
        return await _new_entity_plan(
            session, plan, opportunity, reason, request, performance_state, settings, today
        )

    active = [e for e in entities if e.status is EntityStatus.ACTIVE]
    if not active:
        pending = [e for e in entities if e.status in _IN_PROGRESS]
        if pending:
            plan.decision = PlanDecision.BLOCKED
            plan.entity_id, plan.entity_name = pending[0].id, pending[0].legal_name
            plan.reasons.append(
                f"{pending[0].legal_name} is {pending[0].status.value}; finish setting it up "
                "(it becomes ACTIVE with a verified EIN and a verified bank account)."
            )
            return plan
        if entities:
            plan.decision = PlanDecision.BLOCKED
            plan.reasons.append("No entity in the register is ACTIVE.")
            return plan
        return await _new_entity_plan(
            session,
            plan,
            opportunity,
            BusinessReason.NO_ENTITY_YET,
            request,
            performance_state,
            settings,
            today,
        )

    problems: dict[uuid.UUID, list[str]] = {}
    for e in active:
        problems[e.id] = standing_reasons(e, await overdue_deadlines(session, e.id, today))
    good = [e for e in active if not problems[e.id]]
    if request.entity_id is not None:
        good = [e for e in good if e.id == request.entity_id]
    if not good:
        plan.decision = PlanDecision.BLOCKED
        for e in active:
            plan.reasons += problems[e.id]
        if request.entity_id is not None:
            plan.reasons.append(f"Entity {request.entity_id} is not ACTIVE and in good standing.")
        plan.reasons.append(
            "Restore good standing first; a new entity must not be formed to get around it."
        )
        return plan

    govcon = opportunity.employment_type is EmploymentType.GOVCON

    def preference(e: LegalEntity) -> tuple[int, int]:
        qualified = performance_state in {e.formation_state, *e.foreign_qualified_states}
        return (0 if (govcon and e.llc_profile_id) else 1, 0 if qualified else 1)

    entity = sorted(good, key=preference)[0]
    plan.entity_id, plan.entity_name = entity.id, entity.legal_name
    plan.reasons.append(f"Reuse {entity.legal_name}: ACTIVE and in good standing.")
    one_time: list[Decimal | None] = []
    yearly: list[Decimal | None] = []

    if request.dba_name and request.dba_name not in entity.dba_names:
        plan.decision = PlanDecision.DBA
        plan.actions.append(
            PlannedAction(
                kind=EntityActionKind.DBA,
                entity_id=entity.id,
                state=entity.formation_state,
                name=request.dba_name,
                summary=f"Register the assumed name {request.dba_name!r} for {entity.legal_name}",
            )
        )
        plan.reasons.append("A DBA gives a new brand with no new entity, shield or return.")
        plan.warnings.append("DBA fees vary by state or county and are not in Chimera's table.")
        one_time.append(None)

    qualified = {entity.formation_state, *entity.foreign_qualified_states}
    if performance_state and performance_state not in qualified:
        plan.decision = PlanDecision.FOREIGN_QUALIFY
        plan.target_state = performance_state
        _fee, annual = _state_costs(performance_state, settings)
        plan.actions.append(
            PlannedAction(
                kind=EntityActionKind.FOREIGN_QUALIFY,
                entity_id=entity.id,
                state=performance_state,
                summary=f"Foreign-qualify {entity.legal_name} in {performance_state}",
                annual_cost=annual,
            )
        )
        plan.reasons.append(
            f"Work is performed in {performance_state}, where {entity.legal_name} is not "
            "registered: qualify the existing entity rather than form a new one."
        )
        plan.warnings.append("Foreign-registration fees are not in Chimera's table; verify.")
        one_time.append(None)
        yearly.append(annual)

    if govcon and entity.llc_profile_id is None:
        plan.actions.append(
            PlannedAction(
                kind=EntityActionKind.SAM_REGISTRATION,
                entity_id=entity.id,
                summary=f"Register {entity.legal_name} in SAM.gov (the human is entity "
                "administrator)",
            )
        )
        _sam_lead_time(plan, opportunity, today, settings)
        if plan.sam_lead_time_ok is False:
            plan.recommendation = "No-bid: no entity will be registered in SAM in time."
    elif govcon:
        plan.sam_lead_time_ok = True

    if plan.actions:
        plan.cost_estimate = _sum(one_time)
        plan.annual_carrying_cost = _sum(yearly) if yearly else Decimal(0)
        plan.timeline_days = settings.formation_timeline_days
    else:
        plan.cost_estimate = Decimal(0)
        plan.annual_carrying_cost = Decimal(0)
        plan.timeline_days = 0
    return plan


async def _new_entity_plan(
    session: AsyncSession,
    plan: EntityPlan,
    opportunity: Opportunity,
    reason: BusinessReason,
    request: PlanRequest,
    performance_state: str | None,
    settings: EntitiesSettings,
    today: date,
) -> EntityPlan:
    plan.business_reason = reason
    plan.reason_text = request.reason_text
    made = await new_entities_this_month(session, today)
    if made >= settings.max_new_entities_per_month:
        plan.decision = PlanDecision.BLOCKED
        plan.reasons.append(
            f"New-entity limit reached: {made} this month (max "
            f"{settings.max_new_entities_per_month}, CHIMERA_ENTITIES_MAX_NEW_ENTITIES_PER_MONTH)."
        )
        return plan
    state = settings.home_state or performance_state
    if state is None:
        plan.decision = PlanDecision.BLOCKED
        plan.reasons.append(
            "No formation state: set CHIMERA_ENTITIES_HOME_STATE (forming at home is usually "
            "cheapest; another state means paying both)."
        )
        return plan

    plan.decision = PlanDecision.NEW_ENTITY
    plan.target_state = state
    plan.reasons.append(f"New entity for an allowlisted reason: {reason.value}.")
    if request.reason_text:
        plan.reasons.append(f"Stated purpose: {request.reason_text}")
    plan.warnings.append(NEW_ENTITY_INHERITS_NOTHING)
    plan.warnings.append(
        "SBA counts this entity together with every other entity you control "
        "(13 CFR 121.103); it does not change your size."
    )
    fee, annual = _state_costs(state, settings)
    one_time: list[Decimal | None] = [fee]
    yearly: list[Decimal | None] = [annual]
    if fee is None:
        plan.warnings.append(f"{state} fees are not in Chimera's table; verify with the state.")
    plan.actions.append(
        PlannedAction(
            kind=EntityActionKind.FORM,
            entity_id=None,
            state=state,
            summary=f"Form a single-member LLC in {state}",
            cost_estimate=fee,
            annual_cost=annual,
        )
    )
    if performance_state and performance_state != state:
        _fee, q_annual = _state_costs(performance_state, settings)
        one_time.append(None)
        yearly.append(q_annual)
        plan.actions.append(
            PlannedAction(
                kind=EntityActionKind.FOREIGN_QUALIFY,
                entity_id=None,
                state=performance_state,
                summary=f"Foreign-qualify the new entity in {performance_state}",
                annual_cost=q_annual,
            )
        )
    follow_on = [
        (EntityActionKind.EIN, "Apply for the EIN (the human is the responsible party; free)"),
        (EntityActionKind.OPEN_BANK_ACCOUNT, "Open the entity's own bank account (human KYC/KYB)"),
    ]
    timeline = settings.formation_timeline_days
    if opportunity.employment_type is EmploymentType.GOVCON:
        follow_on.append((EntityActionKind.SAM_REGISTRATION, "Register the new entity in SAM.gov"))
        timeline += settings.sam_lead_time_days
        _sam_lead_time(plan, opportunity, today, settings)
        if plan.sam_lead_time_ok is False:
            registered = await _registered_entity(session, today)
            plan.recommendation = (
                f"Bid with the existing SAM-registered entity {registered.legal_name}, or no-bid."
                if registered
                else "No-bid: the new entity cannot be registered in SAM before the deadline."
            )
    plan.actions += [
        PlannedAction(kind=k, entity_id=None, summary=s, follow_on=True) for k, s in follow_on
    ]
    plan.cost_estimate = _sum(one_time)
    plan.annual_carrying_cost = _sum(yearly)
    plan.timeline_days = timeline
    return plan


async def _registered_entity(session: AsyncSession, today: date) -> LegalEntity | None:
    rows = await session.scalars(
        select(LegalEntity).where(
            LegalEntity.status == EntityStatus.ACTIVE, LegalEntity.llc_profile_id.is_not(None)
        )
    )
    for e in rows.all():
        if not standing_reasons(e, await overdue_deadlines(session, e.id, today)):
            return e
    return None
