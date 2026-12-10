"""The advisor chat: answers from allowlisted docs and findings, with citations.

It uses the main configured model through :class:`~chimera.core.llm.StructuredLLM`.
No engagement policy applies because no workload data is ever in the prompt
(see :mod:`chimera.advisor.context`). When the user asks for new research it
creates an on-demand topic and queues a run; it never researches inline.
"""

from __future__ import annotations

import secrets
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession

from chimera.advisor.context import build_context
from chimera.advisor.enums import MessageRole, RunStatus, RunTrigger, TopicKind
from chimera.advisor.findings import AdvisorError, AdvisorNotFoundError
from chimera.advisor.repo import RepoReader
from chimera.advisor.sanitize import check_public_text, neutralise
from chimera.advisor.schemas import AdvisorAnswer, Citation
from chimera.advisor.settings import AdvisorSettings
from chimera.core.llm import StructuredLLM
from chimera.core.prompts import PromptLoader, get_prompt_loader
from chimera.db.models import AdvisorMessage, AdvisorRun, AdvisorThread, AdvisorTopic

RUN_TOPIC_TASK = "chimera.advisor.run_topic"


class AdvisorDisabledError(AdvisorError):
    """CHIMERA_ADVISOR_ENABLED is off."""


@dataclass
class AskResult:
    thread: AdvisorThread
    question: AdvisorMessage
    answer: AdvisorMessage
    research_run: AdvisorRun | None
    research_refused: list[str]


def _valid_citations(answer: AdvisorAnswer, refs: dict[str, set[str]]) -> list[Citation]:
    seen: set[tuple[str, str]] = set()
    out: list[Citation] = []
    for c in answer.citations:
        ref = c.ref.strip()
        if ref in refs[c.kind] and (c.kind, ref) not in seen:
            seen.add((c.kind, ref))
            out.append(Citation(kind=c.kind, ref=ref))
    return out


async def create_research_run(
    session: AsyncSession,
    *,
    title: str,
    brief: str,
    trigger: RunTrigger,
    requested_by: str,
) -> tuple[AdvisorRun | None, list[str]]:
    """An on-demand topic and a QUEUED run for it, if the text is public material."""
    title = neutralise(title, max_chars=200)
    brief = neutralise(brief, max_chars=2000)
    reasons = check_public_text(f"{title}\n{brief}")
    if reasons or not title or not brief:
        return None, reasons or ["empty research request"]
    topic = AdvisorTopic(
        slug=f"adhoc-{secrets.token_hex(4)}",
        title=title,
        kind=TopicKind.CUSTOM,
        description=brief,
        cadence_hours=None,
        enabled=True,
        created_by=requested_by,
    )
    session.add(topic)
    await session.flush()
    run = AdvisorRun(
        topic_id=topic.id, status=RunStatus.QUEUED, trigger=trigger, requested_by=requested_by
    )
    session.add(run)
    await session.flush()
    return run, []


async def ask(
    session: AsyncSession,
    *,
    question: str,
    thread_id: uuid.UUID | None,
    llm: StructuredLLM,
    settings: AdvisorSettings,
    queue: Callable[[str, list[str]], object],
    repo: RepoReader | None = None,
    prompts: PromptLoader | None = None,
) -> AskResult:
    if not settings.enabled:
        raise AdvisorDisabledError("the advisor is off; set CHIMERA_ADVISOR_ENABLED=true")
    if thread_id is None:
        thread = AdvisorThread(title=neutralise(question, max_chars=120) or "Advisor thread")
        session.add(thread)
        await session.flush()
    else:
        found = await session.get(AdvisorThread, thread_id)
        if found is None:
            raise AdvisorNotFoundError(f"no advisor thread {thread_id}")
        thread = found
    thread.updated_at = datetime.now(UTC)

    context = await build_context(
        session,
        question=question,
        thread_id=thread.id,
        settings=settings,
        repo=repo or RepoReader(),
    )
    user_message = AdvisorMessage(thread_id=thread.id, role=MessageRole.USER, content=question)
    session.add(user_message)
    await session.commit()

    loader = prompts or get_prompt_loader()
    answer = await llm.generate(
        system=loader.render("advisor/advisor_system"),
        user=loader.render(
            "advisor/advisor_question",
            history=context.history,
            question=question,
            findings=context.findings,
            docs=context.docs,
        ),
        schema=AdvisorAnswer,
        policy=None,  # public docs and research findings only; no workload data
    )
    citations = _valid_citations(
        answer,
        {
            "doc": context.doc_refs,
            "finding": context.finding_refs,
            "proposal": context.proposal_refs,
        },
    )

    run: AdvisorRun | None = None
    refused: list[str] = []
    if answer.start_research is not None:
        run, refused = await create_research_run(
            session,
            title=answer.start_research.title,
            brief=answer.start_research.brief,
            trigger=RunTrigger.ADVISOR,
            requested_by="advisor chat",
        )
    content = answer.answer
    if refused:
        content += (
            "\n\n(Research was not started: the request "
            + "; ".join(refused)
            + ". Rephrase it in public terms only.)"
        )
    reply = AdvisorMessage(
        thread_id=thread.id,
        role=MessageRole.ASSISTANT,
        content=content,
        citations=[c.model_dump() for c in citations],
        research_run_id=run.id if run else None,
    )
    session.add(reply)
    await session.commit()
    if run is not None:
        queue(RUN_TOPIC_TASK, [str(run.topic_id), str(run.id)])
    return AskResult(thread, user_message, reply, run, refused)
