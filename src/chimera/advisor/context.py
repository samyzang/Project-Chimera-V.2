"""What the advisor chat is allowed to see, and nothing more.

The context is built from exactly two places:

* allowlisted repository documents, through :class:`~chimera.advisor.repo.RepoReader`;
* the advisor's own tables (findings, proposals and the thread's messages).

It never queries a workload, task, draft, inbox, vault, entity or money table,
so workload data cannot reach the advisor's model by construction. A test reads
this module's imports to hold it to that. All text is secret-scrubbed again on
the way in.
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from chimera.advisor.repo import Doc, RepoReader
from chimera.advisor.sanitize import scrub_secrets
from chimera.advisor.settings import AdvisorSettings
from chimera.db.models import AdvisorFinding, AdvisorMessage, AdvisorProposal

ALWAYS_INCLUDED = ("CLAUDE.md", "README.md")
_WORD = re.compile(r"[a-z0-9][a-z0-9_.-]{2,}")
_STOP = frozenset(
    {
        "the",
        "and",
        "for",
        "with",
        "that",
        "this",
        "what",
        "which",
        "how",
        "does",
        "should",
        "can",
        "are",
        "from",
        "into",
        "about",
        "chimera",
        "there",
        "their",
        "would",
        "could",
    }
)


@dataclass
class AdvisorContext:
    docs: str
    findings: str
    history: str
    doc_refs: set[str] = field(default_factory=set)
    finding_refs: set[str] = field(default_factory=set)
    proposal_refs: set[str] = field(default_factory=set)


@dataclass(frozen=True)
class _Chunk:
    path: str
    text: str


def _chunks(doc: Doc, size: int = 6000) -> list[_Chunk]:
    parts = re.split(r"\n(?=## )", doc.text)
    out: list[_Chunk] = []
    for part in parts:
        for i in range(0, len(part), size):
            out.append(_Chunk(doc.path, part[i : i + size]))
    return out


def _terms(text: str) -> set[str]:
    return {w for w in _WORD.findall(text.lower()) if w not in _STOP}


def select_docs(docs: list[Doc], question: str, max_chars: int) -> tuple[str, set[str]]:
    """Core docs first, then the chunks that share most words with the question."""
    picked: list[_Chunk] = []
    used = 0
    for doc in docs:
        if doc.path in ALWAYS_INCLUDED:
            chunk = _Chunk(doc.path, doc.text[: max_chars // 4])
            picked.append(chunk)
            used += len(chunk.text)
    terms = _terms(question)
    scored = [
        (len(terms & _terms(c.text)), i, c)
        for i, c in enumerate(
            ch for d in docs if d.path not in ALWAYS_INCLUDED for ch in _chunks(d)
        )
    ]
    for score, _, chunk in sorted(scored, key=lambda t: (-t[0], t[1])):
        if score == 0 or used + len(chunk.text) > max_chars:
            continue
        picked.append(chunk)
        used += len(chunk.text)
    text = "\n\n".join(f'<doc path="{c.path}">\n{c.text}\n</doc>' for c in picked)
    return scrub_secrets(text).text, {c.path for c in picked}


async def build_context(
    session: AsyncSession,
    *,
    question: str,
    thread_id: uuid.UUID | None,
    settings: AdvisorSettings,
    repo: RepoReader,
) -> AdvisorContext:
    docs, doc_refs = select_docs(repo.docs(), question, settings.chat_context_max_chars)

    findings = (
        await session.scalars(
            select(AdvisorFinding)
            .order_by(AdvisorFinding.last_seen_at.desc())
            .limit(settings.chat_findings_limit)
        )
    ).all()
    proposals = {
        p.finding_id: p
        for p in (
            await session.scalars(
                select(AdvisorProposal).where(
                    AdvisorProposal.finding_id.in_([f.id for f in findings])
                )
            )
        ).all()
    }
    lines: list[str] = []
    for f in findings:
        p = proposals.get(f.id)
        head = (
            f"[finding {f.id}] {f.kind.value.lower()}, confidence {f.confidence:.2f}, "
            f"seen {f.seen_count}x, last {f.last_seen_at.date()}"
        )
        if p is not None:
            head += f"; [proposal {p.id}] {p.status.value}"
        if f.touches_invariant:
            head += f"; touches invariants: {', '.join(f.invariant_refs)}"
        lines.append(
            f"{head}\n  title: {f.title}\n  summary: {f.summary[:1200]}\n"
            f"  affected: {', '.join(f.affected) or '-'}\n"
            f"  proposed change: {f.proposed_change[:1200]}\n  sources: {', '.join(f.sources[:5])}"
        )
    findings_text = scrub_secrets("\n\n".join(lines) or "No findings yet.").text

    history = ""
    if thread_id is not None and settings.chat_history_messages:
        messages = (
            await session.scalars(
                select(AdvisorMessage)
                .where(AdvisorMessage.thread_id == thread_id)
                .order_by(AdvisorMessage.created_at.desc())
                .limit(settings.chat_history_messages)
            )
        ).all()
        history = "\n\n".join(
            f"{m.role.value.lower()}: {m.content[:2000]}" for m in reversed(messages)
        )
    return AdvisorContext(
        docs=docs,
        findings=findings_text,
        history=scrub_secrets(history or "(new conversation)").text,
        doc_refs=doc_refs,
        finding_refs={str(f.id) for f in findings},
        proposal_refs={str(p.id) for p in proposals.values()},
    )
