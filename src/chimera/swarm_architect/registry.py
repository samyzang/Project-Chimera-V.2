"""Server-side registries the compiler resolves every blueprint id from.

A blueprint names tools, models and conditions; it never carries code,
credentials or expressions. The compiler looks each id up here and fails on
anything unknown, so the graph that runs is built only from vetted parts:

* :class:`ToolRegistry`: tool definitions with authoritative data-flow labels,
  the env-var names of their credentials, and the runner that executes them.
* :class:`ModelRegistry`: model ids (``"default"``, ...) to ``StructuredLLM``
  instances; the concrete model comes from settings, never from a blueprint.
* :data:`CONDITIONS`: the closed edge vocabulary and which node kinds may use it.
"""

from __future__ import annotations

import os
import uuid
from collections.abc import Awaitable, Callable, Iterable, Mapping
from dataclasses import dataclass, field, replace
from typing import Any, Literal

from pydantic import BaseModel, Field

from chimera.core.config import Settings
from chimera.core.errors import ChimeraError, ExternalToolError
from chimera.core.llm import AnthropicLLM, StructuredLLM
from chimera.core.policy import EngagementPolicy
from chimera.swarm_architect.blueprint import ALLOWED_CONDITIONS, EdgeCondition, ToolSpec


class SwarmCompileError(ChimeraError):
    """A blueprint cannot be compiled into a runnable graph."""


class UnknownRegistryIdError(SwarmCompileError):
    """A blueprint referenced a tool, model or condition the server does not know."""


CONDITIONS: Mapping[EdgeCondition, frozenset[str]] = {
    cond: frozenset(kind for kind, allowed in ALLOWED_CONDITIONS.items() if cond in allowed)
    for cond in EdgeCondition
}
"""Condition registry: each condition and the node kinds allowed to emit it."""


def resolve_condition(value: str, node_kind: str) -> EdgeCondition:
    """Return the registered condition, or fail if unknown or not allowed on ``node_kind``."""
    try:
        cond = EdgeCondition(value)
    except ValueError:
        raise UnknownRegistryIdError(f"unknown condition {value!r}") from None
    if node_kind not in CONDITIONS[cond]:
        raise UnknownRegistryIdError(f"condition {value!r} is not allowed on {node_kind} nodes")
    return cond


class ToolCall(BaseModel):
    """What a tool runner receives. Built by the compiler, never by an LLM."""

    tool_id: str
    idempotency_key: str = Field(description="Stable per (thread_id, node_id, checkpoint_id).")
    task_id: uuid.UUID | None = None
    workload_id: uuid.UUID | None = None
    input: str = Field(description="Approved draft, sub-task or agent query.")
    recipient: str | None = Field(
        default=None, description="Fixed by the task's origin, never by model output."
    )
    config: dict[str, Any] = Field(default_factory=dict)
    policy: EngagementPolicy | None = Field(
        default=None,
        description="The task's engagement policy. Runners that need it fail closed without it.",
    )
    origin: Literal["agent", "node"] = Field(
        default="agent",
        description="agent: ``input`` is a query an agent chose (model output); "
        "node: a tool node passes the current draft.",
    )


class ToolResult(BaseModel):
    ok: bool = True
    output: str = ""
    external_id: str | None = Field(default=None, description="Id of the created message etc.")
    untrusted: bool = Field(
        default=False, description="The output is third-party content: data, never instructions."
    )


ToolRunner = Callable[[ToolCall, Mapping[str, str]], Awaitable[ToolResult]]
"""``runner(call, secrets)``; ``secrets`` maps env-var names to values at call time."""


@dataclass(frozen=True)
class ToolDefinition:
    id: str
    kind: Literal["api", "script", "mcp"]
    description: str
    reads_private: bool
    untrusted_source: bool
    external_write: bool
    secret_refs: tuple[str, ...] = ()
    config: Mapping[str, Any] = field(default_factory=dict)
    runner: ToolRunner | None = None
    needs_secrets: bool = True

    def spec(self) -> ToolSpec:
        return ToolSpec(
            id=self.id,
            kind=self.kind,
            description=self.description,
            reads_private=self.reads_private,
            untrusted_source=self.untrusted_source,
            external_write=self.external_write,
            config=dict(self.config),
            secret_refs=list(self.secret_refs),
        )

    async def run(self, call: ToolCall) -> ToolResult:
        if self.runner is None:
            raise ExternalToolError(f"tool {self.id!r} has no runner registered on this server")
        secrets = {name: os.environ[name] for name in self.secret_refs if name in os.environ}
        missing = sorted(set(self.secret_refs) - set(secrets))
        if missing and self.needs_secrets:
            raise ExternalToolError(f"tool {self.id!r} is missing credentials in env: {missing}")
        return await self.runner(call, secrets)


class ToolRegistry:
    """Tool id -> definition. Labels here override anything a blueprint claims."""

    def __init__(self, tools: Iterable[ToolDefinition] = ()) -> None:
        self._tools: dict[str, ToolDefinition] = {}
        for tool in tools:
            self.register(tool)

    def register(self, tool: ToolDefinition) -> None:
        self._tools[tool.id] = tool

    def ids(self) -> list[str]:
        return sorted(self._tools)

    def get(self, tool_id: str) -> ToolDefinition:
        try:
            return self._tools[tool_id]
        except KeyError:
            raise UnknownRegistryIdError(f"unknown tool {tool_id!r}") from None

    def spec(self, tool_id: str) -> ToolSpec:
        return self.get(tool_id).spec()

    def with_runner(self, tool_id: str, runner: ToolRunner) -> ToolRegistry:
        """A copy with ``runner`` attached to ``tool_id``."""
        copy = ToolRegistry(self._tools.values())
        copy.register(replace(self.get(tool_id), runner=runner))
        return copy

    def with_all_runners(self, runner: ToolRunner) -> ToolRegistry:
        """A copy where every tool uses ``runner`` (stubs for dry runs and tests)."""
        return ToolRegistry(
            replace(t, runner=runner, needs_secrets=False) for t in self._tools.values()
        )

    def check_spec(self, spec: ToolSpec) -> ToolDefinition:
        """Fail unless ``spec`` matches the registered tool's labels and credentials."""
        tool = self.get(spec.id)
        expected = tool.spec()
        for attr in ("reads_private", "untrusted_source", "external_write", "kind"):
            if getattr(spec, attr) != getattr(expected, attr):
                raise SwarmCompileError(
                    f"tool {spec.id!r}: blueprint {attr}={getattr(spec, attr)!r} does not match "
                    f"the registry ({getattr(expected, attr)!r})"
                )
        if set(spec.secret_refs) - set(expected.secret_refs):
            raise SwarmCompileError(f"tool {spec.id!r} references unregistered secrets")
        return tool


def default_tool_registry() -> ToolRegistry:
    """Built-in tool catalogue. Runners are attached by the execution module."""
    return ToolRegistry(
        [
            ToolDefinition(
                id="workspace_read",
                kind="script",
                description="Read files in the engagement's isolated workspace.",
                reads_private=True,
                untrusted_source=False,
                external_write=False,
            ),
            ToolDefinition(
                id="test_runner",
                kind="script",
                description="Run the project's test suite inside the workspace container.",
                reads_private=True,
                untrusted_source=False,
                external_write=False,
            ),
            ToolDefinition(
                id="web_search",
                kind="api",
                description="Search the public web (results are untrusted).",
                reads_private=False,
                untrusted_source=True,
                external_write=False,
            ),
            ToolDefinition(
                id="jira_read",
                kind="api",
                description="Read Jira issues and comments for this engagement.",
                reads_private=True,
                untrusted_source=True,
                external_write=False,
                secret_refs=("JIRA_API_TOKEN",),
            ),
            ToolDefinition(
                id="slack_post",
                kind="api",
                description="Post the approved reply to the originating Slack channel or thread.",
                reads_private=False,
                untrusted_source=False,
                external_write=True,
                secret_refs=("SLACK_BOT_TOKEN",),
            ),
            ToolDefinition(
                id="email_send",
                kind="api",
                description="Send the approved email reply to the original sender.",
                reads_private=False,
                untrusted_source=False,
                external_write=True,
                secret_refs=("GMAIL_OAUTH_TOKEN",),
            ),
            ToolDefinition(
                id="jira_comment",
                kind="api",
                description="Add the approved comment to the originating Jira issue.",
                reads_private=False,
                untrusted_source=False,
                external_write=True,
                secret_refs=("JIRA_API_TOKEN",),
            ),
        ]
    )


class ModelRegistry:
    """Model id -> ``StructuredLLM``. Blueprints name ids, never concrete models."""

    def __init__(self, models: Mapping[str, StructuredLLM]) -> None:
        self._models = dict(models)

    def ids(self) -> list[str]:
        return sorted(self._models)

    def get(self, model_id: str) -> StructuredLLM:
        try:
            return self._models[model_id]
        except KeyError:
            raise UnknownRegistryIdError(f"unknown model {model_id!r}") from None


def default_model_registry(settings: Settings) -> ModelRegistry:
    """``default`` is the configured Claude model (``CHIMERA_LLM_MODEL``)."""
    return ModelRegistry({"default": AnthropicLLM(settings)})


_PROCESS_TOOLS: ToolRegistry | None = None


def process_tool_registry() -> ToolRegistry:
    """The registry this worker process compiles swarms against."""
    global _PROCESS_TOOLS
    if _PROCESS_TOOLS is None:
        _PROCESS_TOOLS = default_tool_registry()
    return _PROCESS_TOOLS


def register_tool_runner(
    tool_id: str, runner: ToolRunner, *, needs_secrets: bool | None = None
) -> None:
    """Attach the code that executes ``tool_id`` (called by the execution module at startup).

    ``needs_secrets=False`` is for runners that resolve per-engagement credentials
    themselves instead of the tool's shared ``secret_refs``.
    """
    global _PROCESS_TOOLS
    registry = process_tool_registry().with_runner(tool_id, runner)
    if needs_secrets is not None:
        registry.register(replace(registry.get(tool_id), needs_secrets=needs_secrets))
    _PROCESS_TOOLS = registry
