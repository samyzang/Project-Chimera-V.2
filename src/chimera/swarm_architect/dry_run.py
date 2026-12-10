"""Exercise every edge of a blueprint with stub tools, a stub LLM and a stub human.

Run before a blueprint is stored or approved. One scenario per conditional
edge forces the choices on a shortest path to that edge's source and then the
edge itself (a looping route for ``max_iterations_reached``). The report lists
which edges were taken; a blueprint whose edges cannot all be exercised, or
that errors on any path, is not ready for approval.
"""

from __future__ import annotations

import re
import uuid
from collections import deque
from collections.abc import Mapping
from typing import Any, TypeVar

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command
from pydantic import BaseModel, Field

from chimera.core.enums import AIUsePolicy
from chimera.core.policy import EngagementPolicy
from chimera.swarm_architect.blueprint import (
    END_NODE,
    EdgeCondition,
    EdgeSpec,
    SwarmBlueprint,
    TriageLabel,
)
from chimera.swarm_architect.compiler import (
    AgentStep,
    CompileContext,
    ReaderOutput,
    choose_edge,
    compile_blueprint,
    initial_state,
)
from chimera.swarm_architect.registry import (
    ModelRegistry,
    ToolCall,
    ToolRegistry,
    ToolResult,
    default_tool_registry,
)

T = TypeVar("T", bound=BaseModel)
_STEP = re.compile(r"^Step id: ([a-z][a-z0-9_]*)", re.MULTILINE)
_MAX_RESUMES = 50


class DryRunReport(BaseModel):
    scenarios: int
    covered: list[str] = Field(default_factory=list)
    uncovered: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.uncovered and not self.errors


def edge_label(edge: EdgeSpec) -> str:
    cond = f"[{edge.condition.value}]" if edge.condition else ""
    return f"{edge.source} -{cond}-> {edge.target}"


class _StubLLM:
    """Answers as the scenario dictates; identifies the step from the prompt."""

    def __init__(self, choices: Mapping[str, EdgeCondition]) -> None:
        self.choices = choices

    async def generate(
        self,
        *,
        system: str,
        user: str,
        schema: type[T],
        policy: EngagementPolicy | None = None,
    ) -> T:
        match = _STEP.search(user)
        choice = self.choices.get(match.group(1)) if match else None
        if schema is ReaderOutput:
            label = (
                TriageLabel(choice.value)
                if choice is not None and choice.value in set(TriageLabel)
                else TriageLabel.OTHER
            )
            return schema.model_validate(
                {
                    "summary": "stub summary",
                    "label": label,
                    "needs_clarification": choice is EdgeCondition.NEEDS_CLARIFICATION,
                    "self_confidence": 0.9,
                }
            )
        verdict = "not_verified" if choice is EdgeCondition.NOT_VERIFIED else "verified"
        return schema.model_validate(
            AgentStep(
                output="stub output",
                self_confidence=0.95,
                verdict=verdict,
                needs_clarification=choice is EdgeCondition.NEEDS_CLARIFICATION,
                question="stub question",
                subtasks=["first", "second"],
            ).model_dump()
        )


async def _stub_runner(call: ToolCall, secrets: Mapping[str, str]) -> ToolResult:
    return ToolResult(ok=True, output=f"stub result from {call.tool_id}")


def _default_choice(bp: SwarmBlueprint, node_id: str) -> EdgeCondition | None:
    conds = [e.condition for e in bp.out_edges(node_id) if e.condition is not None]
    for preferred in (EdgeCondition.APPROVED, EdgeCondition.VERIFIED, EdgeCondition.DONE):
        if preferred in conds:
            return preferred
    for label in TriageLabel:
        edge = next((e for e in bp.out_edges(node_id) if e.condition == label.value), None)
        if edge and edge.target != END_NODE and bp.node(edge.target).purpose != "clarification":
            return EdgeCondition(label.value)
    return conds[0] if conds else None


def _path_choices(bp: SwarmBlueprint, target: str) -> dict[str, EdgeCondition]:
    """Choices along a shortest path from the entry node to ``target``."""
    parent: dict[str, EdgeSpec | None] = {bp.entry_node: None}
    queue = deque([bp.entry_node])
    while queue:
        node = queue.popleft()
        for edge in bp.out_edges(node):
            if edge.target != END_NODE and edge.target not in parent:
                parent[edge.target] = edge
                queue.append(edge.target)
    choices: dict[str, EdgeCondition] = {}
    step = parent.get(target)
    while step is not None:
        if step.condition is not None:
            choices[step.source] = step.condition
        step = parent.get(step.source)
    return choices


def _scenarios(bp: SwarmBlueprint) -> list[dict[str, EdgeCondition]]:
    defaults = {n.id: c for n in bp.nodes if (c := _default_choice(bp, n.id)) is not None}
    scenarios = [defaults]
    for edge in bp.edges:
        if edge.condition is None:
            continue
        choice = edge.condition
        if choice is EdgeCondition.MAX_ITERATIONS_REACHED:
            looping = [
                e.condition
                for e in bp.out_edges(edge.source)
                if e.condition not in (None, choice) and bp.loops_back(e)
            ]
            if not looping or looping[0] is None:
                continue
            choice = looping[0]
        scenarios.append(defaults | _path_choices(bp, edge.source) | {edge.source: choice})
    return scenarios


def _decision(choice: EdgeCondition | None) -> dict[str, Any]:
    if choice is EdgeCondition.CHANGES_REQUESTED:
        return {"action": "reject", "note": "stub: please change it"}
    if choice is EdgeCondition.REJECTED:
        return {"action": "reject"}
    return {"action": "approve"}


async def dry_run(blueprint: SwarmBlueprint, *, tools: ToolRegistry | None = None) -> DryRunReport:
    """Run every scenario with stubs and report edge coverage."""
    stub_tools = (tools or default_tool_registry()).with_all_runners(_stub_runner)
    policy = EngagementPolicy(
        workload_id=uuid.uuid4(),
        employment_type=blueprint.employment_type,
        ai_use_policy=AIUsePolicy.ALLOWED,
    )
    all_edges = {edge_label(e): e for e in blueprint.edges}
    covered: set[str] = set()
    errors: list[str] = []
    scenarios = _scenarios(blueprint)
    for i, choices in enumerate(scenarios):
        models = ModelRegistry(
            {a.model: _StubLLM(choices) for a in blueprint.agents} | {"default": _StubLLM(choices)}
        )
        ctx = CompileContext(blueprint=blueprint, policy=policy, models=models, tools=stub_tools)
        try:
            covered |= await _run_scenario(ctx, choices, f"dry-run-{i}")
        except Exception as exc:
            errors.append(f"scenario {i} ({dict(choices)}): {type(exc).__name__}: {exc}")
    return DryRunReport(
        scenarios=len(scenarios),
        covered=sorted(covered),
        uncovered=sorted(set(all_edges) - covered),
        errors=errors,
    )


async def _run_scenario(
    ctx: CompileContext, choices: Mapping[str, EdgeCondition], thread_id: str
) -> set[str]:
    bp = ctx.blueprint
    graph = compile_blueprint(ctx, checkpointer=InMemorySaver())
    config: Any = {"configurable": {"thread_id": thread_id}, "recursion_limit": 200}
    visits: dict[str, int] = {}
    covered: set[str] = set()
    payload: Any = initial_state(task_id=uuid.uuid4(), workload_id=uuid.uuid4(), task_input={})
    for _ in range(_MAX_RESUMES):
        async for chunk in graph.astream(payload, config, stream_mode="updates"):
            for node_id, update in chunk.items():
                if node_id.startswith("__") or not isinstance(update, dict):
                    continue
                visits[node_id] = visits.get(node_id, 0) + 1
                covered.add(_taken(bp, node_id, update.get("route", ""), visits[node_id]))
        snapshot = await graph.aget_state(config)
        if not snapshot.interrupts:
            return covered
        payload = Command(
            resume={
                intr.id: _decision(choices.get(intr.value["node_id"]))
                for intr in snapshot.interrupts
            }
        )
    raise RuntimeError("dry run did not finish")


def _taken(bp: SwarmBlueprint, node_id: str, route: str, visits: int) -> str:
    out = bp.out_edges(node_id)
    if out[0].condition is None:
        return edge_label(out[0])
    return edge_label(choose_edge(bp, bp.node(node_id), route, visits))
