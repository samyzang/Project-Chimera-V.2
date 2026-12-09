"""Swarm blueprint: the validated contract the Meta-Agent must produce.

A :class:`SwarmBlueprint` describes a LangGraph ``StateGraph`` as data: the
agent personas, the tools they may use, the nodes and the edges. It is stored
in ``SwarmConfig.langgraph_json`` and compiled into a runnable graph by the
swarm compiler.

Validation enforces structural rules the compiler relies on, plus one policy
rule: every path from the entry node to ``END`` must pass through a
``human_approval`` node, so no swarm can deliver work without human sign-off.
"""

from __future__ import annotations

import re
from collections import defaultdict, deque
from typing import Annotated, Any, Literal, Self

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator

from chimera.core.enums import EmploymentType

END_NODE: Literal["END"] = "END"
_ID_PATTERN = re.compile(r"^[a-z][a-z0-9_]{1,63}$")


def _check_id(value: str) -> str:
    if not _ID_PATTERN.fullmatch(value):
        raise ValueError(f"id {value!r} must be snake_case, 2-64 chars, start with a letter")
    return value


SnakeId = Annotated[str, AfterValidator(_check_id)]


class ToolSpec(BaseModel):
    """A capability agents can call: an HTTP API, a local script or an MCP server."""

    model_config = ConfigDict(extra="forbid")

    id: SnakeId
    kind: Literal["api", "script", "mcp"]
    description: str
    config: dict[str, Any] = Field(
        default_factory=dict, description="Non-secret settings (base URL, command, server name)."
    )
    secret_refs: list[str] = Field(
        default_factory=list,
        description="Names of environment variables holding credentials. Never the values.",
    )


class AgentSpec(BaseModel):
    """A specialised persona, e.g. 'Jira Ticket Parser' or 'Code Reviewer'."""

    model_config = ConfigDict(extra="forbid")

    id: SnakeId
    name: str
    persona: str = Field(description="System-prompt description of role and standards.")
    tools: list[str] = Field(default_factory=list, description="ToolSpec ids this agent may call.")


class NodeSpec(BaseModel):
    """One step in the workflow graph."""

    model_config = ConfigDict(extra="forbid")

    id: SnakeId
    kind: Literal["agent", "human_approval"]
    agent_id: str | None = Field(default=None, description="Required when kind == 'agent'.")
    instruction: str = Field(description="What this step does with the current state.")

    @model_validator(mode="after")
    def _agent_binding(self) -> Self:
        if self.kind == "agent" and not self.agent_id:
            raise ValueError(f"agent node {self.id!r} needs agent_id")
        if self.kind == "human_approval" and self.agent_id:
            raise ValueError(f"human_approval node {self.id!r} must not bind an agent")
        return self


class EdgeSpec(BaseModel):
    """A transition. ``condition`` names a route chosen by the source node's output."""

    model_config = ConfigDict(extra="forbid")

    source: str
    target: str
    condition: str | None = None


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
        if self.entry_node not in node_ids:
            raise ValueError(f"entry_node {self.entry_node!r} is not a node")

        graph: dict[str, list[str]] = defaultdict(list)
        for edge in self.edges:
            if edge.source not in node_ids:
                raise ValueError(f"edge source {edge.source!r} is not a node")
            if edge.target not in node_ids and edge.target != END_NODE:
                raise ValueError(f"edge target {edge.target!r} is not a node")
            graph[edge.source].append(edge.target)

        reachable = _reachable(graph, self.entry_node, blocked=set())
        unreachable = node_ids - reachable
        if unreachable:
            raise ValueError(f"nodes unreachable from entry: {sorted(unreachable)}")
        if END_NODE not in reachable:
            raise ValueError("graph never reaches END")

        approvals = {n.id for n in self.nodes if n.kind == "human_approval"}
        if END_NODE in _reachable(graph, self.entry_node, blocked=approvals):
            raise ValueError("every path to END must pass through a human_approval node")
        return self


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
