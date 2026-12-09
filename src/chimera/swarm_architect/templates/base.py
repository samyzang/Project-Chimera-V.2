"""Shared machinery for vetted swarm templates.

A template is a versioned function from typed parameters to a
:class:`SwarmBlueprint`. Personas and node instructions live in
``prompts/swarm_architect/templates/<template_id>.md`` as ``## key`` sections,
rendered with the parameters, so no prompt text sits in Python source.
"""

from __future__ import annotations

import re
from abc import ABC, abstractmethod
from collections.abc import Iterable, Mapping
from typing import Any, ClassVar, Generic, TypeVar

from pydantic import BaseModel, ConfigDict, Field

from chimera.core.enums import EmploymentType
from chimera.core.prompts import get_prompt_loader
from chimera.swarm_architect.blueprint import (
    END_NODE,
    AgentSpec,
    EdgeCondition,
    EdgeSpec,
    FanOutSpec,
    NodeKind,
    NodeSpec,
    SwarmBlueprint,
    ToolSpec,
)
from chimera.swarm_architect.registry import ToolRegistry

_SECTION = re.compile(r"^## ([a-z_]+)\s*$", re.MULTILINE)


class TemplateParams(BaseModel):
    """Parameters every template takes."""

    model_config = ConfigDict(extra="forbid")

    swarm_name: str = Field(min_length=1, max_length=80)
    summary: str = Field(min_length=1, max_length=1000, description="What the swarm handles.")
    domain_notes: str = Field(
        default="",
        max_length=4000,
        description="Engagement conventions, tone and quality bar shared by every persona.",
    )
    max_iterations: int = Field(
        default=2, ge=1, le=5, description="Cap on revision rounds (verifier and human)."
    )
    deliver_tool: str | None = Field(
        default=None,
        description="Registered external_write tool that delivers the approved output "
        "(e.g. slack_post, email_send, jira_comment). Omit to only store the approved output.",
    )


P = TypeVar("P", bound=TemplateParams)


def render_sections(prompt_name: str, values: Mapping[str, str]) -> dict[str, str]:
    """Render a prompt file and split it into its ``## key`` sections."""
    rendered = get_prompt_loader().render(prompt_name, **values)
    parts = _SECTION.split(rendered)
    return {key: body.strip() for key, body in zip(parts[1::2], parts[2::2], strict=True)}


def template_texts(template_id: str, values: Mapping[str, str]) -> dict[str, str]:
    """Personas and instructions for one template, rendered with its parameters."""
    return render_sections(f"swarm_architect/templates/{template_id}", values)


class BlueprintBuilder:
    """Small helper that keeps template code declarative."""

    def __init__(self, params: TemplateParams, tools: ToolRegistry) -> None:
        self.params = params
        self._registry = tools
        self.agents: list[AgentSpec] = []
        self.nodes: list[NodeSpec] = []
        self.edges: list[EdgeSpec] = []
        self.tools: dict[str, ToolSpec] = {}

    def _tool(self, tool_id: str) -> ToolSpec:
        spec = self._registry.spec(tool_id)
        self.tools[tool_id] = spec
        return spec

    def agent(self, agent_id: str, name: str, persona: str, tools: Iterable[str] = ()) -> str:
        tool_ids = list(tools)
        for tool_id in tool_ids:
            if self._tool(tool_id).external_write:
                raise ValueError(f"agents may not hold write tool {tool_id!r}")
        self.agents.append(AgentSpec(id=agent_id, name=name, persona=persona, tools=tool_ids))
        return agent_id

    def node(
        self,
        node_id: str,
        kind: NodeKind,
        instruction: str,
        *,
        agent: str | None = None,
        tool: str | None = None,
        max_iterations: int | None = None,
        fan_out: int | None = None,
        clarification: bool = False,
    ) -> str:
        if tool is not None:
            self._tool(tool)
        self.nodes.append(
            NodeSpec(
                id=node_id,
                kind=kind,
                agent_id=agent,
                tool_id=tool,
                instruction=instruction,
                max_iterations=max_iterations,
                fan_out=FanOutSpec(max_width=fan_out) if fan_out else None,
                purpose="clarification" if clarification else "review",
            )
        )
        return node_id

    def edge(self, source: str, target: str, condition: EdgeCondition | None = None) -> None:
        self.edges.append(EdgeSpec(source=source, target=target, condition=condition))

    def clarification(self, texts: Mapping[str, str]) -> str:
        """The human interrupt every template ends a ``needs_clarification`` route in."""
        node = self.node(
            "clarify", "human_approval", texts["clarify_instruction"], clarification=True
        )
        self.edge(node, END_NODE)
        return node

    def review(self, texts: Mapping[str, str], *, revise: str | None) -> str:
        """Human review, optional change loop back to ``revise``, then optional delivery."""
        cap = self.params.max_iterations if revise else None
        node = self.node(
            "review", "human_approval", texts["review_instruction"], max_iterations=cap
        )
        deliver = self.params.deliver_tool
        if deliver is not None:
            if not self._registry.get(deliver).external_write:
                raise ValueError(f"deliver_tool {deliver!r} is not an external_write tool")
            self.node("deliver", "tool", texts["deliver_instruction"], tool=deliver)
            self.edge(node, "deliver", EdgeCondition.APPROVED)
            self.edge("deliver", END_NODE)
        else:
            self.edge(node, END_NODE, EdgeCondition.APPROVED)
        self.edge(node, END_NODE, EdgeCondition.REJECTED)
        if revise is not None:
            self.edge(node, revise, EdgeCondition.CHANGES_REQUESTED)
            self.edge(node, END_NODE, EdgeCondition.MAX_ITERATIONS_REACHED)
        return node

    def build(self, *, employment_type: EmploymentType, entry: str) -> SwarmBlueprint:
        return SwarmBlueprint(
            name=self.params.swarm_name,
            employment_type=employment_type,
            summary=self.params.summary,
            agents=self.agents,
            tools=list(self.tools.values()),
            nodes=self.nodes,
            edges=self.edges,
            entry_node=entry,
        )


class SwarmTemplate(ABC, Generic[P]):
    """A vetted, versioned topology."""

    template_id: ClassVar[str]
    version: ClassVar[int]
    description: ClassVar[str]
    params_model: type[P]

    def expand(
        self,
        params: Mapping[str, Any] | P,
        *,
        employment_type: EmploymentType,
        tools: ToolRegistry,
    ) -> SwarmBlueprint:
        """Validate ``params`` and return the blueprint they produce."""
        p = self.params_model.model_validate(
            params.model_dump() if isinstance(params, BaseModel) else params
        )
        values = {k: str(v) for k, v in p.model_dump().items() if isinstance(v, str | int)}
        values.setdefault("deliver_tool", p.deliver_tool or "")
        builder = BlueprintBuilder(p, tools)
        entry = self.build(p, builder, template_texts(self.template_id, values))
        return builder.build(employment_type=employment_type, entry=entry)

    @abstractmethod
    def build(self, p: P, b: BlueprintBuilder, texts: Mapping[str, str]) -> str:
        """Add agents, nodes and edges to ``b``; return the entry node id."""
