"""Compile a :class:`SwarmBlueprint` into a LangGraph ``StateGraph``.

Defensive by construction:

* Every tool, model and condition id is resolved from the server-side
  registries; anything unknown fails compilation.
* Routing uses ``add_conditional_edges`` with an explicit path map built from
  the blueprint's closed-vocabulary conditions. Nodes never return
  ``Command(goto=...)``; an LLM can only pick among the routes the human
  approved, and caps (``max_iterations``) are enforced by the router.
* Agent nodes call the LLM with the workload's :class:`EngagementPolicy` and
  record an :class:`AgentOutput`. They may request only their own read-only
  tools. Reader nodes get no tools and write only typed fields.
* ``human_approval`` nodes call ``interrupt`` once with an
  :class:`ApprovalRequest` and validate the resume value as
  :class:`ApprovalDecision` (LangGraph ``response_schema``).
* Tool nodes derive an idempotency key from ``(thread_id, node_id,
  checkpoint_id)``; write tools run only straight after approval and send the
  approved text to the recipient fixed by the task's origin.
"""

from __future__ import annotations

import hashlib
import json
import operator
import uuid
from collections.abc import Awaitable, Callable, Hashable, Sequence
from dataclasses import dataclass
from typing import Annotated, Any, Literal, TypedDict, cast

from langchain_core.runnables import RunnableConfig
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Checkpointer, Send, interrupt
from pydantic import BaseModel, Field

from chimera.core.errors import ExternalToolError
from chimera.core.hitl import AgentOutput, ApprovalDecision, ApprovalRequest
from chimera.core.policy import EngagementPolicy
from chimera.core.prompts import get_prompt_loader
from chimera.swarm_architect.blueprint import (
    END_NODE,
    AgentSpec,
    EdgeCondition,
    EdgeSpec,
    NodeSpec,
    SwarmBlueprint,
    TriageLabel,
)
from chimera.swarm_architect.registry import (
    ModelRegistry,
    SwarmCompileError,
    ToolCall,
    ToolDefinition,
    ToolRegistry,
    resolve_condition,
)
from chimera.swarm_architect.templates.base import render_sections

MAX_TOOL_CALLS = 3
_RECIPIENT_KEYS = ("reply_to", "channel", "sender")


class SwarmRoutingError(SwarmCompileError):
    """A node produced a route its blueprint does not allow."""


# ------------------------------------------------------------------------- state


def _merge(left: dict[str, Any] | None, right: dict[str, Any] | None) -> dict[str, Any]:
    return {**(left or {}), **(right or {})}


def _count(left: dict[str, int] | None, right: dict[str, int] | None) -> dict[str, int]:
    out = dict(left or {})
    for key, n in (right or {}).items():
        out[key] = out.get(key, 0) + n
    return out


class SwarmState(TypedDict, total=False):
    task_id: str
    workload_id: str
    input: dict[str, Any]
    lessons: list[str]
    draft: str
    confidence: float | None
    rationale: str
    question: str
    feedback: str
    verdict: str | None
    route: str
    outcome: str
    final_output: str
    subtask: str
    subtasks: list[str]
    outputs: Annotated[dict[str, Any], _merge]
    readings: Annotated[dict[str, Any], _merge]
    findings: Annotated[list[dict[str, Any]], operator.add]
    visits: Annotated[dict[str, int], _count]
    decisions: Annotated[dict[str, Any], _merge]
    effects: Annotated[dict[str, Any], _merge]
    trace: Annotated[list[str], operator.add]


SwarmGraph = CompiledStateGraph[SwarmState, None, SwarmState, SwarmState]


# ------------------------------------------------------------------ LLM schemas


class ToolRequest(BaseModel):
    tool_id: str
    query: str = Field(description="What to look up or run.")


class AgentStep(AgentOutput):
    """What an agent node asks the LLM for. Routing fields are closed vocabularies."""

    verdict: Literal["verified", "not_verified"] | None = Field(
        default=None, description="Judges only."
    )
    needs_clarification: bool = False
    question: str = Field(default="", description="The one question for the human.")
    subtasks: list[str] = Field(default_factory=list, description="Fan-out planners only.")
    tool_requests: list[ToolRequest] = Field(default_factory=list)


class ReaderOutput(BaseModel):
    """Typed digest of untrusted input. Nothing here becomes a draft or a recipient."""

    summary: str
    label: TriageLabel
    needs_clarification: bool = False
    question: str = ""
    self_confidence: float = Field(ge=0, le=1)


# ------------------------------------------------------------------- compiler


@dataclass(frozen=True)
class CompileContext:
    blueprint: SwarmBlueprint
    policy: EngagementPolicy
    models: ModelRegistry
    tools: ToolRegistry
    hitl_threshold: float = 0.9


def idempotency_key(thread_id: str, node_id: str, checkpoint_id: str) -> str:
    raw = f"{thread_id}|{node_id}|{checkpoint_id}".encode()
    return hashlib.sha256(raw).hexdigest()


def _step_key(config: RunnableConfig, node_id: str, suffix: str = "") -> str:
    conf = config.get("configurable", {})
    checkpoint_id = str(conf.get("checkpoint_map", {}).get("", "")) or str(
        conf.get("checkpoint_ns", "")
    )
    return idempotency_key(str(conf.get("thread_id", "")), node_id + suffix, checkpoint_id)


def _recipient(state: SwarmState) -> str | None:
    data = state.get("input", {})
    for key in _RECIPIENT_KEYS:
        value = data.get(key)
        if isinstance(value, str) and value:
            return value
    return None


def _dump(value: Any) -> str:
    if not value:
        return "(none)"
    return value if isinstance(value, str) else json.dumps(value, indent=1, default=str)


def _visit(node_id: str) -> dict[str, Any]:
    return {"visits": {node_id: 1}, "trace": [node_id]}


class _Compiler:
    def __init__(self, ctx: CompileContext) -> None:
        self.ctx = ctx
        self.bp = ctx.blueprint
        self.tools: dict[str, ToolDefinition] = {}
        self.prompts = get_prompt_loader()
        self._resolve()

    # ---------------------------------------------------------------- resolve
    def _resolve(self) -> None:
        for spec in self.bp.tools:
            self.tools[spec.id] = self.ctx.tools.check_spec(spec)
        for agent in self.bp.agents:
            self.ctx.models.get(agent.model)
        for edge in self.bp.edges:
            if edge.condition is not None:
                resolve_condition(edge.condition.value, self.bp.node(edge.source).kind)

    def _conditions(self, node_id: str) -> set[EdgeCondition]:
        return {e.condition for e in self.bp.out_edges(node_id) if e.condition is not None}

    # ------------------------------------------------------------------ build
    def build(self) -> StateGraph[SwarmState, None, SwarmState, SwarmState]:
        graph: StateGraph[SwarmState, None, SwarmState, SwarmState] = StateGraph(SwarmState)
        for node in self.bp.nodes:
            graph.add_node(node.id, self._node_fn(node))
        graph.add_edge(START, self.bp.entry_node)
        for node in self.bp.nodes:
            out = self.bp.out_edges(node.id)
            if out[0].condition is None:
                self._add_plain_edge(graph, node, out[0])
            else:
                path_map: dict[Hashable, str] = {
                    e.condition.value: (END if e.target == END_NODE else e.target)
                    for e in out
                    if e.condition is not None
                }
                graph.add_conditional_edges(node.id, self._router(node, out), path_map)
        return graph

    def _add_plain_edge(
        self,
        graph: StateGraph[SwarmState, None, SwarmState, SwarmState],
        node: NodeSpec,
        edge: EdgeSpec,
    ) -> None:
        target = END if edge.target == END_NODE else edge.target
        if edge.target != END_NODE and self.bp.node(edge.target).fan_out is not None:
            fan = self._fan_out(edge.target)
            graph.add_conditional_edges(node.id, fan, [edge.target])
        else:
            graph.add_edge(node.id, target)

    def _fan_out(self, worker: str) -> Callable[[SwarmState], list[Send]]:
        spec = self.bp.node(worker).fan_out
        width = spec.max_width if spec else 1

        def fan(state: SwarmState) -> list[Send]:
            subtasks = [s for s in state.get("subtasks", []) if s.strip()][:width]
            if not subtasks:
                subtasks = [state.get("draft", "") or "Address the task as a whole."]
            data = cast(dict[str, Any], state)
            shared = {
                k: data[k]
                for k in ("task_id", "workload_id", "input", "lessons", "outputs", "readings")
                if k in data
            }
            return [Send(worker, {**shared, "subtask": s}) for s in subtasks]

        return fan

    def _router(
        self, node: NodeSpec, out: list[EdgeSpec]
    ) -> Callable[[SwarmState], str | list[Send]]:
        def route(state: SwarmState) -> str | list[Send]:
            edge = choose_edge(
                self.bp, node, state.get("route", ""), state.get("visits", {}).get(node.id, 0)
            )
            if edge.target != END_NODE and self.bp.node(edge.target).fan_out is not None:
                return self._fan_out(edge.target)(state)
            assert edge.condition is not None
            return edge.condition.value

        return route

    def _node_fn(self, node: NodeSpec) -> Callable[..., Awaitable[dict[str, Any]]]:
        if node.kind == "human_approval":
            return self._approval_node(node)
        if node.kind == "tool":
            return self._tool_node(node)
        if node.kind == "reader":
            return self._reader_node(node)
        return self._agent_node(node)

    # ------------------------------------------------------------------ agent
    def _system(self, agent: AgentSpec) -> str:
        return self.prompts.render(
            "swarm_architect/agent_system", agent_name=agent.name, persona=agent.persona
        )

    def _agent_node(self, node: NodeSpec) -> Callable[..., Awaitable[dict[str, Any]]]:
        assert node.agent_id is not None
        agent = self.bp.agent(node.agent_id)
        llm = self.ctx.models.get(agent.model)
        conds = self._conditions(node.id)
        judge = EdgeCondition.VERIFIED in conds
        fan_target = next(
            (
                self.bp.node(e.target)
                for e in self.bp.out_edges(node.id)
                if e.target != END_NODE and self.bp.node(e.target).fan_out is not None
            ),
            None,
        )
        width = fan_target.fan_out.max_width if fan_target and fan_target.fan_out else 0
        rules = render_sections("swarm_architect/step_rules", {"max_width": str(width)})
        step_rules = rules["judge" if judge else "fan_out_planner" if fan_target else "producer"]
        tools_text = (
            "\n".join(f"- {t}: {self.tools[t].description}" for t in agent.tools) or "(none)"
        )

        async def run(state: SwarmState, config: RunnableConfig) -> dict[str, Any]:
            def user(tool_results: str) -> str:
                return self.prompts.render(
                    "swarm_architect/agent_step",
                    node_id=node.id,
                    instruction=node.instruction,
                    step_rules=step_rules,
                    tools=tools_text,
                    task_input=_dump(state.get("input")),
                    subtask=_dump(state.get("subtask")),
                    previous_steps=_dump(
                        {k: v.get("output") for k, v in state.get("outputs", {}).items()}
                        | {k: v.get("summary") for k, v in state.get("readings", {}).items()}
                    ),
                    findings=_dump(state.get("findings")),
                    tool_results=tool_results,
                    draft=_dump(state.get("draft")),
                    feedback=_dump(state.get("feedback")),
                    lessons=_dump("\n".join(state.get("lessons", []))),
                )

            system = self._system(agent)
            step = await llm.generate(
                system=system, user=user("(none)"), schema=AgentStep, policy=self.ctx.policy
            )
            if step.tool_requests:
                results = await self._run_agent_tools(state, config, node, agent, step)
                step = await llm.generate(
                    system=system,
                    user=user(_dump(results)),
                    schema=AgentStep,
                    policy=self.ctx.policy,
                )
            output = AgentOutput(
                output=step.output, self_confidence=step.self_confidence, rationale=step.rationale
            )
            update: dict[str, Any] = _visit(node.id)
            if node.fan_out is not None:
                update["findings"] = [{"subtask": state.get("subtask", ""), **output.model_dump()}]
                return update
            update["outputs"] = {node.id: output.model_dump()}
            if step.needs_clarification and EdgeCondition.NEEDS_CLARIFICATION in conds:
                update |= {
                    "route": EdgeCondition.NEEDS_CLARIFICATION.value,
                    "question": step.question or step.output,
                }
            elif judge:
                verdict = step.verdict or "not_verified"  # fail closed
                update |= {"route": verdict, "verdict": verdict, "feedback": step.output}
            else:
                update |= {
                    "route": EdgeCondition.DONE.value,
                    "draft": step.output,
                    "confidence": step.self_confidence,
                    "rationale": step.rationale,
                    "verdict": None,
                }
                if fan_target is not None:
                    update["subtasks"] = step.subtasks[:width]
            return update

        return run

    async def _run_agent_tools(
        self,
        state: SwarmState,
        config: RunnableConfig,
        node: NodeSpec,
        agent: AgentSpec,
        step: AgentStep,
    ) -> list[dict[str, Any]]:
        results: list[dict[str, Any]] = []
        for i, request in enumerate(step.tool_requests[:MAX_TOOL_CALLS]):
            tool = self.tools.get(request.tool_id)
            if request.tool_id not in agent.tools or tool is None or tool.external_write:
                results.append({"tool": request.tool_id, "error": "tool not permitted"})
                continue
            call = ToolCall(
                tool_id=tool.id,
                idempotency_key=_step_key(config, node.id, f"#{i}"),
                task_id=_uuid(state.get("task_id")),
                workload_id=_uuid(state.get("workload_id")),
                input=request.query,
                config=dict(tool.config),
                policy=self.ctx.policy,
                origin="agent",
            )
            try:
                result = await tool.run(call)
            except ExternalToolError as exc:
                results.append({"tool": tool.id, "error": str(exc)})
                continue
            entry: dict[str, Any] = {"tool": tool.id, "ok": result.ok, "output": result.output}
            if result.untrusted:
                entry["untrusted"] = True
            results.append(entry)
        return results

    # ----------------------------------------------------------------- reader
    def _reader_node(self, node: NodeSpec) -> Callable[..., Awaitable[dict[str, Any]]]:
        assert node.agent_id is not None
        agent = self.bp.agent(node.agent_id)
        llm = self.ctx.models.get(agent.model)
        conds = self._conditions(node.id)

        async def run(state: SwarmState) -> dict[str, Any]:
            reading = await llm.generate(
                system=self._system(agent),
                user=self.prompts.render(
                    "swarm_architect/reader_step",
                    node_id=node.id,
                    instruction=node.instruction,
                    labels=", ".join(label.value for label in TriageLabel),
                    task_input=_dump(state.get("input")),
                ),
                schema=ReaderOutput,
                policy=self.ctx.policy,
            )
            if reading.needs_clarification and EdgeCondition.NEEDS_CLARIFICATION in conds:
                route = EdgeCondition.NEEDS_CLARIFICATION.value
            else:
                route = reading.label.value
            return _visit(node.id) | {
                "readings": {node.id: reading.model_dump(mode="json")},
                "route": route,
                "question": reading.question or reading.summary,
            }

        return run

    # ------------------------------------------------------------------- tool
    def _tool_node(self, node: NodeSpec) -> Callable[..., Awaitable[dict[str, Any]]]:
        assert node.tool_id is not None
        tool = self.tools[node.tool_id]

        async def run(state: SwarmState, config: RunnableConfig) -> dict[str, Any]:
            key = _step_key(config, node.id)
            call = ToolCall(
                tool_id=tool.id,
                idempotency_key=key,
                task_id=_uuid(state.get("task_id")),
                workload_id=_uuid(state.get("workload_id")),
                input=state.get("final_output") or state.get("draft", ""),
                recipient=_recipient(state) if tool.external_write else None,
                config=dict(tool.config),
                policy=self.ctx.policy,
                origin="node",
            )
            result = await tool.run(call)
            if tool.external_write and not result.ok:
                raise ExternalToolError(f"{tool.id} failed: {result.output}")
            effect = result.model_dump() | {
                "idempotency_key": key,
                "external_write": tool.external_write,
                "recipient": call.recipient,
            }
            update = _visit(node.id) | {"effects": {node.id: effect}}
            if not tool.external_write:
                update["outputs"] = {
                    node.id: AgentOutput(output=result.output, self_confidence=1.0).model_dump()
                }
            return update

        return run

    # --------------------------------------------------------------- approval
    def _approval_action(self, node: NodeSpec) -> tuple[str, ToolDefinition | None]:
        if node.purpose == "clarification":
            return "answer the agent's question (nothing is sent)", None
        for edge in self.bp.out_edges(node.id):
            if edge.condition is EdgeCondition.APPROVED and edge.target != END_NODE:
                target = self.bp.node(edge.target)
                if target.tool_id and self.tools[target.tool_id].external_write:
                    tool = self.tools[target.tool_id]
                    return f"{tool.description} ({tool.id})", tool
        return "accept the draft as the final deliverable (nothing is sent)", None

    def _approval_node(self, node: NodeSpec) -> Callable[..., Awaitable[dict[str, Any]]]:
        action, deliver = self._approval_action(node)
        conds = self._conditions(node.id)
        clarification = node.purpose == "clarification"
        threshold = self.ctx.hitl_threshold

        async def run(state: SwarmState) -> dict[str, Any]:
            confidence = state.get("confidence")
            reasons = []
            if clarification:
                reasons.append("the agent asked for clarification")
            if confidence is None or confidence < threshold:
                reasons.append(f"confidence below {threshold:.0%}")
            if state.get("verdict") == "not_verified":
                reasons.append("the verifier did not pass the draft")
            request = ApprovalRequest(
                task_id=uuid.UUID(state["task_id"]),
                workload_id=uuid.UUID(state["workload_id"]),
                node_id=node.id,
                draft=state.get("question", "") if clarification else state.get("draft", ""),
                action=action,
                recipient=_recipient(state) if deliver else None,
                confidence=confidence,
                needs_human=bool(reasons),
                reason="; ".join(reasons),
                purpose="clarification" if clarification else "review",
            )
            decision = interrupt(request.model_dump(mode="json"), response_schema=ApprovalDecision)
            update = _visit(node.id) | {"decisions": {node.id: decision.model_dump(mode="json")}}
            if clarification:
                # The answer is fed back as feedback; the run ends unless the
                # blueprint routes the answered question back to an agent.
                answer = decision.edited_output or decision.note or ""
                if decision.action != "reject":
                    route = EdgeCondition.APPROVED
                elif EdgeCondition.REJECTED in conds:
                    route = EdgeCondition.REJECTED
                else:
                    route = EdgeCondition.CHANGES_REQUESTED
                return update | {
                    "route": route.value if conds else "",
                    "outcome": "needs_clarification",
                    "final_output": answer,
                    "feedback": f"Human answer to your question: {answer}",
                }
            if decision.action in ("approve", "edit"):
                final = decision.final_output or state.get("draft", "")
                return update | {
                    "route": EdgeCondition.APPROVED.value,
                    "outcome": "approved",
                    "draft": final,
                    "final_output": final,
                }
            wants_changes = EdgeCondition.CHANGES_REQUESTED in conds and (
                bool(decision.note) or EdgeCondition.REJECTED not in conds
            )
            route = EdgeCondition.CHANGES_REQUESTED if wants_changes else EdgeCondition.REJECTED
            return update | {
                "route": route.value,
                "outcome": "rejected",
                "feedback": decision.note or "The reviewer rejected the draft.",
            }

        return run


def choose_edge(blueprint: SwarmBlueprint, node: NodeSpec, route: str, visits: int) -> EdgeSpec:
    """The edge a conditional node takes: its chosen route, unless that loops past the cap."""
    by_cond = {e.condition: e for e in blueprint.out_edges(node.id) if e.condition is not None}
    try:
        cond = EdgeCondition(route)
    except ValueError:
        raise SwarmRoutingError(f"{node.id}: unknown route {route!r}") from None
    edge = by_cond.get(cond)
    if edge is None:
        raise SwarmRoutingError(f"{node.id}: route {route!r} is not in the blueprint")
    if (
        node.max_iterations is not None
        and visits >= node.max_iterations
        and blueprint.loops_back(edge)
    ):
        return by_cond[EdgeCondition.MAX_ITERATIONS_REACHED]
    return edge


def _uuid(value: str | None) -> uuid.UUID | None:
    return uuid.UUID(value) if value else None


def build_graph(ctx: CompileContext) -> StateGraph[SwarmState, None, SwarmState, SwarmState]:
    """The uncompiled ``StateGraph`` for a blueprint. Fails on unknown registry ids."""
    return _Compiler(ctx).build()


def compile_blueprint(ctx: CompileContext, *, checkpointer: Checkpointer) -> SwarmGraph:
    """Compile a blueprint into a runnable graph with the given checkpointer."""
    return build_graph(ctx).compile(checkpointer=checkpointer)


def initial_state(
    *,
    task_id: uuid.UUID,
    workload_id: uuid.UUID,
    task_input: dict[str, Any],
    lessons: Sequence[str] = (),
) -> SwarmState:
    return SwarmState(
        task_id=str(task_id),
        workload_id=str(workload_id),
        input=task_input,
        lessons=list(lessons),
        confidence=None,
        verdict=None,
        outcome="",
    )


def summarize_state(state: SwarmState) -> dict[str, Any]:
    """What the runtime stores in ``TaskQueue.output_data``."""
    return {
        "draft": state.get("draft"),
        "final_output": state.get("final_output"),
        "outcome": state.get("outcome") or None,
        "rationale": state.get("rationale"),
        "outputs": state.get("outputs", {}),
        "readings": state.get("readings", {}),
        "effects": state.get("effects", {}),
        "decisions": state.get("decisions", {}),
        "trace": state.get("trace", []),
    }


def as_state(value: Any) -> SwarmState:
    return cast(SwarmState, value)
