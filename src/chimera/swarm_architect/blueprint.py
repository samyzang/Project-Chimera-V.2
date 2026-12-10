"""Swarm blueprint: the validated contract the Meta-Agent must produce.

A :class:`SwarmBlueprint` describes a LangGraph ``StateGraph`` as data: the
agent personas, the tools they may use, the nodes and the edges. It is stored
in ``SwarmConfig.langgraph_json`` and compiled into a runnable graph by
:mod:`chimera.swarm_architect.compiler`.

Validation enforces the structural rules the compiler relies on and these
policy rules:

* Every path from the entry node to ``END`` passes a ``human_approval`` node.
* Edge conditions come from a closed vocabulary (:class:`EdgeCondition`), never
  from expressions, and each node kind may only use its own subset.
* Every cycle has a bounded exit: the graph is acyclic once each capped node
  (``max_iterations``) is limited to the edges it takes after its cap.
* A fan-out declares its maximum width and holds no write tools.
* Tools carry ``reads_private`` / ``untrusted_source`` / ``external_write``
  labels. No agent may hold all three (the "lethal trifecta"), agents never
  hold write tools at all, and a write tool runs only in a ``tool`` node that
  is entered straight from a ``human_approval`` node's ``approved`` route.
* Reader nodes (which digest untrusted content) bind agents with no tools.
* A ``needs_clarification`` route always ends in a human interrupt.
"""

from __future__ import annotations

import re
from collections import defaultdict, deque
from enum import StrEnum
from typing import Annotated, Any, Literal, Self

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator

from chimera.core.enums import EmploymentType

END_NODE: Literal["END"] = "END"
_ID_PATTERN = re.compile(r"^[a-z][a-z0-9_]{1,63}$")
_ENV_NAME = re.compile(r"^[A-Z][A-Z0-9_]{1,127}$")

NodeKind = Literal["agent", "reader", "tool", "human_approval"]


def _check_id(value: str) -> str:
    if not _ID_PATTERN.fullmatch(value):
        raise ValueError(f"id {value!r} must be snake_case, 2-64 chars, start with a letter")
    return value


SnakeId = Annotated[str, AfterValidator(_check_id)]


class TriageLabel(StrEnum):
    """Closed set of labels a reader node may assign to incoming work."""

    BUG = "bug"
    QUESTION = "question"
    CHANGE_REQUEST = "change_request"
    INCIDENT = "incident"
    STATUS_UPDATE = "status_update"
    OTHER = "other"


class EdgeCondition(StrEnum):
    """The closed vocabulary of routes. Nothing else may label an edge."""

    # Agent nodes
    DONE = "done"
    VERIFIED = "verified"
    NOT_VERIFIED = "not_verified"
    NEEDS_CLARIFICATION = "needs_clarification"
    # Human approval nodes (approve/edit -> approved; reject with a note ->
    # changes_requested if that route exists; reject otherwise -> rejected)
    APPROVED = "approved"
    CHANGES_REQUESTED = "changes_requested"
    REJECTED = "rejected"
    # Any capped node, taken instead of a route that would loop past the cap
    MAX_ITERATIONS_REACHED = "max_iterations_reached"
    # Reader nodes: one route per triage label
    BUG = TriageLabel.BUG.value
    QUESTION = TriageLabel.QUESTION.value
    CHANGE_REQUEST = TriageLabel.CHANGE_REQUEST.value
    INCIDENT = TriageLabel.INCIDENT.value
    STATUS_UPDATE = TriageLabel.STATUS_UPDATE.value
    OTHER = TriageLabel.OTHER.value


_TRIAGE = frozenset(EdgeCondition(label.value) for label in TriageLabel)
ALLOWED_CONDITIONS: dict[str, frozenset[EdgeCondition]] = {
    "agent": frozenset(
        {
            EdgeCondition.DONE,
            EdgeCondition.VERIFIED,
            EdgeCondition.NOT_VERIFIED,
            EdgeCondition.NEEDS_CLARIFICATION,
            EdgeCondition.MAX_ITERATIONS_REACHED,
        }
    ),
    "reader": _TRIAGE | {EdgeCondition.NEEDS_CLARIFICATION},
    "human_approval": frozenset(
        {
            EdgeCondition.APPROVED,
            EdgeCondition.CHANGES_REQUESTED,
            EdgeCondition.REJECTED,
            EdgeCondition.MAX_ITERATIONS_REACHED,
        }
    ),
    "tool": frozenset(),
}
"""Which conditions each node kind may put on its outgoing edges."""


class ToolSpec(BaseModel):
    """A capability agents can call: an HTTP API, a local script or an MCP server.

    The three labels describe the tool's data flow. The compiler checks them
    against the server-side tool registry, which is authoritative.
    """

    model_config = ConfigDict(extra="forbid")

    id: SnakeId
    kind: Literal["api", "script", "mcp"]
    description: str
    reads_private: bool = Field(description="Reads the engagement's private data.")
    untrusted_source: bool = Field(
        description="Returns content written by third parties (email, Slack, web, tickets)."
    )
    external_write: bool = Field(
        description="Sends, posts or changes anything outside the workspace."
    )
    config: dict[str, Any] = Field(
        default_factory=dict, description="Non-secret settings (base URL, command, server name)."
    )
    secret_refs: list[str] = Field(
        default_factory=list,
        description="Names of environment variables holding credentials. Never the values.",
    )

    @model_validator(mode="after")
    def _secret_refs_are_names(self) -> Self:
        for ref in self.secret_refs:
            if not _ENV_NAME.fullmatch(ref):
                raise ValueError(f"secret_refs must be env-var names, got {ref!r}")
        return self

    @property
    def lethal_trifecta(self) -> bool:
        return self.reads_private and self.untrusted_source and self.external_write


class AgentSpec(BaseModel):
    """A specialised persona, e.g. 'Jira Ticket Parser' or 'Code Reviewer'."""

    model_config = ConfigDict(extra="forbid")

    id: SnakeId
    name: str
    persona: str = Field(description="System-prompt description of role and standards.")
    tools: list[str] = Field(default_factory=list, description="ToolSpec ids this agent may call.")
    model: SnakeId = Field(default="default", description="Model registry id.")


class FanOutSpec(BaseModel):
    """Run a node once per sub-task produced by its predecessor (LangGraph ``Send``)."""

    model_config = ConfigDict(extra="forbid")

    max_width: int = Field(ge=1, le=16, description="Upper bound on parallel instances.")


class NodeSpec(BaseModel):
    """One step in the workflow graph.

    * ``agent``: an LLM persona drafts, plans, verifies or critiques.
    * ``reader``: an LLM persona with no tools digests untrusted input into typed
      fields (summary, triage label); its output never becomes the draft.
    * ``tool``: runs one registered tool with the current draft.
    * ``human_approval``: pauses the run until a human decides.
    """

    model_config = ConfigDict(extra="forbid")

    id: SnakeId
    kind: NodeKind
    agent_id: str | None = Field(default=None, description="Required for agent/reader nodes.")
    tool_id: str | None = Field(default=None, description="Required for tool nodes.")
    instruction: str = Field(description="What this step does with the current state.")
    max_iterations: int | None = Field(
        default=None, ge=1, le=10, description="Cap on visits; required on every cycle."
    )
    fan_out: FanOutSpec | None = None
    purpose: Literal["review", "clarification"] = Field(
        default="review",
        description="human_approval only: review a deliverable, or answer an agent's question.",
    )

    @model_validator(mode="after")
    def _bindings(self) -> Self:
        needs_agent = self.kind in ("agent", "reader")
        if needs_agent and not self.agent_id:
            raise ValueError(f"{self.kind} node {self.id!r} needs agent_id")
        if not needs_agent and self.agent_id:
            raise ValueError(f"{self.kind} node {self.id!r} must not bind an agent")
        if (self.kind == "tool") != (self.tool_id is not None):
            raise ValueError(f"node {self.id!r}: tool_id is required on, and only on, tool nodes")
        if self.fan_out is not None and self.kind != "agent":
            raise ValueError(f"node {self.id!r}: only agent nodes may fan out")
        if self.purpose == "clarification" and self.kind != "human_approval":
            raise ValueError(f"node {self.id!r}: only human_approval nodes ask for clarification")
        return self


class EdgeSpec(BaseModel):
    """A transition. ``condition`` names a route chosen by the source node's output."""

    model_config = ConfigDict(extra="forbid")

    source: str
    target: str
    condition: EdgeCondition | None = None


class SwarmBlueprint(BaseModel):
    """Complete, validated description of one workload's swarm."""

    model_config = ConfigDict(extra="forbid")

    name: str
    employment_type: EmploymentType
    summary: str = Field(description="What the swarm handles day to day.")
    agents: list[AgentSpec] = Field(min_length=1)
    tools: list[ToolSpec] = Field(default_factory=list)
    nodes: list[NodeSpec] = Field(min_length=2)
    edges: list[EdgeSpec] = Field(min_length=1)
    entry_node: str

    # ------------------------------------------------------------------ lookups
    def node(self, node_id: str) -> NodeSpec:
        return next(n for n in self.nodes if n.id == node_id)

    def agent(self, agent_id: str) -> AgentSpec:
        return next(a for a in self.agents if a.id == agent_id)

    def tool(self, tool_id: str) -> ToolSpec:
        return next(t for t in self.tools if t.id == tool_id)

    def out_edges(self, node_id: str) -> list[EdgeSpec]:
        return [e for e in self.edges if e.source == node_id]

    def in_edges(self, node_id: str) -> list[EdgeSpec]:
        return [e for e in self.edges if e.target == node_id]

    def adjacency(self) -> dict[str, list[str]]:
        graph: dict[str, list[str]] = defaultdict(list)
        for edge in self.edges:
            graph[edge.source].append(edge.target)
        return graph

    def components(self) -> dict[str, int]:
        """Strongly connected component index per node."""
        return _scc(list(self.node_ids()), self.adjacency())

    def node_ids(self) -> set[str]:
        return {n.id for n in self.nodes}

    def loops_back(self, edge: EdgeSpec) -> bool:
        """True if taking ``edge`` stays inside its source's cycle."""
        comp = self.components()
        return edge.target != END_NODE and comp[edge.target] == comp[edge.source]

    # --------------------------------------------------------------- validation
    @model_validator(mode="after")
    def _validate_graph(self) -> Self:
        def unique(ids: list[str], kind: str) -> set[str]:
            seen: set[str] = set()
            for i in ids:
                if i in seen:
                    raise ValueError(f"duplicate {kind} id {i!r}")
                seen.add(i)
            return seen

        tool_ids = unique([t.id for t in self.tools], "tool")
        agent_ids = unique([a.id for a in self.agents], "agent")
        node_ids = unique([n.id for n in self.nodes], "node")
        if END_NODE in node_ids:
            raise ValueError(f"{END_NODE!r} is reserved")

        for agent in self.agents:
            missing = set(agent.tools) - tool_ids
            if missing:
                raise ValueError(f"agent {agent.id!r} uses undefined tools {sorted(missing)}")
        for node in self.nodes:
            if node.agent_id is not None and node.agent_id not in agent_ids:
                raise ValueError(f"node {node.id!r} binds undefined agent {node.agent_id!r}")
            if node.tool_id is not None and node.tool_id not in tool_ids:
                raise ValueError(f"node {node.id!r} runs undefined tool {node.tool_id!r}")
        if self.entry_node not in node_ids:
            raise ValueError(f"entry_node {self.entry_node!r} is not a node")

        for edge in self.edges:
            if edge.source not in node_ids:
                raise ValueError(f"edge source {edge.source!r} is not a node")
            if edge.target not in node_ids and edge.target != END_NODE:
                raise ValueError(f"edge target {edge.target!r} is not a node")

        graph = self.adjacency()
        reachable = _reachable(graph, self.entry_node, blocked=set())
        unreachable = node_ids - reachable
        if unreachable:
            raise ValueError(f"nodes unreachable from entry: {sorted(unreachable)}")
        if END_NODE not in reachable:
            raise ValueError("graph never reaches END")
        stuck = sorted(n for n in node_ids if END_NODE not in _reachable(graph, n, set()))
        if stuck:
            raise ValueError(f"nodes that can never reach END: {stuck}")

        approvals = {n.id for n in self.nodes if n.kind == "human_approval"}
        if END_NODE in _reachable(graph, self.entry_node, blocked=approvals):
            raise ValueError("every path to END must pass through a human_approval node")

        self._validate_routes()
        self._validate_cycles()
        self._validate_tools()
        self._validate_fan_out()
        return self

    def _validate_routes(self) -> None:
        for node in self.nodes:
            out = self.out_edges(node.id)
            conditional = [e for e in out if e.condition is not None]
            if conditional and len(conditional) != len(out):
                raise ValueError(f"node {node.id!r} mixes conditional and unconditional edges")
            if not conditional and len(out) > 1:
                raise ValueError(f"node {node.id!r} has several unconditional edges")
            conds = [e.condition for e in conditional if e.condition is not None]
            if len(set(conds)) != len(conds):
                raise ValueError(f"node {node.id!r} repeats a condition")
            bad = set(conds) - ALLOWED_CONDITIONS[node.kind]
            if bad:
                raise ValueError(
                    f"{node.kind} node {node.id!r} may not use conditions {sorted(bad)}"
                )
            if node.kind == "human_approval" and conds:
                if EdgeCondition.APPROVED not in conds:
                    raise ValueError(f"approval node {node.id!r} needs an 'approved' route")
                if not {EdgeCondition.REJECTED, EdgeCondition.CHANGES_REQUESTED} & set(conds):
                    raise ValueError(
                        f"approval node {node.id!r} needs a 'rejected' or 'changes_requested' route"
                    )
            for edge in conditional:
                if edge.condition is EdgeCondition.NEEDS_CLARIFICATION and (
                    edge.target == END_NODE or self.node(edge.target).purpose != "clarification"
                ):
                    raise ValueError(
                        f"needs_clarification from {node.id!r} must go to a clarification "
                        "human_approval node"
                    )

    def _validate_cycles(self) -> None:
        comp = self.components()
        sizes: dict[int, int] = defaultdict(int)
        for c in comp.values():
            sizes[c] += 1
        bounded: dict[str, list[str]] = defaultdict(list)
        for node in self.nodes:
            out = self.out_edges(node.id)
            mir = [e for e in out if e.condition is EdgeCondition.MAX_ITERATIONS_REACHED]
            if mir and node.max_iterations is None:
                raise ValueError(f"node {node.id!r} routes max_iterations_reached without a cap")
            cyclic = sizes[comp[node.id]] > 1 or any(e.target == node.id for e in out)
            if node.max_iterations is not None and cyclic:
                if not mir:
                    raise ValueError(
                        f"capped node {node.id!r} needs a 'max_iterations_reached' route"
                    )
                # After its cap a node only takes routes that leave its cycle.
                bounded[node.id] = [e.target for e in out if e in mir or not self.loops_back(e)]
            else:
                bounded[node.id] = [e.target for e in out]
        if _has_cycle(bounded):
            raise ValueError("every cycle needs a node with max_iterations and a bounded exit")

    def _validate_tools(self) -> None:
        tools = {t.id: t for t in self.tools}
        for agent in self.agents:
            held = [tools[t] for t in agent.tools]
            if (
                any(t.reads_private for t in held)
                and any(t.untrusted_source for t in held)
                and any(t.external_write for t in held)
            ):
                raise ValueError(
                    f"agent {agent.id!r} holds the lethal trifecta "
                    "(private data + untrusted content + external write)"
                )
            writers = [t.id for t in held if t.external_write]
            if writers:
                raise ValueError(
                    f"agent {agent.id!r} holds external_write tools {writers}; "
                    "writes run only in tool nodes after human approval"
                )
        for node in self.nodes:
            if node.kind == "reader" and node.agent_id and self.agent(node.agent_id).tools:
                raise ValueError(f"reader node {node.id!r} must bind an agent without tools")
            if node.kind == "tool" and node.tool_id and tools[node.tool_id].external_write:
                incoming = self.in_edges(node.id)
                if node.id == self.entry_node or any(
                    e.condition is not EdgeCondition.APPROVED
                    or self.node(e.source).kind != "human_approval"
                    or self.node(e.source).purpose != "review"
                    for e in incoming
                ):
                    raise ValueError(
                        f"external_write tool node {node.id!r} must be entered only from a "
                        "review human_approval node's 'approved' route"
                    )

    def _validate_fan_out(self) -> None:
        tools = {t.id: t for t in self.tools}
        for node in self.nodes:
            if node.fan_out is None:
                continue
            incoming = self.in_edges(node.id)
            if node.id == self.entry_node or len(incoming) != 1:
                raise ValueError(f"fan-out node {node.id!r} needs exactly one incoming edge")
            if self.node(incoming[0].source).kind != "agent":
                raise ValueError(f"fan-out node {node.id!r} must follow an agent node")
            out = self.out_edges(node.id)
            if len(out) != 1 or out[0].condition is not None:
                raise ValueError(f"fan-out node {node.id!r} needs one unconditional outgoing edge")
            if node.agent_id and any(
                tools[t].external_write for t in self.agent(node.agent_id).tools
            ):
                raise ValueError(f"fan-out node {node.id!r} must be read-only")


def _reachable(graph: dict[str, list[str]], start: str, blocked: set[str]) -> set[str]:
    """Nodes reachable from ``start`` without passing through ``blocked`` nodes."""
    if start in blocked:
        return set()
    seen = {start}
    queue = deque([start])
    while queue:
        for nxt in graph.get(queue.popleft(), []):
            if nxt not in seen and nxt not in blocked:
                seen.add(nxt)
                queue.append(nxt)
    return seen


def _has_cycle(graph: dict[str, list[str]]) -> bool:
    state: dict[str, int] = {}  # 1 = on stack, 2 = done

    def visit(node: str) -> bool:
        state[node] = 1
        for nxt in graph.get(node, []):
            if nxt == END_NODE:
                continue
            if state.get(nxt) == 1 or (nxt not in state and visit(nxt)):
                return True
        state[node] = 2
        return False

    return any(n not in state and visit(n) for n in list(graph))


def _scc(nodes: list[str], graph: dict[str, list[str]]) -> dict[str, int]:
    """Tarjan's strongly connected components (graphs here are tiny)."""
    index: dict[str, int] = {}
    low: dict[str, int] = {}
    stack: list[str] = []
    on_stack: set[str] = set()
    comp: dict[str, int] = {}
    counter = [0, 0]

    def strong(v: str) -> None:
        index[v] = low[v] = counter[0]
        counter[0] += 1
        stack.append(v)
        on_stack.add(v)
        for w in graph.get(v, []):
            if w == END_NODE:
                continue
            if w not in index:
                strong(w)
                low[v] = min(low[v], low[w])
            elif w in on_stack:
                low[v] = min(low[v], index[w])
        if low[v] == index[v]:
            while True:
                w = stack.pop()
                on_stack.discard(w)
                comp[w] = counter[1]
                if w == v:
                    break
            counter[1] += 1

    for n in nodes:
        if n not in index:
            strong(n)
    return comp


def to_mermaid(blueprint: SwarmBlueprint) -> str:
    """Render the blueprint as a Mermaid flowchart for human blueprint approval."""
    shapes = {
        "agent": ("[", "]"),
        "reader": ("[/", "/]"),
        "tool": ("[[", "]]"),
        "human_approval": ("{{", "}}"),
    }
    lines = ["flowchart TD", "    START((start))", "    END((end))"]
    for node in blueprint.nodes:
        left, right = shapes[node.kind]
        label = node.id
        if node.kind == "tool" and node.tool_id:
            tool = blueprint.tool(node.tool_id)
            label += f": {tool.id}" + (" (external write)" if tool.external_write else "")
        if node.max_iterations:
            label += f" (max {node.max_iterations})"
        if node.fan_out:
            label += f" (fan-out x{node.fan_out.max_width})"
        lines.append(f'    {node.id}{left}"{label}"{right}')
    lines.append(f"    START --> {blueprint.entry_node}")
    for edge in blueprint.edges:
        arrow = f"-->|{edge.condition.value}|" if edge.condition else "-->"
        lines.append(f"    {edge.source} {arrow} {edge.target}")
    return "\n".join(lines)
