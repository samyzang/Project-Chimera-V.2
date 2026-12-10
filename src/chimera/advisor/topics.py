"""Standing research topics and the brief each run is given.

A brief is built only from public material: the topic's own text, dependency
names and versions from the lockfiles, the facts the code holds (with their
public primary sources), the research notes' open gaps, and the invariant list.
It never reads the database beyond the topic row, so no workload data can reach
a search query.
"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from chimera.advisor.enums import TopicKind
from chimera.advisor.facts import watched_facts
from chimera.advisor.invariants import INVARIANTS
from chimera.advisor.repo import RepoReader
from chimera.core.prompts import PromptLoader, get_prompt_loader
from chimera.db.models import AdvisorTopic

MAX_GAPS_PER_BRIEF = 25


@dataclass(frozen=True)
class DefaultTopic:
    slug: str
    title: str
    kind: TopicKind
    description: str
    cadence_hours: int | None


DEFAULT_TOPICS: tuple[DefaultTopic, ...] = (
    DefaultTopic(
        "dependency-security-watch",
        "Dependency and security watch",
        TopicKind.DEPENDENCY_WATCH,
        "Check the GitHub Advisory Database for advisories affecting the direct Python and npm "
        "dependencies at the locked versions, and new releases (breaking changes, deprecations, "
        "security fixes) of the watched packages: langgraph, anthropic, fastapi, sqlalchemy, "
        "celery and vue.",
        24,
    ),
    DefaultTopic(
        "regulatory-fact-watch",
        "Regulatory and fact watch",
        TopicKind.FACT_WATCH,
        "Check each fact the code depends on against its primary source (Federal Register, "
        "acquisition.gov, SBA, FinCEN, GSA Open Technology, Nacha, the vendor's own API docs, "
        "state Secretary of State sites). Report only differences or new effective dates.",
        168,
    ),
    DefaultTopic(
        "new-tools-and-techniques",
        "New tools and techniques",
        TopicKind.NEW_TOOLS,
        "Look on the web and GitHub for new agent frameworks, MCP servers, LangGraph features, "
        "evaluation and calibration methods for LLM review gates, public job-source APIs that "
        "permit automated access, and business formation or banking APIs. Gather provenance for "
        "anything worth adopting.",
        168,
    ),
    DefaultTopic(
        "research-note-gaps",
        "Ideas from the research notes",
        TopicKind.RESEARCH_GAPS,
        "Close gaps the research notes list as open: find the primary source that answers each "
        "one, and say what Chimera should change if anything.",
        168,
    ),
)


async def ensure_default_topics(session: AsyncSession) -> int:
    """Seed the default topics when there are none at all. Returns how many were added."""
    count = await session.scalar(select(func.count()).select_from(AdvisorTopic))
    if count:
        return 0
    for topic in DEFAULT_TOPICS:
        session.add(
            AdvisorTopic(
                slug=topic.slug,
                title=topic.title,
                kind=topic.kind,
                description=topic.description,
                cadence_hours=topic.cadence_hours,
                enabled=True,
                created_by="seed",
            )
        )
    await session.flush()
    return len(DEFAULT_TOPICS)


def _dependency_material(repo: RepoReader) -> str:
    lines = ["Direct dependencies (name, locked version, ecosystem). Watched packages first."]
    deps = repo.python_dependencies() + repo.npm_dependencies()
    for dep in sorted(deps, key=lambda d: (not d.watched, d.ecosystem, d.name)):
        mark = " [watched]" if dep.watched else ""
        lines.append(
            f"- {dep.name} {dep.version or '(version not locked)'} ({dep.ecosystem}){mark}"
        )
    return "\n".join(lines)


def _fact_material() -> str:
    lines = ["Facts the code holds today:"]
    for fact in watched_facts():
        sources = ", ".join(fact.primary_sources)
        lines.append(
            f"- [{fact.id}] {fact.description}\n  in: {fact.location}\n"
            f"  code says: {fact.current_value}\n  primary sources: {sources}"
        )
    return "\n".join(lines)


def _tools_material(repo: RepoReader) -> str:
    watched = [d for d in repo.python_dependencies() + repo.npm_dependencies() if d.watched]
    stack = ", ".join(f"{d.name} {d.version}" for d in watched)
    return (
        f"Current stack: {stack}.\n"
        "Chimera is a Python 3.11 FastAPI + Celery + PostgreSQL service with LangGraph swarms, "
        "a Vue dashboard, and human approval before anything is sent, submitted or paid."
    )


def _gap_material(repo: RepoReader, rotation: int) -> str:
    gaps = repo.research_gaps()
    if not gaps:
        return "The research notes list no open gaps."
    files = sorted({g.path for g in gaps})
    chosen = files[rotation % len(files)]
    picked = [g for g in gaps if g.path == chosen][:MAX_GAPS_PER_BRIEF]
    lines = [f"Open gaps listed in {chosen}:"]
    lines += [f"- ({g.section}) {g.text}" for g in picked]
    return "\n".join(lines)


def _invariant_material() -> str:
    return "\n".join(f"- {inv.id}: {inv.summary}" for inv in INVARIANTS)


def build_brief(
    topic: AdvisorTopic,
    *,
    repo: RepoReader,
    rotation: int = 0,
    prompts: PromptLoader | None = None,
) -> str:
    """The research brief for one run of ``topic``. Public material only."""
    if topic.kind is TopicKind.DEPENDENCY_WATCH:
        material = _dependency_material(repo)
    elif topic.kind is TopicKind.FACT_WATCH:
        material = _fact_material()
    elif topic.kind is TopicKind.NEW_TOOLS:
        material = _tools_material(repo)
    elif topic.kind is TopicKind.RESEARCH_GAPS:
        material = _gap_material(repo, rotation)
    else:
        material = "No extra material; work from the topic description."
    loader = prompts or get_prompt_loader()
    return loader.render(
        "advisor/research_brief",
        title=topic.title,
        description=topic.description,
        material=material,
        invariants=_invariant_material(),
    )
