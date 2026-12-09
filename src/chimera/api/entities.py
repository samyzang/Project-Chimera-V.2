"""Module 6a endpoints: the affiliation register, entity plans, actions and deadlines.

Every decision endpoint takes the deciding human's name. Chimera prepares; the
human approves, signs, files and verifies. 404: unknown id; 409: wrong state;
422: content that cannot be accepted (including a forbidden new-entity reason).
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from chimera.api.deps import Session, send_task
from chimera.db.models import (
    ComplianceDeadline,
    EntityAction,
    IntercompanyAgreement,
    LegalEntity,
    LLCComplianceProfile,
    Opportunity,
)
from chimera.entities.actions import (
    approve_action,
    confirm_step,
    get_entity,
    plan_and_propose,
    refresh_entity,
    reject_action,
)
from chimera.entities.calendar import ensure_deadlines
from chimera.entities.documents import intercompany_services_agreement
from chimera.entities.enums import (
    EntityActionKind,
    EntityActionStatus,
    EntityOrigin,
    EntityStatus,
    EntityType,
    TaxClassification,
)
from chimera.entities.errors import (
    ActionInputError,
    ActionStateError,
    EntityNotFoundError,
    ForbiddenEntityReasonError,
)
from chimera.entities.planner import EntityPlan, PlanRequest, plan_for_opportunity
from chimera.entities.size import AggregateSize, aggregate_size, size_blockers
from chimera.entities.standing import entity_in_good_standing

logger = logging.getLogger(__name__)
router = APIRouter(tags=["entities"])
HTTP_422 = status.HTTP_422_UNPROCESSABLE_CONTENT

SUBMIT_ACTION_TASK = "chimera.entities.submit_action"
Name = Annotated[str, Field(min_length=1, max_length=255)]


@contextmanager
def domain_errors() -> Iterator[None]:
    """Map Module 6 errors to 404 / 409 / 422."""
    try:
        yield
    except EntityNotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    except ActionStateError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    except (ActionInputError, ForbiddenEntityReasonError) as exc:
        raise HTTPException(HTTP_422, str(exc)) from exc


def queue(task: str, arg: uuid.UUID) -> bool:
    try:
        send_task(task, [str(arg)])
    except Exception:
        logger.exception("could not queue %s for %s", task, arg)
        return False
    return True


# --------------------------------------------------------------------------- schemas


class EntityIn(BaseModel):
    """An entity the user already owns, entered into the affiliation register."""

    legal_name: str = Field(min_length=1, max_length=255)
    entity_type: EntityType = EntityType.LLC
    tax_classification: TaxClassification = TaxClassification.DISREGARDED
    formation_state: str = Field(pattern=r"^[A-Z]{2}$")
    foreign_qualified_states: list[Annotated[str, Field(pattern=r"^[A-Z]{2}$")]] = []
    dba_names: list[str] = []
    status: EntityStatus = EntityStatus.ACTIVE
    formed_on: date | None = None
    ein: str | None = Field(default=None, pattern=r"^[0-9]{2}-[0-9]{7}$")
    govcon_intended: bool = False
    llc_profile_id: uuid.UUID | None = None


class EntityOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    legal_name: str
    entity_type: EntityType
    tax_classification: TaxClassification
    formation_state: str
    foreign_qualified_states: list[str]
    dba_names: list[str]
    status: EntityStatus
    origin: EntityOrigin
    business_reason: str | None
    reason_text: str | None
    govcon_intended: bool
    opportunity_id: uuid.UUID | None
    ein: str | None
    ein_verified_at: datetime | None
    ein_verified_by: str | None
    provider: str | None
    provider_order_id: str | None
    formed_on: date | None
    annual_receipts: Decimal | None
    employee_count: int | None
    size_figures_as_of: date | None
    size_verified_at: datetime | None
    size_verified_by: str | None
    llc_profile_id: uuid.UUID | None
    register_reviewed_at: datetime | None
    register_reviewed_by: str | None
    created_at: datetime


class Standing(BaseModel):
    entity_id: uuid.UUID
    in_good_standing: bool
    reasons: list[str]


class SizeIn(BaseModel):
    annual_receipts: Decimal = Field(ge=0, max_digits=14, decimal_places=2)
    employee_count: int = Field(ge=0)
    as_of: date
    verified_by: Name


class AggregateOut(BaseModel):
    available: bool
    size: AggregateSize | None = None
    blockers: list[str] = []


class ReviewIn(BaseModel):
    reviewed_by: Name


class EinIn(BaseModel):
    ein: str = Field(pattern=r"^[0-9]{2}-[0-9]{7}$")
    recorded_by: Name


class VerifyIn(BaseModel):
    verified_by: Name


class ProfileLinkIn(BaseModel):
    llc_profile_id: uuid.UUID
    linked_by: Name


class ActionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    entity_id: uuid.UUID
    opportunity_id: uuid.UUID | None
    kind: EntityActionKind
    status: EntityActionStatus
    payload: dict[str, Any]
    cost_estimate: Decimal | None
    annual_cost: Decimal | None
    human_steps: list[dict[str, Any]]
    approved_by: str | None
    approved_at: datetime | None
    rejected_by: str | None
    provider: str | None
    provider_ref: str | None
    submitted_at: datetime | None
    completed_at: datetime | None
    error: str | None
    ein_day: date | None
    created_at: datetime


class ApproveIn(BaseModel):
    approved_by: Name
    legal_name: str | None = Field(
        default=None, max_length=255, description="Required to approve a formation."
    )


class RejectIn(BaseModel):
    rejected_by: Name


class ConfirmIn(BaseModel):
    confirmed_by: Name


class ApproveOut(BaseModel):
    action: ActionOut
    submit_queued: bool


class ProposedPlan(BaseModel):
    plan: EntityPlan
    actions: list[ActionOut]


class DeadlineOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    entity_id: uuid.UUID
    kind: str
    jurisdiction: str
    due_date: date
    done_at: datetime | None
    done_by: str | None
    description: str | None
    source: str


class DoneIn(BaseModel):
    done_by: Name


class AgreementIn(BaseModel):
    counterparty_entity_id: uuid.UUID
    signed_on: date
    recorded_by: Name
    expires_on: date | None = None
    document_ref: str | None = Field(default=None, max_length=2000)


class AgreementOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    entity_id: uuid.UUID
    counterparty_entity_id: uuid.UUID
    signed_on: date
    recorded_by: str
    expires_on: date | None
    document_ref: str | None


class DraftOut(BaseModel):
    markdown: str


# --------------------------------------------------------------------------- register


@router.get("/entities", response_model=list[EntityOut])
async def list_entities(
    session: Session, status_: Annotated[EntityStatus | None, Query(alias="status")] = None
) -> list[LegalEntity]:
    stmt = select(LegalEntity).order_by(LegalEntity.created_at)
    if status_ is not None:
        stmt = stmt.where(LegalEntity.status == status_)
    return list((await session.scalars(stmt)).all())


@router.post("/entities", response_model=EntityOut, status_code=status.HTTP_201_CREATED)
async def register_entity(body: EntityIn, session: Session) -> LegalEntity:
    """Enter an entity the user already owns. Its EIN, if given, still needs verification."""
    if body.status not in (EntityStatus.FORMED, EntityStatus.ACTIVE, EntityStatus.DISSOLVING):
        raise HTTPException(HTTP_422, "register an existing entity as FORMED, ACTIVE or DISSOLVING")
    if body.llc_profile_id and await session.get(LLCComplianceProfile, body.llc_profile_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "LLC profile not found")
    entity = LegalEntity(**body.model_dump(), origin=EntityOrigin.EXTERNAL)
    session.add(entity)
    await session.flush()
    if entity.status is EntityStatus.ACTIVE:
        await ensure_deadlines(session, entity, datetime.now(UTC).date())
    await session.commit()
    return entity


@router.get("/entities/size/aggregate", response_model=AggregateOut)
async def get_aggregate_size(session: Session) -> AggregateOut:
    """Size summed over the register; unavailable unless every figure is verified and fresh."""
    size = await aggregate_size(session)
    if size is not None:
        return AggregateOut(available=True, size=size)
    _entities, blockers = await size_blockers(session)
    return AggregateOut(available=False, blockers=blockers)


@router.post("/entities/register-review", response_model=list[EntityOut])
async def review_register(body: ReviewIn, session: Session) -> list[LegalEntity]:
    """The human confirms the register lists every entity they own or control."""
    now = datetime.now(UTC)
    rows = await session.scalars(
        select(LegalEntity).where(
            LegalEntity.status.not_in((EntityStatus.DISSOLVED, EntityStatus.REJECTED))
        )
    )
    entities = list(rows.all())
    for entity in entities:
        entity.register_reviewed_at = now
        entity.register_reviewed_by = body.reviewed_by
    await session.commit()
    return entities


# --------------------------------------------------------------------------- plans


@router.get("/entities/plan/{opportunity_id}", response_model=EntityPlan)
async def view_plan(
    opportunity_id: uuid.UUID,
    session: Session,
    reason: str | None = None,
    reason_text: str | None = None,
    dba_name: str | None = None,
    entity_id: uuid.UUID | None = None,
) -> EntityPlan:
    """The entity plan for one opportunity. Read-only."""
    opportunity = await session.get(Opportunity, opportunity_id)
    if opportunity is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "opportunity not found")
    request = PlanRequest(
        reason=reason, reason_text=reason_text, dba_name=dba_name, entity_id=entity_id
    )
    return await plan_for_opportunity(session, opportunity, request=request)


@router.post("/entities/plan/{opportunity_id}", response_model=ProposedPlan)
async def propose_plan(
    opportunity_id: uuid.UUID, body: PlanRequest, session: Session
) -> ProposedPlan:
    """Plan and record the PROPOSED actions (e.g. with a requested new-entity reason)."""
    with domain_errors():
        plan, actions = await plan_and_propose(session, opportunity_id, request=body)
    await session.commit()
    return ProposedPlan(plan=plan, actions=[ActionOut.model_validate(a) for a in actions])


# --------------------------------------------------------------------------- actions


@router.get("/entities/actions", response_model=list[ActionOut])
async def list_actions(
    session: Session,
    status_: Annotated[EntityActionStatus | None, Query(alias="status")] = None,
    entity_id: uuid.UUID | None = None,
) -> list[EntityAction]:
    stmt = select(EntityAction).order_by(EntityAction.created_at)
    if status_ is not None:
        stmt = stmt.where(EntityAction.status == status_)
    if entity_id is not None:
        stmt = stmt.where(EntityAction.entity_id == entity_id)
    return list((await session.scalars(stmt)).all())


@router.get("/entities/actions/{action_id}", response_model=ActionOut)
async def read_action(action_id: uuid.UUID, session: Session) -> EntityAction:
    action = await session.get(EntityAction, action_id)
    if action is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "entity action not found")
    return action


@router.post("/entities/actions/{action_id}/approve", response_model=ApproveOut)
async def approve(action_id: uuid.UUID, body: ApproveIn, session: Session) -> ApproveOut:
    """Approve a PROPOSED action; a worker then submits it."""
    with domain_errors():
        action = await approve_action(
            session, action_id, body.approved_by, legal_name=body.legal_name
        )
    await session.commit()
    queued = queue(SUBMIT_ACTION_TASK, action.id)
    return ApproveOut(action=ActionOut.model_validate(action), submit_queued=queued)


@router.post("/entities/actions/{action_id}/reject", response_model=ActionOut)
async def reject(action_id: uuid.UUID, body: RejectIn, session: Session) -> EntityAction:
    with domain_errors():
        action = await reject_action(session, action_id, body.rejected_by)
    await session.commit()
    return action


@router.post("/entities/actions/{action_id}/steps/{step_id}/confirm", response_model=ActionOut)
async def confirm(
    action_id: uuid.UUID, step_id: str, body: ConfirmIn, session: Session
) -> EntityAction:
    """The human confirms they did one checklist step. The only way a step is marked done."""
    with domain_errors():
        action = await confirm_step(session, action_id, step_id, body.confirmed_by)
    await session.commit()
    return action


# --------------------------------------------------------------------------- deadlines


@router.get("/entities/deadlines", response_model=list[DeadlineOut])
async def list_deadlines(
    session: Session, entity_id: uuid.UUID | None = None, open_only: bool = True
) -> list[ComplianceDeadline]:
    stmt = select(ComplianceDeadline).order_by(ComplianceDeadline.due_date)
    if entity_id is not None:
        stmt = stmt.where(ComplianceDeadline.entity_id == entity_id)
    if open_only:
        stmt = stmt.where(ComplianceDeadline.done_at.is_(None))
    return list((await session.scalars(stmt)).all())


@router.post("/entities/deadlines/{deadline_id}/done", response_model=DeadlineOut)
async def mark_deadline_done(
    deadline_id: uuid.UUID, body: DoneIn, session: Session
) -> ComplianceDeadline:
    """The human filed it. The next occurrence is scheduled."""
    deadline = await session.get(ComplianceDeadline, deadline_id)
    if deadline is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "deadline not found")
    if deadline.done_at is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "deadline is already done")
    now = datetime.now(UTC)
    deadline.done_at = now
    deadline.done_by = body.done_by
    entity = await session.get(LegalEntity, deadline.entity_id)
    await session.flush()
    if entity is not None and entity.status is EntityStatus.ACTIVE:
        await ensure_deadlines(session, entity, now.date())
    await session.commit()
    return deadline


# --------------------------------------------------------------------------- one entity
# (after the static /entities/... paths, so "actions" is never read as an id)


@router.get("/entities/{entity_id}", response_model=EntityOut)
async def read_entity(entity_id: uuid.UUID, session: Session) -> LegalEntity:
    with domain_errors():
        return await get_entity(session, entity_id)


@router.get("/entities/{entity_id}/standing", response_model=Standing)
async def read_standing(entity_id: uuid.UUID, session: Session) -> Standing:
    ok, reasons = await entity_in_good_standing(session, entity_id)
    return Standing(entity_id=entity_id, in_good_standing=ok, reasons=reasons)


@router.post("/entities/{entity_id}/size", response_model=EntityOut)
async def record_size(entity_id: uuid.UUID, body: SizeIn, session: Session) -> LegalEntity:
    """Record figures the human verified (receipts, employees, as-of date)."""
    with domain_errors():
        entity = await get_entity(session, entity_id)
    entity.annual_receipts = body.annual_receipts
    entity.employee_count = body.employee_count
    entity.size_figures_as_of = body.as_of
    entity.size_verified_at = datetime.now(UTC)
    entity.size_verified_by = body.verified_by
    await session.commit()
    return entity


@router.post("/entities/{entity_id}/ein", response_model=EntityOut)
async def record_ein(entity_id: uuid.UUID, body: EinIn, session: Session) -> LegalEntity:
    """Record the EIN. It counts only after a human verifies it against the IRS letter."""
    with domain_errors():
        entity = await get_entity(session, entity_id)
    if entity.ein != body.ein:
        entity.ein = body.ein
        entity.ein_verified_at = None
        entity.ein_verified_by = None
    await session.commit()
    return entity


@router.post("/entities/{entity_id}/ein/verify", response_model=EntityOut)
async def verify_ein(entity_id: uuid.UUID, body: VerifyIn, session: Session) -> LegalEntity:
    with domain_errors():
        entity = await get_entity(session, entity_id)
    if entity.ein is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "record the EIN first")
    entity.ein_verified_at = datetime.now(UTC)
    entity.ein_verified_by = body.verified_by
    await refresh_entity(session, entity)
    await session.commit()
    return entity


@router.post("/entities/{entity_id}/llc-profile", response_model=EntityOut)
async def link_llc_profile(
    entity_id: uuid.UUID, body: ProfileLinkIn, session: Session
) -> LegalEntity:
    """Link the entity to its verified SAM registration (entered via /llc-profiles)."""
    with domain_errors():
        entity = await get_entity(session, entity_id)
    if await session.get(LLCComplianceProfile, body.llc_profile_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "LLC profile not found")
    entity.llc_profile_id = body.llc_profile_id
    await session.flush()
    await refresh_entity(session, entity)
    if entity.status is EntityStatus.ACTIVE:
        await ensure_deadlines(session, entity, datetime.now(UTC).date())
    await session.commit()
    return entity


# --------------------------------------------------------------------------- intercompany


@router.get("/entities/{entity_id}/intercompany-agreements", response_model=list[AgreementOut])
async def list_agreements(entity_id: uuid.UUID, session: Session) -> list[IntercompanyAgreement]:
    rows = await session.scalars(
        select(IntercompanyAgreement).where(IntercompanyAgreement.entity_id == entity_id)
    )
    return list(rows.all())


@router.post(
    "/entities/{entity_id}/intercompany-agreements",
    response_model=AgreementOut,
    status_code=status.HTTP_201_CREATED,
)
async def record_agreement(
    entity_id: uuid.UUID, body: AgreementIn, session: Session
) -> IntercompanyAgreement:
    """Record a signed agreement on this entity's side. Transfers need both sides recorded."""
    with domain_errors():
        await get_entity(session, entity_id)
        await get_entity(session, body.counterparty_entity_id)
    agreement = IntercompanyAgreement(entity_id=entity_id, **body.model_dump())
    session.add(agreement)
    await session.commit()
    return agreement


@router.get("/entities/{entity_id}/intercompany-agreements/draft", response_model=DraftOut)
async def draft_agreement(
    entity_id: uuid.UUID,
    counterparty_entity_id: uuid.UUID,
    session: Session,
    services: str = "the services described in each statement of work",
    fee_basis: str = "cost plus a reasonable markup, at arm's length",
    signer_name: str = "[member name]",
) -> DraftOut:
    """A draft intercompany services agreement (this entity provides the services)."""
    with domain_errors():
        provider = await get_entity(session, entity_id)
        recipient = await get_entity(session, counterparty_entity_id)
    return DraftOut(
        markdown=intercompany_services_agreement(
            provider_name=provider.legal_name,
            provider_state=provider.formation_state,
            recipient_name=recipient.legal_name,
            recipient_state=recipient.formation_state,
            services=services,
            fee_basis=fee_basis,
            signer_name=signer_name,
            effective_date=datetime.now(UTC).date(),
        )
    )
