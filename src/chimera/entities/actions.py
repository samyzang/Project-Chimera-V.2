"""Entity actions: proposal from a plan, approval, submission, the human's checklist,
polling, and the chain FORMED -> EIN -> OPEN_BANK_ACCOUNT -> SAM_REGISTRATION.

Nothing here commits; callers (API handlers, Celery jobs) own the transaction.

* :func:`propose_from_plan` turns a plan into PROPOSED actions (and, for
  NEW_ENTITY, a PROPOSED :class:`~chimera.db.models.LegalEntity`). Open actions
  are not duplicated.
* :func:`approve_action` / :func:`reject_action` record the human's decision.
* :func:`submit_action` runs only on an APPROVED action. A formation goes to the
  configured provider; everything else becomes WAITING_ON_HUMAN_STEP with its
  prepared packet.
* :func:`confirm_step` is the only code that marks a checklist step done.
* :func:`poll_orders` advances provider orders, submits approved actions whose
  entity is ready, and opens the next action of each new entity.
* :func:`sweep_deadlines` refreshes each ACTIVE entity's calendar and opens a
  filing action for every deadline that is due soon or overdue.
"""

from __future__ import annotations

import logging
import re
import uuid
from datetime import UTC, date, datetime
from typing import Any
from zoneinfo import ZoneInfo

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from chimera.core.enums import EmploymentType
from chimera.db.models import (
    BankAccount,
    ComplianceDeadline,
    EntityAction,
    LegalEntity,
    LLCComplianceProfile,
    Opportunity,
)
from chimera.entities.calendar import ensure_deadlines
from chimera.entities.documents import operating_agreement
from chimera.entities.enums import (
    OPEN_ACTION_STATUSES,
    DeadlineKind,
    EntityActionKind,
    EntityActionStatus,
    EntityOrigin,
    EntityStatus,
    EntityType,
    PlanDecision,
    TaxClassification,
)
from chimera.entities.errors import (
    ActionInputError,
    ActionStateError,
    EntityNotFoundError,
    ProviderError,
)
from chimera.entities.human_steps import all_done, steps_for
from chimera.entities.planner import EntityPlan, PlanRequest, plan_for_opportunity
from chimera.entities.providers import (
    Address,
    FormationPacket,
    FormationProvider,
    OrderState,
)
from chimera.entities.settings import EntitiesSettings, get_entities_settings

logger = logging.getLogger(__name__)

PLACEHOLDER_NAME = "New LLC (name to be chosen)"
EASTERN = ZoneInfo("America/New_York")  # the IRS online EIN tool runs on Eastern time
_LLC_DESIGNATOR = re.compile(r"\b(LLC|L\.L\.C\.|Limited Liability Company)\s*$", re.IGNORECASE)
_READY = (EntityStatus.FORMED, EntityStatus.ACTIVE, EntityStatus.DISSOLVING)
_WAITING = (EntityActionStatus.SUBMITTED, EntityActionStatus.WAITING_ON_HUMAN_STEP)
# An action of these statuses means "already handled": the chain does not reopen it.
_HANDLED = (*OPEN_ACTION_STATUSES, EntityActionStatus.COMPLETED, EntityActionStatus.REJECTED)
_DEADLINE_ACTION = {
    DeadlineKind.ANNUAL_REPORT: EntityActionKind.ANNUAL_REPORT,
    DeadlineKind.FRANCHISE_TAX: EntityActionKind.ANNUAL_REPORT,
    DeadlineKind.STATE_VERIFY: EntityActionKind.ANNUAL_REPORT,
    DeadlineKind.FEDERAL_RETURN: EntityActionKind.ANNUAL_REPORT,
    DeadlineKind.REGISTERED_AGENT_RENEWAL: EntityActionKind.REGISTERED_AGENT,
    DeadlineKind.SAM_RENEWAL: EntityActionKind.SAM_REGISTRATION,
}


def eastern_day(now: datetime) -> date:
    return now.astimezone(EASTERN).date()


def _now(now: datetime | None) -> datetime:
    return now or datetime.now(UTC)


# --------------------------------------------------------------------------- lookups


async def get_entity(session: AsyncSession, entity_id: uuid.UUID) -> LegalEntity:
    entity = await session.get(LegalEntity, entity_id)
    if entity is None:
        raise EntityNotFoundError(f"entity {entity_id} not found")
    return entity


async def _locked_action(session: AsyncSession, action_id: uuid.UUID) -> EntityAction:
    action = await session.scalar(
        select(EntityAction).where(EntityAction.id == action_id).with_for_update()
    )
    if action is None:
        raise EntityNotFoundError(f"entity action {action_id} not found")
    return action


async def _existing_action(
    session: AsyncSession,
    entity_id: uuid.UUID,
    kind: EntityActionKind,
    statuses: tuple[EntityActionStatus, ...] = OPEN_ACTION_STATUSES,
    payload: dict[str, str] | None = None,
) -> EntityAction | None:
    stmt = select(EntityAction).where(
        EntityAction.entity_id == entity_id,
        EntityAction.kind == kind,
        EntityAction.status.in_(statuses),
    )
    for key, value in (payload or {}).items():
        stmt = stmt.where(EntityAction.payload[key].astext == value)
    return await session.scalar(stmt.limit(1))


async def has_verified_account(session: AsyncSession, entity_id: uuid.UUID) -> bool:
    found = await session.scalar(
        select(BankAccount.id).where(
            BankAccount.entity_id == entity_id, BankAccount.verified_at.is_not(None)
        )
    )
    return found is not None


# --------------------------------------------------------------------------- proposal


def formation_packet(
    entity: LegalEntity, description: str, settings: EntitiesSettings
) -> FormationPacket:
    s = settings
    address = None
    if s.business_address_line1 and s.business_address_city and s.business_address_zip:
        address = Address(
            line1=s.business_address_line1,
            line2=s.business_address_line2 or "",
            city=s.business_address_city,
            state=s.business_address_state or entity.formation_state,
            zip=s.business_address_zip,
        )
    return FormationPacket(
        legal_name=entity.legal_name,
        entity_type=entity.entity_type.value,
        formation_state=entity.formation_state,
        business_category=s.business_category,
        business_description=description[:1023],
        member_first_name=s.owner_first_name,
        member_last_name=s.owner_last_name,
        contact_email=s.owner_email,
        contact_phone=s.owner_phone,
        business_address=address,
        use_provider_registered_agent=s.corpnet_use_corpnet_agent,
    )


def _member_name(settings: EntitiesSettings) -> str:
    if settings.owner_first_name and settings.owner_last_name:
        return f"{settings.owner_first_name} {settings.owner_last_name}"
    return "[member name]"


def _form_payload(
    entity: LegalEntity, description: str, settings: EntitiesSettings, today: date
) -> dict[str, Any]:
    packet = formation_packet(entity, description, settings)
    return {
        "packet": packet.model_dump(mode="json"),
        "packet_missing": packet.missing(),
        "operating_agreement": operating_agreement(
            entity_name=entity.legal_name,
            formation_state=entity.formation_state,
            member_name=_member_name(settings),
            business_purpose="any lawful business, including professional services",
            effective_date=today,
        ),
    }


def _new_action(
    entity: LegalEntity,
    kind: EntityActionKind,
    *,
    summary: str,
    opportunity_id: uuid.UUID | None = None,
    state: str | None = None,
    payload: dict[str, Any] | None = None,
    provider: str = "manual",
    filing: str | None = None,
) -> EntityAction:
    data: dict[str, Any] = {"summary": summary, **(payload or {})}
    if state:
        data["state"] = state
    return EntityAction(
        entity_id=entity.id,
        opportunity_id=opportunity_id,
        kind=kind,
        status=EntityActionStatus.PROPOSED,
        payload=data,
        human_steps=steps_for(
            kind, name=entity.legal_name, state=state, provider=provider, filing=filing
        ),
    )


async def propose_ein(
    session: AsyncSession, entity: LegalEntity, now: datetime | None = None
) -> EntityAction | None:
    """Open an EIN action, at most one per calendar day across all entities.

    The IRS issues one EIN per responsible party per day; the human is the
    responsible party for every entity. Returns None when today's slot is taken.
    """
    day = eastern_day(_now(now))
    taken = await session.scalar(select(EntityAction.id).where(EntityAction.ein_day == day))
    if taken is not None:
        return None
    action = _new_action(
        entity, EntityActionKind.EIN, summary=f"Get the EIN for {entity.legal_name}"
    )
    action.ein_day = day
    try:
        async with session.begin_nested():
            session.add(action)
            await session.flush()
    except IntegrityError:  # another worker took today's slot
        return None
    return action


async def propose_from_plan(
    session: AsyncSession,
    opportunity: Opportunity,
    plan: EntityPlan,
    *,
    settings: EntitiesSettings | None = None,
    now: datetime | None = None,
) -> list[EntityAction]:
    """Record the plan's actions as PROPOSED. Follow-on actions open later, in order."""
    settings = settings or get_entities_settings()
    now = _now(now)
    if plan.decision in (PlanDecision.BLOCKED, PlanDecision.NO_ENTITY_NEEDED):
        return []

    new_entity: LegalEntity | None = None
    if plan.decision is PlanDecision.NEW_ENTITY:
        existing = await session.scalar(
            select(LegalEntity.id).where(
                LegalEntity.origin == EntityOrigin.CHIMERA,
                LegalEntity.opportunity_id == opportunity.id,
                LegalEntity.status.not_in((EntityStatus.REJECTED, EntityStatus.DISSOLVED)),
            )
        )
        if existing is not None or plan.target_state is None:
            return []
        new_entity = LegalEntity(
            legal_name=PLACEHOLDER_NAME,
            entity_type=EntityType.LLC,
            tax_classification=TaxClassification.DISREGARDED,
            formation_state=plan.target_state,
            status=EntityStatus.PROPOSED,
            origin=EntityOrigin.CHIMERA,
            business_reason=plan.business_reason,
            reason_text=plan.reason_text,
            govcon_intended=opportunity.employment_type is EmploymentType.GOVCON,
            opportunity_id=opportunity.id,
        )
        session.add(new_entity)
        await session.flush()

    created: list[EntityAction] = []
    for planned in plan.actions:
        if planned.follow_on:
            continue
        entity = (
            new_entity
            if planned.entity_id is None
            else await get_entity(session, planned.entity_id)
        )
        if entity is None:
            continue
        match: dict[str, str] = {}
        if planned.kind is EntityActionKind.FOREIGN_QUALIFY and planned.state:
            match["state"] = planned.state
        if planned.kind is EntityActionKind.DBA and planned.name:
            match["name"] = planned.name
        if await _existing_action(session, entity.id, planned.kind, payload=match):
            continue
        payload: dict[str, Any] = {
            "reasons": plan.reasons,
            "assumptions": plan.assumptions,
            "warnings": plan.warnings,
        }
        if planned.name:
            payload["name"] = planned.name
        if planned.kind is EntityActionKind.FORM:
            payload |= _form_payload(entity, opportunity.title, settings, now.date())
        action = _new_action(
            entity,
            planned.kind,
            summary=planned.summary,
            opportunity_id=opportunity.id,
            state=planned.state,
            payload=payload,
            provider=settings.formation_provider,
        )
        action.cost_estimate = planned.cost_estimate
        action.annual_cost = planned.annual_cost
        session.add(action)
        created.append(action)
    await session.flush()
    return created


async def plan_and_propose(
    session: AsyncSession,
    opportunity_id: uuid.UUID,
    *,
    request: PlanRequest | None = None,
    settings: EntitiesSettings | None = None,
    now: datetime | None = None,
) -> tuple[EntityPlan, list[EntityAction]]:
    opportunity = await session.get(Opportunity, opportunity_id)
    if opportunity is None:
        raise EntityNotFoundError(f"opportunity {opportunity_id} not found")
    now = _now(now)
    plan = await plan_for_opportunity(
        session, opportunity, request=request, settings=settings, today=now.date()
    )
    actions = await propose_from_plan(session, opportunity, plan, settings=settings, now=now)
    return plan, actions


# --------------------------------------------------------------------------- decisions


async def approve_action(
    session: AsyncSession,
    action_id: uuid.UUID,
    approved_by: str,
    *,
    legal_name: str | None = None,
    settings: EntitiesSettings | None = None,
    now: datetime | None = None,
) -> EntityAction:
    """The human approves one PROPOSED action. A formation needs the chosen legal name."""
    now = _now(now)
    action = await _locked_action(session, action_id)
    if action.status is not EntityActionStatus.PROPOSED:
        raise ActionStateError(f"action is {action.status.value}, not PROPOSED")
    entity = await get_entity(session, action.entity_id)
    if action.kind is EntityActionKind.FORM:
        settings = settings or get_entities_settings()
        name = (legal_name or entity.legal_name).strip()
        if name == PLACEHOLDER_NAME or not name:
            raise ActionInputError("choose the entity's legal name (legal_name)")
        if entity.entity_type is EntityType.LLC and not _LLC_DESIGNATOR.search(name):
            raise ActionInputError(
                "an LLC's name must end with LLC, L.L.C. or Limited Liability Company"
            )
        if entity.status is not EntityStatus.PROPOSED:
            raise ActionStateError(f"entity is {entity.status.value}, not PROPOSED")
        entity.legal_name = name
        entity.status = EntityStatus.APPROVED
        description = str(action.payload.get("packet", {}).get("business_description", ""))
        action.payload = action.payload | _form_payload(entity, description, settings, now.date())
        action.human_steps = steps_for(
            action.kind,
            name=name,
            state=entity.formation_state,
            provider=settings.formation_provider,
        )
    action.status = EntityActionStatus.APPROVED
    action.approved_by = approved_by
    action.approved_at = now
    await session.flush()
    return action


async def reject_action(
    session: AsyncSession, action_id: uuid.UUID, rejected_by: str
) -> EntityAction:
    action = await _locked_action(session, action_id)
    if action.status not in (EntityActionStatus.PROPOSED, EntityActionStatus.APPROVED):
        raise ActionStateError(f"action is {action.status.value}; it can no longer be rejected")
    action.status = EntityActionStatus.REJECTED
    action.rejected_by = rejected_by
    if action.kind is EntityActionKind.FORM:
        entity = await get_entity(session, action.entity_id)
        if entity.status in (EntityStatus.PROPOSED, EntityStatus.APPROVED):
            entity.status = EntityStatus.REJECTED
        others = await session.scalars(
            select(EntityAction).where(
                EntityAction.entity_id == entity.id,
                EntityAction.id != action.id,
                EntityAction.status.in_((EntityActionStatus.PROPOSED, EntityActionStatus.APPROVED)),
            )
        )
        for other in others.all():
            other.status = EntityActionStatus.CANCELLED
    await session.flush()
    return action


# --------------------------------------------------------------------------- submission


async def _refile(
    session: AsyncSession, action: EntityAction, entity: LegalEntity, why: str
) -> None:
    """A formation failed: re-propose it for a fresh approval (never resubmit silently)."""
    action.status = EntityActionStatus.FAILED
    action.error = why
    entity.status = EntityStatus.PROPOSED
    retry = EntityAction(
        entity_id=entity.id,
        opportunity_id=action.opportunity_id,
        kind=EntityActionKind.FORM,
        status=EntityActionStatus.PROPOSED,
        payload={k: v for k, v in action.payload.items() if not k.startswith("provider_")}
        | {"previous_failure": why},
        human_steps=steps_for(
            EntityActionKind.FORM, name=entity.legal_name, state=entity.formation_state
        ),
        cost_estimate=action.cost_estimate,
        annual_cost=action.annual_cost,
    )
    session.add(retry)


async def submit_action(
    session: AsyncSession,
    action_id: uuid.UUID,
    provider: FormationProvider,
    *,
    now: datetime | None = None,
) -> EntityAction:
    """Submit one APPROVED action. Any other status is left alone (safe to repeat)."""
    now = _now(now)
    action = await _locked_action(session, action_id)
    if action.status is not EntityActionStatus.APPROVED or action.approved_at is None:
        return action
    entity = await get_entity(session, action.entity_id)

    if action.kind is EntityActionKind.FORM:
        packet = FormationPacket.model_validate(action.payload["packet"])
        try:
            result = await provider.submit_order(packet)
        except ProviderError as exc:
            await _refile(session, action, entity, f"{provider.name}: {exc}")
            await session.flush()
            return action
        action.provider = provider.name
        action.provider_ref = result.provider_ref
        entity.provider = provider.name
        entity.provider_order_id = result.provider_ref
        entity.status = EntityStatus.FILING
        action.payload = action.payload | {
            "provider_state": result.state.value,
            "provider_detail": result.detail,
        }
        if result.state is OrderState.REJECTED:
            await _refile(session, action, entity, f"{provider.name}: {result.detail}")
            await session.flush()
            return action
    else:
        if entity.status not in _READY:
            action.error = f"waiting for {entity.legal_name} to be formed"
            await session.flush()
            return action
        action.provider = "manual"
        if action.kind is EntityActionKind.DISSOLVE:
            entity.status = EntityStatus.DISSOLVING
    action.status = EntityActionStatus.WAITING_ON_HUMAN_STEP
    action.submitted_at = now
    action.error = None
    await session.flush()
    return action


# --------------------------------------------------------------------------- completion


async def _completion_blocker(
    session: AsyncSession, action: EntityAction, entity: LegalEntity
) -> str | None:
    kind = action.kind
    if kind is EntityActionKind.FORM and action.provider not in (None, "manual"):
        if action.payload.get("provider_state") != OrderState.COMPLETE.value:
            return f"waiting for {action.provider} to report the filing complete"
    if kind is EntityActionKind.EIN and entity.ein_verified_at is None:
        return "record the EIN and verify it (POST /entities/{id}/ein/verify)"
    if kind is EntityActionKind.OPEN_BANK_ACCOUNT and not await has_verified_account(
        session, entity.id
    ):
        return "register and verify the bank account (POST /treasury/accounts)"
    if kind is EntityActionKind.SAM_REGISTRATION:
        if entity.llc_profile_id is None:
            return "link the verified SAM profile (POST /entities/{id}/llc-profile)"
        deadline_id = action.payload.get("deadline_id")
        if deadline_id:
            profile = await session.get(LLCComplianceProfile, entity.llc_profile_id)
            deadline = await session.get(ComplianceDeadline, uuid.UUID(str(deadline_id)))
            if profile and deadline and profile.sam_expiration_date <= deadline.due_date:
                return "update the SAM profile's expiration date after renewing"
    return None


async def _apply_completion(
    session: AsyncSession, action: EntityAction, entity: LegalEntity, now: datetime
) -> None:
    kind = action.kind
    if kind is EntityActionKind.FORM:
        entity.status = EntityStatus.FORMED
        entity.formed_on = entity.formed_on or now.date()
    elif kind is EntityActionKind.FOREIGN_QUALIFY:
        state = str(action.payload.get("state", ""))
        if state and state not in entity.foreign_qualified_states:
            entity.foreign_qualified_states = [*entity.foreign_qualified_states, state]
    elif kind is EntityActionKind.DBA:
        name = str(action.payload.get("name", ""))
        if name and name not in entity.dba_names:
            entity.dba_names = [*entity.dba_names, name]
    elif kind is EntityActionKind.DISSOLVE:
        entity.status = EntityStatus.DISSOLVED
    deadline_id = action.payload.get("deadline_id")
    if deadline_id:
        deadline = await session.get(ComplianceDeadline, uuid.UUID(str(deadline_id)))
        if deadline is not None and deadline.done_at is None:
            deadline.done_at = now
            deadline.done_by = str(action.human_steps[-1].get("done_by") or "human")
    if entity.status is EntityStatus.ACTIVE:
        await session.flush()
        await ensure_deadlines(session, entity, now.date())


async def try_complete(session: AsyncSession, action: EntityAction, now: datetime) -> bool:
    """Complete a waiting action whose checklist is done and whose result is verified."""
    if action.status not in _WAITING or not all_done(action.human_steps):
        return False
    entity = await get_entity(session, action.entity_id)
    blocker = await _completion_blocker(session, action, entity)
    if blocker:
        action.status = EntityActionStatus.WAITING_ON_HUMAN_STEP
        action.error = blocker
        return False
    action.status = EntityActionStatus.COMPLETED
    action.completed_at = now
    action.error = None
    await _apply_completion(session, action, entity, now)
    await advance_entity(session, entity, now)
    return True


async def confirm_step(
    session: AsyncSession,
    action_id: uuid.UUID,
    step_id: str,
    confirmed_by: str,
    *,
    now: datetime | None = None,
) -> EntityAction:
    """The human confirms one checklist step. The only code that sets ``done_at``."""
    now = _now(now)
    action = await _locked_action(session, action_id)
    if action.status not in _WAITING:
        raise ActionStateError(
            f"action is {action.status.value}; steps are confirmed after it is submitted"
        )
    steps = [dict(step) for step in action.human_steps]
    step = next((s for s in steps if s.get("id") == step_id), None)
    if step is None:
        raise EntityNotFoundError(f"step {step_id} not found on action {action_id}")
    if not step.get("done_at"):
        step["done_at"] = now.isoformat()
        step["done_by"] = confirmed_by
        action.human_steps = steps
        await session.flush()
    await try_complete(session, action, now)
    await session.flush()
    return action


# --------------------------------------------------------------------------- chain


async def advance_entity(
    session: AsyncSession, entity: LegalEntity, now: datetime | None = None
) -> list[EntityAction]:
    """Open the next setup action of a Chimera-formed entity, and activate it when ready.

    Order: EIN (needs FORMED), then the bank account (needs the verified EIN),
    then SAM for GovCon (needs the bank account). FORMED becomes ACTIVE once the
    EIN is verified and a bank account is verified; the calendar starts then.
    Idempotent: an action already handled is not reopened.
    """
    now = _now(now)
    if entity.origin is not EntityOrigin.CHIMERA or entity.status not in (
        EntityStatus.FORMED,
        EntityStatus.ACTIVE,
    ):
        return []
    opened: list[EntityAction] = []
    if entity.ein_verified_at is None:
        if not await _existing_action(session, entity.id, EntityActionKind.EIN, _HANDLED):
            ein = await propose_ein(session, entity, now)
            if ein is not None:
                opened.append(ein)
        return opened
    if not await has_verified_account(session, entity.id):
        kind = EntityActionKind.OPEN_BANK_ACCOUNT
        if not await _existing_action(session, entity.id, kind, _HANDLED):
            action = _new_action(
                entity, kind, summary=f"Open {entity.legal_name}'s own bank account"
            )
            session.add(action)
            opened.append(action)
        return opened
    if entity.status is EntityStatus.FORMED:
        entity.status = EntityStatus.ACTIVE
        await session.flush()
        await ensure_deadlines(session, entity, now.date())
    if entity.govcon_intended and entity.llc_profile_id is None:
        kind = EntityActionKind.SAM_REGISTRATION
        if not await _existing_action(session, entity.id, kind, _HANDLED):
            action = _new_action(entity, kind, summary=f"Register {entity.legal_name} in SAM.gov")
            session.add(action)
            opened.append(action)
    await session.flush()
    return opened


async def refresh_entity(
    session: AsyncSession, entity: LegalEntity, now: datetime | None = None
) -> list[EntityAction]:
    """Re-check an entity's waiting actions and chain after the human recorded something."""
    now = _now(now)
    waiting = await session.scalars(
        select(EntityAction).where(
            EntityAction.entity_id == entity.id, EntityAction.status.in_(_WAITING)
        )
    )
    for action in waiting.all():
        await try_complete(session, action, now)
    opened = await advance_entity(session, entity, now)
    await session.flush()
    return opened


class PollResult(BaseModel):
    orders_checked: int = 0
    submitted: int = 0
    completed: int = 0
    opened: int = 0
    errors: list[str] = []


async def poll_orders(
    session: AsyncSession, provider: FormationProvider, *, now: datetime | None = None
) -> PollResult:
    """One beat: advance provider orders, submit ready approvals, open next actions."""
    now = _now(now)
    result = PollResult()
    orders = await session.scalars(
        select(EntityAction).where(
            EntityAction.kind == EntityActionKind.FORM,
            EntityAction.status.in_(_WAITING),
            EntityAction.provider == provider.name,
            EntityAction.provider_ref.is_not(None),
        )
    )
    for action in orders.all() if provider.name != "manual" else []:
        if action.provider_ref is None:
            continue
        result.orders_checked += 1
        try:
            order = await provider.get_order_status(action.provider_ref)
        except ProviderError as exc:
            result.errors.append(f"{action.id}: {exc}")
            continue
        action.payload = action.payload | {
            "provider_state": order.state.value,
            "provider_detail": order.detail,
        }
        entity = await get_entity(session, action.entity_id)
        if order.state is OrderState.CANCELLED:
            action.status = EntityActionStatus.CANCELLED
            action.error = f"{provider.name} cancelled the order"
            entity.status = EntityStatus.REJECTED
        elif order.state is OrderState.REJECTED:
            await _refile(session, action, entity, f"{provider.name}: {order.detail}")
        elif order.state is OrderState.NEEDS_HUMAN:
            action.status = EntityActionStatus.WAITING_ON_HUMAN_STEP
            action.error = f"{provider.name} needs you: {order.detail}"
        elif await try_complete(session, action, now):
            result.completed += 1

    approved = await session.scalars(
        select(EntityAction.id).where(
            EntityAction.status == EntityActionStatus.APPROVED,
            EntityAction.submitted_at.is_(None),
        )
    )
    for action_id in approved.all():
        action = await submit_action(session, action_id, provider, now=now)
        if action.status is not EntityActionStatus.APPROVED:
            result.submitted += 1

    entities = await session.scalars(
        select(LegalEntity).where(
            LegalEntity.origin == EntityOrigin.CHIMERA,
            LegalEntity.status.in_((EntityStatus.FORMED, EntityStatus.ACTIVE)),
        )
    )
    for entity in entities.all():
        before = await _count_completed(session, entity.id)
        result.opened += len(await refresh_entity(session, entity, now))
        result.completed += await _count_completed(session, entity.id) - before
    await session.flush()
    return result


async def _count_completed(session: AsyncSession, entity_id: uuid.UUID) -> int:
    rows = await session.scalars(
        select(EntityAction.id).where(
            EntityAction.entity_id == entity_id,
            EntityAction.status == EntityActionStatus.COMPLETED,
        )
    )
    return len(rows.all())


# --------------------------------------------------------------------------- deadlines


class SweepResult(BaseModel):
    deadlines_created: int = 0
    actions_opened: int = 0
    overdue: int = 0


async def sweep_deadlines(
    session: AsyncSession,
    *,
    settings: EntitiesSettings | None = None,
    now: datetime | None = None,
) -> SweepResult:
    """Daily: refresh calendars and open a filing action for each deadline due soon.

    An overdue deadline also takes the entity out of good standing (see
    :mod:`chimera.entities.standing`) until the human marks the filing done.
    """
    settings = settings or get_entities_settings()
    now = _now(now)
    today = now.date()
    result = SweepResult()
    active = await session.scalars(
        select(LegalEntity).where(LegalEntity.status == EntityStatus.ACTIVE)
    )
    for entity in active.all():
        result.deadlines_created += await ensure_deadlines(session, entity, today)
    await session.flush()

    horizon = date.fromordinal(today.toordinal() + settings.deadline_notice_days)
    due = await session.execute(
        select(ComplianceDeadline, LegalEntity)
        .join(LegalEntity, LegalEntity.id == ComplianceDeadline.entity_id)
        .where(
            ComplianceDeadline.done_at.is_(None),
            ComplianceDeadline.due_date <= horizon,
            LegalEntity.status.not_in(
                (EntityStatus.DISSOLVED, EntityStatus.REJECTED, EntityStatus.PROPOSED)
            ),
        )
        .order_by(ComplianceDeadline.due_date)
    )
    for deadline, entity in due.all():
        if deadline.due_date < today:
            result.overdue += 1
        kind = _DEADLINE_ACTION[deadline.kind]
        if await _existing_action(
            session,
            entity.id,
            kind,
            (*OPEN_ACTION_STATUSES, EntityActionStatus.COMPLETED),
            {"deadline_id": str(deadline.id)},
        ):
            continue
        overdue = (
            " (OVERDUE: the entity is not in good standing)" if (deadline.due_date < today) else ""
        )
        action = _new_action(
            entity,
            kind,
            summary=f"{deadline.description} for {entity.legal_name}, due "
            f"{deadline.due_date.isoformat()}{overdue}",
            state=None if deadline.jurisdiction in ("US", "SAM") else deadline.jurisdiction,
            payload={
                "deadline_id": str(deadline.id),
                "due_date": deadline.due_date.isoformat(),
                "source": deadline.source,
            },
            filing=deadline.description,
        )
        session.add(action)
        result.actions_opened += 1
    await session.flush()
    return result
