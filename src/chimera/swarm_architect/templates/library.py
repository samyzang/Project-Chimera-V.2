"""The vetted template library (version 1 of each topology)."""

from __future__ import annotations

from collections.abc import Mapping

from pydantic import BaseModel, ConfigDict, Field, field_validator

from chimera.swarm_architect.blueprint import EdgeCondition as C
from chimera.swarm_architect.blueprint import TriageLabel
from chimera.swarm_architect.templates.base import BlueprintBuilder, SwarmTemplate, TemplateParams

# --------------------------------------------------------------------------- 1


class SingleAgentParams(TemplateParams):
    agent_name: str = Field(min_length=1, max_length=80)
    persona: str = Field(min_length=1, max_length=4000)
    task_instruction: str = Field(min_length=1, max_length=2000)
    tools: list[str] = Field(default_factory=list, description="Read-only tool ids.")


class SingleAgent(SwarmTemplate[SingleAgentParams]):
    template_id = "single_agent"
    version = 1
    description = (
        "One agent drafts the deliverable, a human reviews it (with bounded change "
        "requests). For short, self-contained replies and updates."
    )
    params_model = SingleAgentParams

    def build(self, p: SingleAgentParams, b: BlueprintBuilder, texts: Mapping[str, str]) -> str:
        b.agent("worker", p.agent_name, texts["worker_persona"], p.tools)
        b.node("draft", "agent", texts["draft_instruction"], agent="worker")
        clarify = b.clarification(texts)
        review = b.review(texts, revise="draft")
        b.edge("draft", review, C.DONE)
        b.edge("draft", clarify, C.NEEDS_CLARIFICATION)
        return "draft"


# --------------------------------------------------------------------------- 2


class PlanExecuteParams(TemplateParams):
    executor_persona: str = Field(min_length=1, max_length=4000)
    verification_criteria: str = Field(min_length=1, max_length=2000)
    executor_tools: list[str] = Field(default_factory=list, description="Read-only tool ids.")


class PlanExecute(SwarmTemplate[PlanExecuteParams]):
    template_id = "plan_execute"
    version = 1
    description = (
        "A planner breaks the task into steps, an executor produces the deliverable, a "
        "verifier checks it against explicit criteria (bounded retries), then a human "
        "reviews. For multi-step work such as reports, analyses or migrations."
    )
    params_model = PlanExecuteParams

    def build(self, p: PlanExecuteParams, b: BlueprintBuilder, texts: Mapping[str, str]) -> str:
        b.agent("planner", "Planner", texts["planner_persona"])
        b.agent("executor", "Executor", texts["executor_persona"], p.executor_tools)
        b.agent("verifier", "Verifier", texts["verifier_persona"])
        b.node("plan", "agent", texts["plan_instruction"], agent="planner")
        b.node("execute", "agent", texts["execute_instruction"], agent="executor")
        b.node(
            "verify",
            "agent",
            texts["verify_instruction"],
            agent="verifier",
            max_iterations=p.max_iterations,
        )
        clarify = b.clarification(texts)
        review = b.review(texts, revise="execute")
        b.edge("plan", "execute", C.DONE)
        b.edge("plan", clarify, C.NEEDS_CLARIFICATION)
        b.edge("execute", "verify")
        b.edge("verify", review, C.VERIFIED)
        b.edge("verify", "execute", C.NOT_VERIFIED)
        b.edge("verify", review, C.MAX_ITERATIONS_REACHED)
        return "plan"


# --------------------------------------------------------------------------- 3


class ResearchFanOutParams(TemplateParams):
    research_focus: str = Field(min_length=1, max_length=2000)
    max_width: int = Field(default=3, ge=1, le=8, description="Most parallel researchers.")
    researcher_tools: list[str] = Field(
        default_factory=lambda: ["web_search"], description="Read-only tool ids."
    )


class ResearchFanOut(SwarmTemplate[ResearchFanOutParams]):
    template_id = "research_fanout"
    version = 1
    description = (
        "A planner splits a question into sub-questions, read-only researchers answer "
        "them in parallel (bounded width), a synthesizer writes one answer, a verifier "
        "checks it, then a human reviews. For research briefs and comparisons."
    )
    params_model = ResearchFanOutParams

    def build(self, p: ResearchFanOutParams, b: BlueprintBuilder, texts: Mapping[str, str]) -> str:
        b.agent("research_planner", "Research Planner", texts["planner_persona"])
        b.agent("researcher", "Researcher", texts["researcher_persona"], p.researcher_tools)
        b.agent("synthesizer", "Synthesizer", texts["synthesizer_persona"])
        b.agent("verifier", "Verifier", texts["verifier_persona"])
        b.node("plan", "agent", texts["plan_instruction"], agent="research_planner")
        b.node(
            "research",
            "agent",
            texts["research_instruction"],
            agent="researcher",
            fan_out=p.max_width,
        )
        b.node("synthesize", "agent", texts["synthesize_instruction"], agent="synthesizer")
        b.node(
            "verify",
            "agent",
            texts["verify_instruction"],
            agent="verifier",
            max_iterations=p.max_iterations,
        )
        clarify = b.clarification(texts)
        review = b.review(texts, revise="synthesize")
        b.edge("plan", "research", C.DONE)
        b.edge("plan", clarify, C.NEEDS_CLARIFICATION)
        b.edge("research", "synthesize")
        b.edge("synthesize", "verify")
        b.edge("verify", review, C.VERIFIED)
        b.edge("verify", "synthesize", C.NOT_VERIFIED)
        b.edge("verify", review, C.MAX_ITERATIONS_REACHED)
        return "plan"


# --------------------------------------------------------------------------- 4


class DraftCriticParams(TemplateParams):
    drafter_persona: str = Field(min_length=1, max_length=4000)
    critic_rubric: str = Field(min_length=1, max_length=2000)


class DraftCritic(SwarmTemplate[DraftCriticParams]):
    template_id = "draft_critic"
    version = 1
    description = (
        "A drafter writes, a critic scores it against a rubric and sends it back a "
        "bounded number of times, then a human reviews. For polished writing: emails, "
        "proposals, documentation."
    )
    params_model = DraftCriticParams

    def build(self, p: DraftCriticParams, b: BlueprintBuilder, texts: Mapping[str, str]) -> str:
        b.agent("drafter", "Drafter", texts["drafter_persona"])
        b.agent("critic", "Critic", texts["critic_persona"])
        b.node("draft", "agent", texts["draft_instruction"], agent="drafter")
        b.node(
            "critique",
            "agent",
            texts["critique_instruction"],
            agent="critic",
            max_iterations=p.max_iterations,
        )
        clarify = b.clarification(texts)
        review = b.review(texts, revise="draft")
        b.edge("draft", "critique", C.DONE)
        b.edge("draft", clarify, C.NEEDS_CLARIFICATION)
        b.edge("critique", review, C.VERIFIED)
        b.edge("critique", "draft", C.NOT_VERIFIED)
        b.edge("critique", review, C.MAX_ITERATIONS_REACHED)
        return "draft"


# --------------------------------------------------------------------------- 5


class Specialist(BaseModel):
    """One specialist the triage step can route to."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=80)
    persona: str = Field(min_length=1, max_length=4000)


class TriageRouteParams(TemplateParams):
    routes: dict[TriageLabel, Specialist] = Field(
        min_length=1, description="Triage label -> specialist. Unrouted labels ask the human."
    )

    @field_validator("routes")
    @classmethod
    def _other_is_never_routed(
        cls, value: dict[TriageLabel, Specialist]
    ) -> dict[TriageLabel, Specialist]:
        if TriageLabel.OTHER in value:
            raise ValueError("'other' always goes to the human for clarification")
        return value


class TriageRoute(SwarmTemplate[TriageRouteParams]):
    template_id = "triage_route"
    version = 1
    description = (
        "A reader with no tools labels untrusted incoming messages (closed set of labels: "
        + ", ".join(label.value for label in TriageLabel)
        + "), the label routes to a specialist, then a human reviews. Unrouted labels "
        "go to the human. For inbox, Slack or ticket triage."
    )
    params_model = TriageRouteParams

    def build(self, p: TriageRouteParams, b: BlueprintBuilder, texts: Mapping[str, str]) -> str:
        b.agent("reader", "Triage Reader", texts["reader_persona"])
        b.node("triage", "reader", texts["triage_instruction"], agent="reader")
        clarify = b.clarification(texts)
        review = b.review(texts, revise=None)
        for label in TriageLabel:
            spec = p.routes.get(label)
            if spec is None:
                b.edge("triage", clarify, C(label.value))
                continue
            agent_id = f"{label.value}_specialist"
            persona = f"{spec.persona}\n\n{texts['specialist_standards']}"
            b.agent(agent_id, spec.name, persona)
            node = f"handle_{label.value}"
            b.node(node, "agent", texts["specialist_instruction"], agent=agent_id)
            b.edge("triage", node, C(label.value))
            b.edge(node, review, C.DONE)
            b.edge(node, clarify, C.NEEDS_CLARIFICATION)
        b.edge("triage", clarify, C.NEEDS_CLARIFICATION)
        return "triage"


# --------------------------------------------------------------------------- 6


class QATestWriterParams(TemplateParams):
    test_framework: str = Field(min_length=1, max_length=200, description="e.g. pytest")
    coverage_goal: str = Field(min_length=1, max_length=2000)


class QATestWriter(SwarmTemplate[QATestWriterParams]):
    template_id = "qa_test_writer"
    version = 1
    description = (
        "An analyst reads the ticket and code, a test writer writes tests, the test "
        "runner executes them in the workspace, a verifier judges the results (bounded "
        "retries), then a human reviews. For QA and test-writing engagements."
    )
    params_model = QATestWriterParams

    def build(self, p: QATestWriterParams, b: BlueprintBuilder, texts: Mapping[str, str]) -> str:
        b.agent("analyst", "QA Analyst", texts["analyst_persona"], ["workspace_read"])
        b.agent("test_writer", "Test Writer", texts["writer_persona"], ["workspace_read"])
        b.agent("verifier", "Test Verifier", texts["verifier_persona"])
        b.node("analyze", "agent", texts["analyze_instruction"], agent="analyst")
        b.node("write_tests", "agent", texts["write_instruction"], agent="test_writer")
        b.node("run_tests", "tool", texts["run_instruction"], tool="test_runner")
        b.node(
            "verify",
            "agent",
            texts["verify_instruction"],
            agent="verifier",
            max_iterations=p.max_iterations,
        )
        clarify = b.clarification(texts)
        review = b.review(texts, revise="write_tests")
        b.edge("analyze", "write_tests", C.DONE)
        b.edge("analyze", clarify, C.NEEDS_CLARIFICATION)
        b.edge("write_tests", "run_tests")
        b.edge("run_tests", "verify")
        b.edge("verify", review, C.VERIFIED)
        b.edge("verify", "write_tests", C.NOT_VERIFIED)
        b.edge("verify", review, C.MAX_ITERATIONS_REACHED)
        return "analyze"
