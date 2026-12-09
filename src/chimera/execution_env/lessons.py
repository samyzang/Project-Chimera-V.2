"""Corroborated lessons: a guard against memory poisoning.

A single reviewer edit never becomes a lesson. Each material correction is
split into small normalised changes (and the reviewer's note) and stored as
:class:`~chimera.db.models.LessonCandidate` rows. A change is promoted, and
only then retained in the engagement's Hindsight bank, once
``CHIMERA_LESSON_MIN_CORROBORATIONS`` (default 3, never fewer than 2)
corrections from distinct tasks agree on it.

"Agree" means the same normalised change: the words removed and the words
added, compared case-insensitively with whitespace collapsed and words and
punctuation tokenised; or the same normalised reviewer note. A task and the
clarification re-runs of the same inbound item count as one vote.

Retains go through :class:`LessonMemory`, whose implementation
(:class:`chimera.integrations.hindsight_memory.SwarmMemory`) checks the
engagement's policy with ``require_llm_route_allowed`` before anything is sent.
"""

from __future__ import annotations

import difflib
import hashlib
import logging
import re
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal, Protocol, cast

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from chimera.core.errors import DataPolicyError, ExternalToolError
from chimera.core.policy import EngagementPolicy
from chimera.db.models import LessonCandidate
from chimera.execution_env.settings import ExecutionSettings

logger = logging.getLogger(__name__)

_TOKEN = re.compile(r"\w+|[^\w\s]")
_WORD = re.compile(r"\w")

LessonKind = Literal["edit", "note"]


class LessonMemory(Protocol):
    """Where promoted lessons go. Implementations must check the engagement's policy."""

    async def record_lesson(
        self, policy: EngagementPolicy, *, lesson_key: str, content: str, support: int
    ) -> None: ...


@dataclass(frozen=True)
class Change:
    """One normalised piece of a correction."""

    kind: LessonKind
    removed: str
    added: str

    @property
    def key(self) -> str:
        raw = "\x1f".join((self.kind, self.removed, self.added)).encode()
        return hashlib.sha256(raw).hexdigest()


def _tokens(text: str) -> list[str]:
    return _TOKEN.findall(text.casefold())


def normalise(text: str) -> str:
    """Lower-cased, tokenised text with single spaces: the form agreement is judged on."""
    return " ".join(_tokens(text))


def correction_changes(
    draft: str, corrected: str, note: str | None, *, max_chars: int
) -> list[Change]:
    """The normalised changes in one correction, plus its note. Deduplicated.

    Changes that touch only punctuation, and long rewrites (over ``max_chars``),
    are dropped: they are not reusable lessons.
    """
    before, after = _tokens(draft), _tokens(corrected)
    matcher = difflib.SequenceMatcher(None, before, after, autojunk=False)
    changes: dict[str, Change] = {}
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            continue
        change = Change("edit", " ".join(before[i1:i2]), " ".join(after[j1:j2]))
        text = change.removed + change.added
        if not _WORD.search(text) or len(text) > max_chars:
            continue
        changes.setdefault(change.key, change)
    normalised_note = normalise(note or "")
    if _WORD.search(normalised_note) and len(normalised_note) <= max_chars:
        change = Change("note", "", normalised_note)
        changes.setdefault(change.key, change)
    return list(changes.values())


def lesson_text(change: Change, support: int) -> str:
    """What is retained in memory for a promoted lesson (only the change, no task text)."""
    prefix = f"Lesson confirmed by {support} independent reviewer corrections:"
    if change.kind == "note":
        return f"{prefix} the reviewer asked: {change.added}"
    if change.removed and change.added:
        return f'{prefix} replace "{change.removed}" with "{change.added}".'
    if change.removed:
        return f'{prefix} remove "{change.removed}".'
    return f'{prefix} add "{change.added}".'


def origin_of(task_id: uuid.UUID, task_input: dict[str, Any] | None) -> uuid.UUID:
    """The task an inbound item first ran as (clarification re-runs point back to it)."""
    raw = (task_input or {}).get("origin_task_id")
    try:
        return uuid.UUID(str(raw)) if raw else task_id
    except ValueError:
        return task_id


async def record_candidates(
    session: AsyncSession,
    *,
    workload_id: uuid.UUID,
    task_id: uuid.UUID,
    origin_task_id: uuid.UUID,
    task_type: str | None,
    draft: str,
    corrected: str,
    note: str | None,
    settings: ExecutionSettings,
) -> list[str]:
    """Store one correction as candidates; return the keys now corroborated but not promoted.

    A second correction from the same origin task adds no vote. The caller commits.
    """
    changes = correction_changes(draft, corrected, note, max_chars=settings.lesson_max_chars)
    if not changes:
        return []
    await session.execute(
        insert(LessonCandidate)
        .values(
            [
                {
                    "workload_id": workload_id,
                    "task_id": task_id,
                    "origin_task_id": origin_task_id,
                    "lesson_key": c.key,
                    "kind": c.kind,
                    "removed": c.removed,
                    "added": c.added,
                    "task_type": task_type,
                }
                for c in changes
            ]
        )
        .on_conflict_do_nothing(index_elements=["workload_id", "lesson_key", "origin_task_id"])
    )
    rows = await session.execute(
        select(LessonCandidate.lesson_key)
        .where(
            LessonCandidate.workload_id == workload_id,
            LessonCandidate.lesson_key.in_([c.key for c in changes]),
        )
        .group_by(LessonCandidate.lesson_key)
        .having(
            func.count(func.distinct(LessonCandidate.origin_task_id))
            >= settings.lesson_min_corroborations,
            func.count(LessonCandidate.promoted_at) == 0,
        )
    )
    return sorted(rows.scalars())


async def promote_lessons(
    session: AsyncSession,
    memory: LessonMemory,
    policy: EngagementPolicy,
    keys: list[str],
    settings: ExecutionSettings,
    *,
    now: datetime | None = None,
) -> list[str]:
    """Retain each corroborated lesson once and mark its candidates promoted.

    Each key is locked, re-checked, retained and committed on its own, so a
    concurrent run cannot promote it twice. A lesson the policy refuses (or
    Hindsight fails to take) stays a candidate and is retried at its next
    corroboration. Returns the promoted keys.
    """
    promoted: list[str] = []
    for key in keys:
        rows = list(
            await session.scalars(
                select(LessonCandidate)
                .where(
                    LessonCandidate.workload_id == policy.workload_id,
                    LessonCandidate.lesson_key == key,
                )
                .order_by(LessonCandidate.created_at)
                .with_for_update()
            )
        )
        support = len({r.origin_task_id for r in rows})
        if any(r.promoted_at for r in rows) or support < settings.lesson_min_corroborations:
            await session.rollback()
            continue
        first = rows[0]
        change = Change(cast(LessonKind, first.kind), first.removed, first.added)
        try:
            await memory.record_lesson(
                policy, lesson_key=key, content=lesson_text(change, support), support=support
            )
        except (DataPolicyError, ExternalToolError) as exc:
            await session.rollback()
            logger.warning(
                "lesson %s for workload %s not retained: %s", key[:12], policy.workload_id, exc
            )
            continue
        stamp = now or datetime.now(UTC)
        for row in rows:
            row.promoted_at = stamp
        await session.commit()
        promoted.append(key)
    return promoted
