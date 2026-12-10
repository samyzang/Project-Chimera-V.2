"""Module 7 endpoints: research topics, runs, findings, proposals, the advisor chat, budget.

Research only ever produces findings. Promoting a finding makes a proposal;
deciding a proposal records the human's decision and, on acceptance, an
implementation brief to hand on. No endpoint changes Chimera's code, settings,
dependencies, prompts or invariants. 404: unknown id; 409: wrong state or cap;
422: content that cannot be accepted; 503: the advisor is switched off.
"""

from __future__ import annotations

import logging
import re
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import or_, select

from chimera.advisor.budget import BudgetStatus, budget_status
from chimera.advisor.chat import AdvisorDisabledError, ask
from chimera.advisor.enums import (
    Effort,
    FindingKind,
    MessageRole,
    ProposalOrigin,
    ProposalStatus,
    Risk,
    RunStatus,
    RunTrigger,
    TopicKind,
)
from chimera.advisor.findings import (
    AdvisorConflictError,
    AdvisorNotFoundError,
    InvalidProposalDecisionError,
    decide,
    promote,
)
from chimera.advisor.repo import RepoReader
from chimera.advisor.sanitize import check_public_text
from chimera.advisor.settings import AdvisorSettings, get_advisor_settings
from chimera.advisor.topics import ensure_default_topics
from chimera.api.deps import Session, send_task
from chimera.core.config import get_settings
from chimera.core.errors import LLMError
from chimera.core.llm import AnthropicLLM, StructuredLLM
from chimera.db.models import (
    AdvisorFinding,
    AdvisorMessage,
    AdvisorProposal,
    AdvisorRun,
    AdvisorThread,
    AdvisorTopic,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/advisor", tags=["advisor"])

HTTP_422 = status.HTTP_422_UNPROCESSABLE_CONTENT
RUN_TOPIC_TASK = "chimera.advisor.run_topic"
Name = Annotated[str, Field(min_length=1, max_length=255)]
_SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{1,62}[a-z0-9]$")


def get_advisor_llm() -> StructuredLLM:
    """The main configured model, for the advisor chat. Overridden in tests."""
    return AnthropicLLM(get_settings())


def get_repo_reader() -> RepoReader:
    return RepoReader()


AdvSettings = Annotated[AdvisorSettings, Depends(get_advisor_settings)]
AdvisorLLM = Annotated[StructuredLLM, Depends(get_advisor_llm)]
Repo = Annotated[RepoReader, Depends(get_repo_reader)]


@contextmanager
def advisor_errors() -> Iterator[None]:
    try:
        yield
    except AdvisorNotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    except (AdvisorConflictError, InvalidProposalDecisionError) as exc:
        code = status.HTTP_409_CONFLICT
        if isinstance(exc, InvalidProposalDecisionError):
            code = HTTP_422
        raise HTTPException(code, str(exc)) from exc
    except AdvisorDisabledError as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc)) from exc


def _queue(topic_id: uuid.UUID, run_id: uuid.UUID) -> bool:
    try:
        send_task(RUN_TOPIC_TASK, [str(topic_id), str(run_id)])
    except Exception:
        logger.exception("could not queue advisor run %s", run_id)
        return False
    return True


def _public_or_422(*texts: str | None) -> None:
    reasons = check_public_text("\n".join(t for t in texts if t))
    if reasons:
        raise HTTPException(
            HTTP_422,
            "research topics become web and GitHub queries, so they may hold only public "
            "material; this one " + "; ".join(reasons),
        )


# --------------------------------------------------------------------------- schemas


class TopicIn(BaseModel):
    slug: str | None = Field(default=None, pattern=_SLUG.pattern)
    title: str = Field(min_length=3, max_length=200)
    kind: TopicKind = TopicKind.CUSTOM
    description: str = Field(min_length=10, max_length=4000)
    cadence_hours: int | None = Field(default=None, ge=1, le=24 * 90)
    enabled: bool = True
    created_by: Name = "user"


class TopicPatch(BaseModel):
    title: str | None = Field(default=None, min_length=3, max_length=200)
    description: str | None = Field(default=None, min_length=10, max_length=4000)
    cadence_hours: int | None = Field(default=None, ge=1, le=24 * 90)
    enabled: bool | None = None


class TopicOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    slug: str
    title: str
    kind: TopicKind
    description: str
    cadence_hours: int | None
    enabled: bool
    last_run_at: datetime | None
    next_due_at: datetime | None
    created_by: str
    created_at: datetime


class RunIn(BaseModel):
    topic_id: uuid.UUID
    requested_by: Name = "user"


class RunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    topic_id: uuid.UUID
    status: RunStatus
    trigger: RunTrigger
    requested_by: str | None
    model: str | None
    stop_reason: str | None
    stop_detail: str | None
    started_at: datetime | None
    finished_at: datetime | None
    created_at: datetime
    turns: int
    input_tokens: int
    output_tokens: int
    cache_read_tokens: int
    cache_write_tokens: int
    web_search_requests: int
    web_fetch_requests: int
    github_requests: int
    tool_calls: int
    estimated_cost_usd: Decimal
    findings_new: int
    findings_seen_again: int
    findings_rejected: int


class FindingOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    kind: FindingKind
    title: str
    summary: str
    sources: list[str]
    confidence: float
    affected: list[str]
    proposed_change: str
    effort: Effort
    risk: Risk
    verification_steps: list[str]
    touches_invariant: bool
    invariant_refs: list[str]
    provenance: dict[str, Any] | None
    redactions: int
    topic_id: uuid.UUID | None
    first_run_id: uuid.UUID | None
    last_run_id: uuid.UUID | None
    seen_count: int
    last_seen_at: datetime
    created_at: datetime
    proposal_id: uuid.UUID | None = None
    proposal_status: ProposalStatus | None = None


class RunDetail(RunOut):
    brief: str | None
    findings: list[FindingOut]


class PromoteIn(BaseModel):
    promoted_by: Name


class ProposalOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    finding_id: uuid.UUID
    status: ProposalStatus
    origin: ProposalOrigin
    promoted_by: str | None
    touches_invariant: bool
    invariant_refs: list[str]
    needs_tool_review: bool
    provenance: dict[str, Any] | None
    decided_by: str | None
    decided_at: datetime | None
    decision_note: str | None
    snoozed_until: datetime | None
    has_brief: bool = False
    created_at: datetime
    finding: FindingOut | None = None


class DecisionIn(BaseModel):
    decision: ProposalStatus
    decided_by: Name
    note: str | None = Field(default=None, max_length=4000)
    snoozed_until: datetime | None = None
    acknowledge_invariants: bool = Field(
        default=False,
        description="Required to accept a proposal that touches CLAUDE.md invariants.",
    )


class AskIn(BaseModel):
    question: str = Field(min_length=3, max_length=4000)
    thread_id: uuid.UUID | None = None


class MessageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    role: MessageRole
    content: str
    citations: list[dict[str, Any]]
    research_run_id: uuid.UUID | None
    created_at: datetime


class AskOut(BaseModel):
    thread_id: uuid.UUID
    question: MessageOut
    answer: MessageOut
    research_run_id: uuid.UUID | None
    research_queued: bool
    research_refused: list[str]


class ThreadOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    title: str
    created_at: datetime
    updated_at: datetime


class ThreadDetail(ThreadOut):
    messages: list[MessageOut]


# --------------------------------------------------------------------------- helpers


async def _proposals_for(
    session: Session, ids: list[uuid.UUID]
) -> dict[uuid.UUID, AdvisorProposal]:
    if not ids:
        return {}
    rows = (
        await session.scalars(select(AdvisorProposal).where(AdvisorProposal.finding_id.in_(ids)))
    ).all()
    return {p.finding_id: p for p in rows}


def _finding_out(f: AdvisorFinding, p: AdvisorProposal | None) -> FindingOut:
    out = FindingOut.model_validate(f)
    if p is not None:
        out.proposal_id, out.proposal_status = p.id, p.status
    return out


def _proposal_out(p: AdvisorProposal, finding: AdvisorFinding | None = None) -> ProposalOut:
    out = ProposalOut.model_validate(p)
    out.has_brief = p.implementation_brief is not None
    if finding is not None:
        out.finding = _finding_out(finding, p)
    return out


async def _get(session: Session, model: Any, ident: uuid.UUID, what: str) -> Any:
    row = await session.get(model, ident)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"no {what} {ident}")
    return row


# --------------------------------------------------------------------------- topics


@router.get("/topics", response_model=list[TopicOut])
async def list_topics(session: Session) -> list[AdvisorTopic]:
    if await ensure_default_topics(session):
        await session.commit()
    rows = await session.scalars(
        select(AdvisorTopic).order_by(AdvisorTopic.created_at, AdvisorTopic.slug)
    )
    return list(rows.all())


@router.post("/topics", response_model=TopicOut, status_code=status.HTTP_201_CREATED)
async def create_topic(body: TopicIn, session: Session) -> AdvisorTopic:
    _public_or_422(body.title, body.description)
    slug = body.slug or re.sub(r"[^a-z0-9]+", "-", body.title.lower()).strip("-")[:56]
    if await session.scalar(select(AdvisorTopic).where(AdvisorTopic.slug == slug)):
        slug = f"{slug[:55]}-{uuid.uuid4().hex[:8]}"
    topic = AdvisorTopic(
        slug=slug,
        title=body.title,
        kind=body.kind,
        description=body.description,
        cadence_hours=body.cadence_hours,
        enabled=body.enabled,
        created_by=body.created_by,
    )
    session.add(topic)
    await session.commit()
    return topic


@router.get("/topics/{topic_id}", response_model=TopicOut)
async def get_topic(topic_id: uuid.UUID, session: Session) -> AdvisorTopic:
    topic: AdvisorTopic = await _get(session, AdvisorTopic, topic_id, "topic")
    return topic


@router.patch("/topics/{topic_id}", response_model=TopicOut)
async def update_topic(topic_id: uuid.UUID, body: TopicPatch, session: Session) -> AdvisorTopic:
    topic: AdvisorTopic = await _get(session, AdvisorTopic, topic_id, "topic")
    _public_or_422(body.title, body.description)
    fields = body.model_fields_set
    if body.title is not None:
        topic.title = body.title
    if body.description is not None:
        topic.description = body.description
    if "cadence_hours" in fields:
        topic.cadence_hours = body.cadence_hours
        topic.next_due_at = None if body.cadence_hours is None else topic.next_due_at
    if body.enabled is not None:
        topic.enabled = body.enabled
    await session.commit()
    return topic


@router.delete("/topics/{topic_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_topic(topic_id: uuid.UUID, session: Session) -> Response:
    topic = await _get(session, AdvisorTopic, topic_id, "topic")
    await session.delete(topic)
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --------------------------------------------------------------------------- runs


@router.get("/runs", response_model=list[RunOut])
async def list_runs(
    session: Session,
    topic_id: uuid.UUID | None = None,
    run_status: Annotated[RunStatus | None, Query(alias="status")] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[AdvisorRun]:
    query = select(AdvisorRun).order_by(AdvisorRun.created_at.desc()).limit(limit)
    if topic_id is not None:
        query = query.where(AdvisorRun.topic_id == topic_id)
    if run_status is not None:
        query = query.where(AdvisorRun.status == run_status)
    return list((await session.scalars(query)).all())


@router.post("/runs", response_model=RunOut, status_code=status.HTTP_202_ACCEPTED)
async def start_run(body: RunIn, session: Session, settings: AdvSettings) -> AdvisorRun:
    if not settings.enabled:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "the advisor is off; set CHIMERA_ADVISOR_ENABLED=true",
        )
    topic: AdvisorTopic = await _get(session, AdvisorTopic, body.topic_id, "topic")
    budget = await budget_status(session, settings)
    if budget.runs_remaining - budget.queued <= 0:
        raise HTTPException(status.HTTP_409_CONFLICT, "today's research run cap is reached")
    if budget.spend_remaining_usd <= 0:
        raise HTTPException(status.HTTP_409_CONFLICT, "today's research spend ceiling is reached")
    run = AdvisorRun(
        topic_id=topic.id,
        status=RunStatus.QUEUED,
        trigger=RunTrigger.MANUAL,
        requested_by=body.requested_by,
    )
    session.add(run)
    await session.commit()
    _queue(topic.id, run.id)
    return run


@router.get("/runs/{run_id}", response_model=RunDetail)
async def get_run(run_id: uuid.UUID, session: Session) -> RunDetail:
    run: AdvisorRun = await _get(session, AdvisorRun, run_id, "run")
    findings = (
        await session.scalars(
            select(AdvisorFinding)
            .where(or_(AdvisorFinding.first_run_id == run.id, AdvisorFinding.last_run_id == run.id))
            .order_by(AdvisorFinding.created_at)
        )
    ).all()
    proposals = await _proposals_for(session, [f.id for f in findings])
    base = RunOut.model_validate(run).model_dump()
    return RunDetail(
        **base,
        brief=run.brief,
        findings=[_finding_out(f, proposals.get(f.id)) for f in findings],
    )


# --------------------------------------------------------------------------- findings


@router.get("/findings", response_model=list[FindingOut])
async def list_findings(
    session: Session,
    kind: FindingKind | None = None,
    min_confidence: Annotated[float | None, Query(ge=0, le=1)] = None,
    touches_invariant: bool | None = None,
    topic_id: uuid.UUID | None = None,
    run_id: uuid.UUID | None = None,
    promoted: bool | None = None,
    q: Annotated[str | None, Query(max_length=200)] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[FindingOut]:
    query = select(AdvisorFinding).order_by(AdvisorFinding.last_seen_at.desc())
    if kind is not None:
        query = query.where(AdvisorFinding.kind == kind)
    if min_confidence is not None:
        query = query.where(AdvisorFinding.confidence >= min_confidence)
    if touches_invariant is not None:
        query = query.where(AdvisorFinding.touches_invariant.is_(touches_invariant))
    if topic_id is not None:
        query = query.where(AdvisorFinding.topic_id == topic_id)
    if run_id is not None:
        query = query.where(
            or_(AdvisorFinding.first_run_id == run_id, AdvisorFinding.last_run_id == run_id)
        )
    if promoted is not None:
        has = select(AdvisorProposal.id).where(AdvisorProposal.finding_id == AdvisorFinding.id)
        query = query.where(has.exists() if promoted else ~has.exists())
    if q:
        like = f"%{q}%"
        query = query.where(
            or_(AdvisorFinding.title.ilike(like), AdvisorFinding.summary.ilike(like))
        )
    rows = (await session.scalars(query.limit(limit).offset(offset))).all()
    proposals = await _proposals_for(session, [f.id for f in rows])
    return [_finding_out(f, proposals.get(f.id)) for f in rows]


@router.get("/findings/{finding_id}", response_model=FindingOut)
async def get_finding(finding_id: uuid.UUID, session: Session) -> FindingOut:
    finding: AdvisorFinding = await _get(session, AdvisorFinding, finding_id, "finding")
    proposals = await _proposals_for(session, [finding.id])
    return _finding_out(finding, proposals.get(finding.id))


@router.post("/findings/{finding_id}/promote", response_model=ProposalOut)
async def promote_finding(
    finding_id: uuid.UUID, body: PromoteIn, session: Session, response: Response
) -> ProposalOut:
    with advisor_errors():
        proposal, created = await promote(session, finding_id, promoted_by=body.promoted_by)
    await session.commit()
    response.status_code = status.HTTP_201_CREATED if created else status.HTTP_200_OK
    return _proposal_out(proposal)


# --------------------------------------------------------------------------- proposals


@router.get("/proposals", response_model=list[ProposalOut])
async def list_proposals(
    session: Session,
    proposal_status: Annotated[ProposalStatus | None, Query(alias="status")] = None,
    touches_invariant: bool | None = None,
    needs_tool_review: bool | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> list[ProposalOut]:
    query = (
        select(AdvisorProposal, AdvisorFinding)
        .join(AdvisorFinding, AdvisorFinding.id == AdvisorProposal.finding_id)
        .order_by(AdvisorProposal.created_at.desc())
        .limit(limit)
    )
    if proposal_status is not None:
        query = query.where(AdvisorProposal.status == proposal_status)
    if touches_invariant is not None:
        query = query.where(AdvisorProposal.touches_invariant.is_(touches_invariant))
    if needs_tool_review is not None:
        query = query.where(AdvisorProposal.needs_tool_review.is_(needs_tool_review))
    rows = (await session.execute(query)).all()
    return [_proposal_out(p, f) for p, f in rows]


@router.get("/proposals/{proposal_id}", response_model=ProposalOut)
async def get_proposal(proposal_id: uuid.UUID, session: Session) -> ProposalOut:
    proposal: AdvisorProposal = await _get(session, AdvisorProposal, proposal_id, "proposal")
    finding = await session.get(AdvisorFinding, proposal.finding_id)
    return _proposal_out(proposal, finding)


@router.post("/proposals/{proposal_id}/decision", response_model=ProposalOut)
async def decide_proposal(
    proposal_id: uuid.UUID, body: DecisionIn, session: Session
) -> ProposalOut:
    with advisor_errors():
        proposal = await decide(
            session,
            proposal_id,
            decision=body.decision,
            decided_by=body.decided_by,
            note=body.note,
            snoozed_until=body.snoozed_until,
            acknowledge_invariants=body.acknowledge_invariants,
        )
    await session.commit()
    finding = await session.get(AdvisorFinding, proposal.finding_id)
    return _proposal_out(proposal, finding)


@router.get(
    "/proposals/{proposal_id}/brief",
    response_class=Response,
    responses={200: {"content": {"text/markdown": {}}}},
)
async def proposal_brief(proposal_id: uuid.UUID, session: Session) -> Response:
    proposal: AdvisorProposal = await _get(session, AdvisorProposal, proposal_id, "proposal")
    if proposal.implementation_brief is None:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "a proposal has an implementation brief once accepted"
        )
    return Response(proposal.implementation_brief, media_type="text/markdown; charset=utf-8")


# --------------------------------------------------------------------------- chat


@router.post("/ask", response_model=AskOut)
async def ask_advisor(
    body: AskIn, session: Session, settings: AdvSettings, llm: AdvisorLLM, repo: Repo
) -> AskOut:
    queued: list[bool] = []

    def queue(name: str, args: list[str]) -> object:
        ok = True
        try:
            send_task(name, args)
        except Exception:
            logger.exception("could not queue %s", name)
            ok = False
        queued.append(ok)
        return ok

    with advisor_errors():
        try:
            result = await ask(
                session,
                question=body.question,
                thread_id=body.thread_id,
                llm=llm,
                settings=settings,
                queue=queue,
                repo=repo,
            )
        except LLMError as exc:
            raise HTTPException(
                status.HTTP_502_BAD_GATEWAY, f"advisor model call failed: {exc}"
            ) from exc
    return AskOut(
        thread_id=result.thread.id,
        question=MessageOut.model_validate(result.question),
        answer=MessageOut.model_validate(result.answer),
        research_run_id=result.research_run.id if result.research_run else None,
        research_queued=bool(queued and queued[0]),
        research_refused=result.research_refused,
    )


@router.get("/threads", response_model=list[ThreadOut])
async def list_threads(
    session: Session, limit: Annotated[int, Query(ge=1, le=200)] = 50
) -> list[AdvisorThread]:
    rows = await session.scalars(
        select(AdvisorThread).order_by(AdvisorThread.updated_at.desc()).limit(limit)
    )
    return list(rows.all())


@router.get("/threads/{thread_id}", response_model=ThreadDetail)
async def get_thread(thread_id: uuid.UUID, session: Session) -> ThreadDetail:
    thread: AdvisorThread = await _get(session, AdvisorThread, thread_id, "thread")
    messages = (
        await session.scalars(
            select(AdvisorMessage)
            .where(AdvisorMessage.thread_id == thread.id)
            .order_by(AdvisorMessage.created_at, AdvisorMessage.id)
        )
    ).all()
    return ThreadDetail(
        **ThreadOut.model_validate(thread).model_dump(),
        messages=[MessageOut.model_validate(m) for m in messages],
    )


# --------------------------------------------------------------------------- budget


@router.get("/budget", response_model=BudgetStatus)
async def get_budget(session: Session, settings: AdvSettings) -> BudgetStatus:
    return await budget_status(session, settings)
