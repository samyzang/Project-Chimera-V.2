"""Shared fakes for the swarm tests (no tests here)."""

from __future__ import annotations

import json
import re
import uuid
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any, TypeVar

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command
from pydantic import BaseModel

from chimera.core.enums import AIUsePolicy, EmploymentType
from chimera.core.errors import DataPolicyError
from chimera.core.policy import EngagementPolicy, LLMRoute, require_llm_route_allowed
from chimera.swarm_architect.blueprint import SwarmBlueprint
from chimera.swarm_architect.compiler import (
    AgentStep,
    CompileContext,
    ReaderOutput,
    SwarmGraph,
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
from chimera.swarm_architect.templates import expand_template

T = TypeVar("T", bound=BaseModel)
FIXTURES = Path(__file__).parent / "fixtures" / "swarm"
_STEP = re.compile(r"^Step id: ([a-z][a-z0-9_]*)", re.MULTILINE)

Responder = Callable[[str, str, type[BaseModel]], Any]


def load_fixture(name: str) -> dict[str, Any]:
    data: dict[str, Any] = json.loads((FIXTURES / name).read_text())
    return data


def step_of(user: str) -> str | None:
    match = _STEP.search(user)
    return match.group(1) if match else None


class FakeLLM:
    """Implements ``StructuredLLM``. Answers per step id; enforces the policy route."""

    def __init__(
        self,
        script: Mapping[str, Any] | None = None,
        *,
        responder: Responder | None = None,
        queue: list[Any] | None = None,
        route: LLMRoute = LLMRoute.COMMERCIAL,
    ) -> None:
        self.script = dict(script or {})
        self.responder = responder
        self.queue = list(queue or [])
        self.route = route
        self.calls: list[dict[str, Any]] = []

    async def generate(
        self,
        *,
        system: str,
        user: str,
        schema: type[T],
        policy: EngagementPolicy | None = None,
    ) -> T:
        if policy is not None:
            require_llm_route_allowed(policy, self.route, tool="anthropic")
        node = step_of(user)
        self.calls.append({"node": node, "schema": schema.__name__, "user": user})
        if self.queue:
            value = self.queue.pop(0)
        elif self.responder is not None:
            value = self.responder(node or "", user, schema)
        else:
            entry = self.script.get(node or "")
            if isinstance(entry, list):
                value = entry.pop(0) if len(entry) > 1 else entry[0]
            else:
                value = entry
        if value is None:
            value = default_answer(node or "", schema)
        if isinstance(value, BaseModel):
            return schema.model_validate(value.model_dump())
        return schema.model_validate(value)

    def calls_for(self, node: str) -> list[dict[str, Any]]:
        return [c for c in self.calls if c["node"] == node]


def default_answer(node: str, schema: type[BaseModel]) -> dict[str, Any]:
    if schema is ReaderOutput:
        return {"summary": f"{node} summary", "label": "question", "self_confidence": 0.9}
    if schema is AgentStep:
        return {
            "output": f"{node} output",
            "self_confidence": 0.95,
            "verdict": "verified",
            "subtasks": ["a", "b"],
        }
    raise AssertionError(f"no default for {schema.__name__}")


class ToolRecorder:
    def __init__(self) -> None:
        self.calls: list[ToolCall] = []

    async def __call__(self, call: ToolCall, secrets: Mapping[str, str]) -> ToolResult:
        self.calls.append(call)
        return ToolResult(
            ok=True, output=f"{call.tool_id} ok", external_id=f"ext-{len(self.calls)}"
        )

    def writes(self, tools: ToolRegistry) -> list[ToolCall]:
        return [c for c in self.calls if tools.get(c.tool_id).external_write]


class FakeMemory:
    def __init__(self, *, lessons: list[str] | None = None, fail: bool = False) -> None:
        self.lessons = lessons or []
        self.fail = fail
        self.corrections: list[dict[str, Any]] = []

    async def recall_guidance(self, policy: EngagementPolicy, query: str, **_: Any) -> list[str]:
        return list(self.lessons)

    async def record_correction(self, policy: EngagementPolicy, **kwargs: Any) -> None:
        if self.fail:
            raise DataPolicyError("hindsight route not allowed for this engagement")
        self.corrections.append(kwargs)


def allowed_policy(**overrides: Any) -> EngagementPolicy:
    values: dict[str, Any] = {
        "workload_id": uuid.uuid4(),
        "employment_type": EmploymentType.CONTRACT,
        "ai_use_policy": AIUsePolicy.ALLOWED,
        "allow_cloud_llm": True,
    }
    return EngagementPolicy(**(values | overrides))


TEMPLATE_PARAMS: dict[str, dict[str, Any]] = {
    "single_agent": {"agent_name": "Replier", "persona": "Answers.", "task_instruction": "Reply."},
    "plan_execute": {"executor_persona": "Executes.", "verification_criteria": "Correct."},
    "research_fanout": {"research_focus": "Market sizing", "max_width": 2},
    "draft_critic": {"drafter_persona": "Writes.", "critic_rubric": "Clear and correct."},
    "triage_route": {
        "routes": {
            "question": {"name": "Answerer", "persona": "Answers questions."},
            "bug": {"name": "Bug Triager", "persona": "Triage bugs."},
        }
    },
    "qa_test_writer": {"test_framework": "pytest", "coverage_goal": "Edge cases."},
}


def template_blueprint(
    template_id: str, *, deliver_tool: str | None = "slack_post", **overrides: Any
) -> SwarmBlueprint:
    params = {
        "swarm_name": f"{template_id} swarm",
        "summary": "Handles the engagement's daily work.",
        **TEMPLATE_PARAMS[template_id],
        **overrides,
    }
    if deliver_tool:
        params["deliver_tool"] = deliver_tool
    return expand_template(
        template_id,
        1,
        params,
        employment_type=EmploymentType.CONTRACT,
        tools=default_tool_registry(),
    )


class Harness:
    """A compiled graph on an in-memory checkpointer, with a recording tool runner."""

    def __init__(
        self,
        blueprint: SwarmBlueprint,
        llm: FakeLLM,
        *,
        policy: EngagementPolicy | None = None,
    ) -> None:
        self.recorder = ToolRecorder()
        self.tools = default_tool_registry().with_all_runners(self.recorder)
        self.llm = llm
        self.policy = policy or allowed_policy()
        ctx = CompileContext(
            blueprint=blueprint,
            policy=self.policy,
            models=ModelRegistry({"default": llm}),
            tools=self.tools,
        )
        self.graph: SwarmGraph = compile_blueprint(ctx, checkpointer=InMemorySaver())
        self.config: Any = {"configurable": {"thread_id": str(uuid.uuid4())}}

    async def start(self, task_input: dict[str, Any]) -> Any:
        state = initial_state(
            task_id=uuid.uuid4(), workload_id=self.policy.workload_id, task_input=task_input
        )
        await self.graph.ainvoke(state, self.config, version="v2")
        return await self.graph.aget_state(self.config)

    async def decide(self, decision: dict[str, Any]) -> Any:
        snapshot = await self.graph.aget_state(self.config)
        (intr,) = snapshot.interrupts
        await self.graph.ainvoke(Command(resume={intr.id: decision}), self.config, version="v2")
        return await self.graph.aget_state(self.config)
