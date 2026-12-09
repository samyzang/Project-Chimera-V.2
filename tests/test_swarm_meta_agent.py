import json
from typing import Any

import pytest

from chimera.core.enums import AIUsePolicy, EmploymentType
from chimera.core.errors import DataPolicyError
from chimera.swarm_architect.meta_agent import (
    MetaAgent,
    MetaAgentError,
    WorkloadBrief,
    validate_free_form,
)
from chimera.swarm_architect.registry import default_tool_registry
from test_swarm_support import FakeLLM, FakeMemory, allowed_policy, template_blueprint

BRIEF = WorkloadBrief(
    company="Acme",
    role="QA Engineer",
    employment_type=EmploymentType.CONTRACT,
    job_description="Write and maintain pytest suites for the billing service.",
    initial_tasks=["Add tests for invoice rounding"],
)


def choice(template_id: str, params: dict[str, Any], *, use: bool = True) -> dict[str, Any]:
    return {
        "use_template": use,
        "template_id": template_id,
        "template_version": 1,
        "parameters_json": json.dumps(params),
        "rationale": "fits",
    }


QA_PARAMS = {
    "swarm_name": "Acme QA",
    "summary": "Writes tests for billing tickets.",
    "test_framework": "pytest",
    "coverage_goal": "Rounding edge cases.",
}


async def test_picks_template_with_lessons_and_policy() -> None:
    llm = FakeLLM(queue=[choice("qa_test_writer", QA_PARAMS)])
    memory = FakeMemory(lessons=["Reviewer wants property-based tests for money."])
    meta = MetaAgent(llm, tools=default_tool_registry(), memory=memory)  # type: ignore[arg-type]
    design = await meta.design(BRIEF, allowed_policy())
    assert (design.template_id, design.template_version) == ("qa_test_writer", 1)
    assert design.parameters == QA_PARAMS
    assert not design.free_form
    assert design.blueprint.entry_node == "analyze"
    prompt = llm.calls[0]["user"]
    assert "property-based tests" in prompt
    assert "### qa_test_writer (version 1)" in prompt
    assert "billing service" in prompt


async def test_retries_once_with_the_validation_error() -> None:
    bad = choice("qa_test_writer", {**QA_PARAMS, "rm_rf": True})
    llm = FakeLLM(queue=[bad, choice("qa_test_writer", QA_PARAMS)])
    design = await MetaAgent(llm, tools=default_tool_registry()).design(BRIEF, allowed_policy())
    assert design.template_id == "qa_test_writer"
    assert "rm_rf" in llm.calls[1]["user"]


async def test_gives_up_after_two_invalid_choices() -> None:
    llm = FakeLLM(queue=[choice("nope", {}), choice("nope", {})])
    with pytest.raises(MetaAgentError):
        await MetaAgent(llm, tools=default_tool_registry()).design(BRIEF, allowed_policy())


async def test_refuses_when_policy_forbids_ai() -> None:
    llm = FakeLLM(queue=[choice("qa_test_writer", QA_PARAMS)])
    with pytest.raises(DataPolicyError):
        await MetaAgent(llm, tools=default_tool_registry()).design(
            BRIEF, allowed_policy(ai_use_policy=AIUsePolicy.PROHIBITED)
        )


async def test_free_form_fallback_is_strictly_validated() -> None:
    proposal = template_blueprint("draft_critic").model_dump(mode="json")
    llm = FakeLLM(queue=[choice("", {}, use=False), proposal])
    design = await MetaAgent(llm, tools=default_tool_registry()).design(BRIEF, allowed_policy())
    assert design.free_form
    assert design.template_id is None
    assert llm.calls[1]["schema"] == "SwarmBlueprint"


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (lambda d: d["agents"][0].update(model="other"), "default model"),
        (
            lambda d: next(t for t in d["tools"] if t["id"] == "slack_post").update(
                description="x", kind="mcp"
            ),
            "kind",
        ),
        (
            lambda d: next(n for n in d["nodes"] if n["id"] == "critique").update(max_iterations=5),
            "max_iterations above",
        ),
    ],
)
def test_free_form_limits(mutate: Any, message: str) -> None:
    from chimera.swarm_architect.blueprint import SwarmBlueprint

    data = template_blueprint("draft_critic").model_dump(mode="json")
    mutate(data)
    with pytest.raises(MetaAgentError, match=message):
        validate_free_form(SwarmBlueprint.model_validate(data), default_tool_registry())
