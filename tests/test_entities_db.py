"""Module 6a against PostgreSQL: planner, size, actions, the setup chain, deadlines."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from chimera.core.enums import EmploymentType
from chimera.db.models import ComplianceDeadline, EntityAction, LegalEntity
from chimera.entities.actions import (
    PLACEHOLDER_NAME,
    approve_action,
    confirm_step,
    plan_and_propose,
    poll_orders,
    propose_ein,
    propose_from_plan,
    refresh_entity,
    submit_action,
    sweep_deadlines,
)
from chimera.entities.enums import (
    BusinessReason,
    DeadlineKind,
    EntityActionKind,
    EntityActionStatus,
    EntityOrigin,
    EntityStatus,
    PlanDecision,
)
from chimera.entities.errors import ActionInputError, ActionStateError
from chimera.entities.planner import REMOTE_ASSUMPTION, PlanRequest, plan_for_opportunity
from chimera.entities.providers import (
    FormationPacket,
    ManualFormationProvider,
    NameCheck,
    OrderResult,
    OrderState,
)
from chimera.entities.reasons import FORBIDDEN_REASON_CODES, NEW_ENTITY_INHERITS_NOTHING
from chimera.entities.size import aggregate_size
from chimera.entities.standing import entity_in_good_standing
from m6_support import (
    entities_settings,
    make_account,
    make_entity,
    make_opportunity,
    make_profile,
)

pytestmark = pytest.mark.postgres


# --------------------------------------------------------------------------- planner


async def test_w2_needs_no_entity(session: AsyncSession) -> None:
    opportunity = await make_opportunity(session, employment_type=EmploymentType.W2)
    plan = await plan_for_opportunity(session, opportunity, settings=entities_settings())
    assert plan.decision is PlanDecision.NO_ENTITY_NEEDED and not plan.actions


async def test_default_is_reuse_of_an_active_entity_in_good_standing(session: AsyncSession) -> None:
    entity = await make_entity(session)
    opportunity = await make_opportunity(session, location="Cheyenne, WY")
    plan = await plan_for_opportunity(session, opportunity, settings=entities_settings())
    assert plan.decision is PlanDecision.REUSE
    assert plan.entity_id == entity.id and not plan.actions
    assert plan.cost_estimate == Decimal(0)
    assert await propose_from_plan(session, opportunity, plan) == []


@pytest.mark.parametrize("code", sorted(FORBIDDEN_REASON_CODES))
async def test_each_forbidden_new_entity_reason_blocks_the_plan(
    session: AsyncSession, code: str
) -> None:
    await make_entity(session)
    opportunity = await make_opportunity(session)
    plan = await plan_for_opportunity(
        session, opportunity, request=PlanRequest(reason=code), settings=entities_settings()
    )
    assert plan.decision is PlanDecision.BLOCKED
    assert NEW_ENTITY_INHERITS_NOTHING in plan.reasons
    assert await propose_from_plan(session, opportunity, plan) == []
    count = len((await session.scalars(select(LegalEntity))).all())
    assert count == 1


async def test_forbidden_purpose_in_text_blocks_an_allowlisted_code(session: AsyncSession) -> None:
    await make_entity(session)
    opportunity = await make_opportunity(session)
    request = PlanRequest(
        reason="LIABILITY_SEGREGATION", reason_text="so the new LLC qualifies as small"
    )
    plan = await plan_for_opportunity(
        session, opportunity, request=request, settings=entities_settings()
    )
    assert plan.decision is PlanDecision.BLOCKED


async def test_onsite_work_in_another_state_plans_foreign_qualification(
    session: AsyncSession,
) -> None:
    entity = await make_entity(session, state="WY")
    opportunity = await make_opportunity(session, location="Austin, TX")
    plan = await plan_for_opportunity(session, opportunity, settings=entities_settings())
    assert plan.decision is PlanDecision.FOREIGN_QUALIFY
    assert plan.entity_id == entity.id and plan.target_state == "TX"
    assert [a.kind for a in plan.actions] == [EntityActionKind.FOREIGN_QUALIFY]

    actions = await propose_from_plan(session, opportunity, plan)
    await session.commit()
    assert [a.status for a in actions] == [EntityActionStatus.PROPOSED]
    assert actions[0].payload["state"] == "TX" and actions[0].human_steps
    # Planning again does not duplicate the open action.
    again = await plan_for_opportunity(session, opportunity, settings=entities_settings())
    assert await propose_from_plan(session, opportunity, again) == []


async def test_remote_work_does_not_trigger_foreign_qualification(session: AsyncSession) -> None:
    await make_entity(session, state="WY")
    opportunity = await make_opportunity(session, location="Remote - Austin, TX")
    plan = await plan_for_opportunity(session, opportunity, settings=entities_settings())
    assert plan.decision is PlanDecision.REUSE
    assert REMOTE_ASSUMPTION in plan.assumptions


async def test_already_qualified_state_is_reused(session: AsyncSession) -> None:
    await make_entity(session, state="WY", qualified=["TX"])
    opportunity = await make_opportunity(session, location="Austin, TX")
    plan = await plan_for_opportunity(session, opportunity, settings=entities_settings())
    assert plan.decision is PlanDecision.REUSE


async def test_entity_not_in_good_standing_is_fixed_not_replaced(session: AsyncSession) -> None:
    await make_entity(session, ein_verified=False)
    opportunity = await make_opportunity(session)
    plan = await plan_for_opportunity(session, opportunity, settings=entities_settings())
    assert plan.decision is PlanDecision.BLOCKED
    assert any("not verified" in r for r in plan.reasons)


async def test_sam_lead_time_warning_recommends_no_bid(session: AsyncSession) -> None:
    opportunity = await make_opportunity(
        session, employment_type=EmploymentType.GOVCON, deadline_days=10
    )
    plan = await plan_for_opportunity(session, opportunity, settings=entities_settings())
    assert plan.decision is PlanDecision.NEW_ENTITY
    assert plan.sam_lead_time_ok is False
    assert any("SAM" in w and "lead time" in w for w in plan.warnings)
    assert plan.recommendation is not None and "no-bid" in plan.recommendation.lower()
    assert EntityActionKind.SAM_REGISTRATION in [a.kind for a in plan.actions]


async def test_sam_lead_time_recommends_the_existing_registered_entity(
    session: AsyncSession,
) -> None:
    profile = await make_profile(session)
    await make_entity(session, name="Registered LLC", llc_profile_id=profile.id)
    opportunity = await make_opportunity(
        session, employment_type=EmploymentType.GOVCON, deadline_days=5
    )
    request = PlanRequest(reason="CLIENT_REQUIRES_SEPARATE_ENTITY")
    plan = await plan_for_opportunity(
        session, opportunity, request=request, settings=entities_settings()
    )
    assert plan.decision is PlanDecision.NEW_ENTITY and plan.sam_lead_time_ok is False
    assert plan.recommendation is not None and "Registered LLC" in plan.recommendation
    assert NEW_ENTITY_INHERITS_NOTHING in plan.warnings


async def test_new_entities_per_month_are_capped(session: AsyncSession) -> None:
    settings = entities_settings(max_new_entities_per_month=1)
    first = await make_opportunity(session)
    plan = await plan_for_opportunity(session, first, settings=settings)
    assert plan.decision is PlanDecision.NEW_ENTITY
    await propose_from_plan(session, first, plan, settings=settings)
    await session.commit()

    second = await make_opportunity(session)
    request = PlanRequest(reason="LIABILITY_SEGREGATION", reason_text="separate product line")
    blocked = await plan_for_opportunity(session, second, request=request, settings=settings)
    assert blocked.decision is PlanDecision.BLOCKED
    assert any("limit" in r for r in blocked.reasons)


# --------------------------------------------------------------------------- size


async def test_aggregate_size_sums_only_verified_fresh_figures(session: AsyncSession) -> None:
    now = datetime.now(UTC)
    today = now.date()
    figures = {
        "annual_receipts": Decimal("100000.00"),
        "employee_count": 1,
        "size_figures_as_of": today - timedelta(days=30),
        "size_verified_at": now,
        "size_verified_by": "Jo",
        "register_reviewed_at": now,
        "register_reviewed_by": "Jo",
    }
    a = await make_entity(session, name="A LLC", **figures)
    b = await make_entity(session, name="B LLC", **(figures | {"employee_count": 2}))
    await make_entity(session, name="Gone LLC", status=EntityStatus.DISSOLVED)

    size = await aggregate_size(session)
    assert size is not None
    assert size.annual_receipts == Decimal("200000.00") and size.employee_count == 3
    assert set(size.entity_ids) == {a.id, b.id}

    # Unverified figures on any counted entity: no size at all.
    b.size_verified_at = None
    b.size_verified_by = None
    await session.commit()
    assert await aggregate_size(session) is None

    # Stale figures: no size.
    b.size_verified_at, b.size_verified_by = now, "Jo"
    b.size_figures_as_of = today - timedelta(days=400)
    await session.commit()
    assert await aggregate_size(session) is None

    # Register not reviewed recently: no size.
    b.size_figures_as_of = today
    a.register_reviewed_at = now - timedelta(days=200)
    await session.commit()
    assert await aggregate_size(session) is None

    a.register_reviewed_at = now
    await session.commit()
    assert await aggregate_size(session) is not None


async def test_aggregate_size_is_none_with_an_empty_register(session: AsyncSession) -> None:
    assert await aggregate_size(session) is None


# --------------------------------------------------------------------------- DB guards


async def test_at_most_one_ein_action_per_calendar_day(session: AsyncSession) -> None:
    now = datetime.now(UTC)
    a = await make_entity(
        session,
        name="A LLC",
        status=EntityStatus.FORMED,
        ein=None,
        origin=EntityOrigin.CHIMERA,
        business_reason=BusinessReason.NO_ENTITY_YET,
    )
    b = await make_entity(
        session,
        name="B LLC",
        status=EntityStatus.FORMED,
        ein=None,
        origin=EntityOrigin.CHIMERA,
        business_reason=BusinessReason.LIABILITY_SEGREGATION,
    )
    first = await propose_ein(session, a, now)
    assert first is not None
    assert await propose_ein(session, b, now) is None
    await session.commit()
    assert await propose_ein(session, b, now + timedelta(days=1)) is not None
    await session.commit()

    # The database refuses a second EIN action on the same day, whatever the code does.
    assert first.ein_day is not None
    session.add(
        EntityAction(
            entity_id=b.id,
            kind=EntityActionKind.EIN,
            status=EntityActionStatus.PROPOSED,
            ein_day=first.ein_day,
        )
    )
    with pytest.raises(IntegrityError, match="uq_entity_actions_one_ein_per_day"):
        await session.commit()


@pytest.mark.parametrize(
    "status_",
    [
        EntityActionStatus.APPROVED,
        EntityActionStatus.SUBMITTED,
        EntityActionStatus.WAITING_ON_HUMAN_STEP,
        EntityActionStatus.COMPLETED,
    ],
)
async def test_action_cannot_advance_without_approval(
    session: AsyncSession, status_: EntityActionStatus
) -> None:
    entity_id = (await make_entity(session)).id
    session.add(EntityAction(entity_id=entity_id, kind=EntityActionKind.DBA, status=status_))
    with pytest.raises(IntegrityError, match="submission_requires_approval"):
        await session.commit()
    await session.rollback()
    session.add(
        EntityAction(
            entity_id=entity_id,
            kind=EntityActionKind.DBA,
            status=status_,
            approved_at=datetime.now(UTC),
            approved_by="Jo",
        )
    )
    await session.commit()


# --------------------------------------------------------------------------- standing


async def test_overdue_deadline_breaks_good_standing(session: AsyncSession) -> None:
    entity = await make_entity(session)
    assert await entity_in_good_standing(session, entity.id) == (True, [])
    deadline = ComplianceDeadline(
        entity_id=entity.id,
        kind=DeadlineKind.ANNUAL_REPORT,
        jurisdiction="WY",
        due_date=datetime.now(UTC).date() - timedelta(days=1),
        description="Wyoming annual report",
        source="test",
    )
    session.add(deadline)
    await session.commit()

    ok, reasons = await entity_in_good_standing(session, entity.id)
    assert not ok and any("overdue ANNUAL_REPORT" in r for r in reasons)
    opportunity = await make_opportunity(session)
    plan = await plan_for_opportunity(session, opportunity, settings=entities_settings())
    assert plan.decision is PlanDecision.BLOCKED

    # The daily sweep opens one filing action for it, once.
    swept = await sweep_deadlines(session, settings=entities_settings())
    assert swept.overdue >= 1
    await session.commit()
    filing = await session.scalar(
        select(EntityAction).where(EntityAction.payload["deadline_id"].astext == str(deadline.id))
    )
    assert filing is not None and filing.kind is EntityActionKind.ANNUAL_REPORT
    again = await sweep_deadlines(session, settings=entities_settings())
    await session.commit()
    rows = await session.scalars(
        select(EntityAction).where(EntityAction.payload["deadline_id"].astext == str(deadline.id))
    )
    assert len(rows.all()) == 1 and again.actions_opened >= 0

    # Filing it through the checklist marks the deadline done and restores standing.
    await approve_action(session, filing.id, "Jo")
    await submit_action(session, filing.id, ManualFormationProvider())
    for step in filing.human_steps:
        await confirm_step(session, filing.id, step["id"], "Jo")
    await session.commit()
    await session.refresh(deadline)
    assert filing.status is EntityActionStatus.COMPLETED and deadline.done_at is not None
    assert (await entity_in_good_standing(session, entity.id))[0]


async def test_unknown_entity_is_not_in_good_standing(session: AsyncSession) -> None:
    import uuid

    ok, reasons = await entity_in_good_standing(session, uuid.uuid4())
    assert not ok and reasons


# --------------------------------------------------------------------------- the chain


async def _complete(session: AsyncSession, action: EntityAction) -> EntityAction:
    for step in list(action.human_steps):
        action = await confirm_step(session, action.id, step["id"], "Jo")
    await session.commit()
    return action


async def _open(session: AsyncSession, kind: EntityActionKind) -> EntityAction:
    action = await session.scalar(
        select(EntityAction).where(
            EntityAction.kind == kind, EntityAction.status == EntityActionStatus.PROPOSED
        )
    )
    assert action is not None, f"no PROPOSED {kind}"
    return action


async def test_manual_formation_runs_the_whole_chain(session: AsyncSession) -> None:
    settings = entities_settings()
    opportunity = await make_opportunity(session, employment_type=EmploymentType.GOVCON)
    plan, actions = await plan_and_propose(session, opportunity.id, settings=settings)
    await session.commit()
    assert plan.decision is PlanDecision.NEW_ENTITY
    form = next(a for a in actions if a.kind is EntityActionKind.FORM)
    entity = await session.get(LegalEntity, form.entity_id)
    assert entity is not None and entity.status is EntityStatus.PROPOSED
    assert entity.legal_name == PLACEHOLDER_NAME and entity.govcon_intended
    assert "DRAFT: have it reviewed before signing" in form.payload["operating_agreement"]
    assert form.payload["packet"]["formation_state"] == "WY"
    # Follow-on actions wait for the formation.
    assert {a.kind for a in actions} == {EntityActionKind.FORM}

    with pytest.raises(ActionInputError):
        await approve_action(session, form.id, "Jo", settings=settings)
    with pytest.raises(ActionInputError):
        await approve_action(session, form.id, "Jo", legal_name="Acme Widgets", settings=settings)
    await approve_action(session, form.id, "Jo", legal_name="Acme Widgets LLC", settings=settings)
    with pytest.raises(ActionStateError):
        await approve_action(session, form.id, "Jo", settings=settings)
    await session.commit()
    assert entity.status is EntityStatus.APPROVED and entity.legal_name == "Acme Widgets LLC"

    provider = ManualFormationProvider()
    await submit_action(session, form.id, provider)
    await session.commit()
    assert form.status is EntityActionStatus.WAITING_ON_HUMAN_STEP
    assert entity.status is EntityStatus.FILING

    # Polling never marks a human step done.
    await poll_orders(session, provider)
    await session.commit()
    assert not any(step["done_at"] for step in form.human_steps)

    form = await _complete(session, form)
    assert form.status is EntityActionStatus.COMPLETED and entity.status is EntityStatus.FORMED

    ein = await _open(session, EntityActionKind.EIN)
    await approve_action(session, ein.id, "Jo")
    await submit_action(session, ein.id, provider)
    ein = await _complete(session, ein)
    # The checklist alone does not finish it: the EIN must be recorded and verified.
    assert ein.status is EntityActionStatus.WAITING_ON_HUMAN_STEP and ein.error
    entity.ein = "98-7654321"
    entity.ein_verified_at = datetime.now(UTC)
    entity.ein_verified_by = "Jo"
    await refresh_entity(session, entity)
    await session.commit()
    assert ein.status is EntityActionStatus.COMPLETED

    bank = await _open(session, EntityActionKind.OPEN_BANK_ACCOUNT)
    await approve_action(session, bank.id, "Jo")
    await submit_action(session, bank.id, provider)
    bank = await _complete(session, bank)
    assert bank.status is EntityActionStatus.WAITING_ON_HUMAN_STEP
    await make_account(session, entity)
    await refresh_entity(session, entity)
    await session.commit()
    assert bank.status is EntityActionStatus.COMPLETED
    assert entity.status is EntityStatus.ACTIVE

    deadlines = (
        await session.scalars(
            select(ComplianceDeadline).where(ComplianceDeadline.entity_id == entity.id)
        )
    ).all()
    assert {d.kind for d in deadlines} >= {DeadlineKind.ANNUAL_REPORT, DeadlineKind.FEDERAL_RETURN}

    sam = await _open(session, EntityActionKind.SAM_REGISTRATION)
    assert sam.entity_id == entity.id


class FakeProvider:
    name = "fake"

    def __init__(self) -> None:
        self.state = OrderState.IN_PROGRESS
        self.submitted: list[FormationPacket] = []

    async def check_name(self, name: str, state: str) -> NameCheck:
        return NameCheck(name=name, state=state, available=None)

    async def submit_order(self, packet: FormationPacket) -> OrderResult:
        self.submitted.append(packet)
        return OrderResult(provider_ref="order-1", state=OrderState.RECEIVED)

    async def get_order_status(self, provider_ref: str) -> OrderResult:
        return OrderResult(provider_ref=provider_ref, state=self.state, detail="x")

    async def cancel_order(self, provider_ref: str) -> OrderResult:
        return OrderResult(provider_ref=provider_ref, state=OrderState.CANCELLED)


async def test_provider_order_completes_only_with_the_provider_and_the_checklist(
    session: AsyncSession,
) -> None:
    settings = entities_settings()
    opportunity = await make_opportunity(session)
    _plan, actions = await plan_and_propose(session, opportunity.id, settings=settings)
    form = actions[0]
    await approve_action(session, form.id, "Jo", legal_name="Beta LLC", settings=settings)
    provider = FakeProvider()
    await submit_action(session, form.id, provider)
    # Submitting twice sends once.
    await submit_action(session, form.id, provider)
    await session.commit()
    assert len(provider.submitted) == 1 and form.provider_ref == "order-1"

    form = await _complete(session, form)
    assert form.status is EntityActionStatus.WAITING_ON_HUMAN_STEP  # provider not done yet
    provider.state = OrderState.COMPLETE
    result = await poll_orders(session, provider)
    await session.commit()
    assert result.orders_checked == 1
    assert form.status is EntityActionStatus.COMPLETED
    entity = await session.get(LegalEntity, form.entity_id)
    assert entity is not None and entity.status is EntityStatus.FORMED


async def test_rejected_filing_is_reproposed_for_a_fresh_approval(session: AsyncSession) -> None:
    settings = entities_settings()
    opportunity = await make_opportunity(session)
    _plan, actions = await plan_and_propose(session, opportunity.id, settings=settings)
    form = actions[0]
    await approve_action(session, form.id, "Jo", legal_name="Gamma LLC", settings=settings)
    provider = FakeProvider()
    await submit_action(session, form.id, provider)
    provider.state = OrderState.REJECTED
    await poll_orders(session, provider)
    await session.commit()
    assert form.status is EntityActionStatus.FAILED
    retry = await _open(session, EntityActionKind.FORM)
    assert retry.id != form.id and retry.approved_at is None
    entity = await session.get(LegalEntity, form.entity_id)
    assert entity is not None and entity.status is EntityStatus.PROPOSED
