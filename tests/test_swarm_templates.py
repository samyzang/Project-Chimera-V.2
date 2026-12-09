from typing import Any

import pytest
from pydantic import ValidationError

from chimera.core.enums import EmploymentType
from chimera.swarm_architect.blueprint import EdgeCondition
from chimera.swarm_architect.dry_run import dry_run
from chimera.swarm_architect.registry import UnknownRegistryIdError, default_tool_registry
from chimera.swarm_architect.templates import TEMPLATES, catalog, expand_template
from test_swarm_support import TEMPLATE_PARAMS, template_blueprint

TEMPLATE_IDS = sorted({tid for tid, _ in TEMPLATES})


def test_library_size() -> None:
    assert 5 <= len(TEMPLATES) <= 8
    assert set(TEMPLATE_PARAMS) == set(TEMPLATE_IDS)


@pytest.mark.parametrize("template_id", TEMPLATE_IDS)
@pytest.mark.parametrize("deliver", [None, "slack_post"])
async def test_template_expands_and_dry_runs_every_edge(
    template_id: str, deliver: str | None
) -> None:
    bp = template_blueprint(template_id, deliver_tool=deliver)
    report = await dry_run(bp)
    assert report.errors == []
    assert report.uncovered == []
    assert report.ok


@pytest.mark.parametrize("template_id", TEMPLATE_IDS)
def test_template_safety_features(template_id: str) -> None:
    bp = template_blueprint(template_id)
    clarify = [n for n in bp.nodes if n.purpose == "clarification"]
    assert len(clarify) == 1, "every template ends needs_clarification in a human interrupt"
    assert any(e.condition is EdgeCondition.NEEDS_CLARIFICATION for e in bp.edges)
    # Delivery only runs after review approval.
    (deliver,) = [n for n in bp.nodes if n.kind == "tool" and n.tool_id == "slack_post"]
    assert [(e.source, e.condition) for e in bp.in_edges(deliver.id)] == [
        ("review", EdgeCondition.APPROVED)
    ]
    # Every loop is capped.
    if any(bp.loops_back(e) for e in bp.edges):
        assert any(n.max_iterations for n in bp.nodes)


def test_verifier_templates_have_a_verifier() -> None:
    for template_id in ("plan_execute", "research_fanout", "qa_test_writer", "draft_critic"):
        bp = template_blueprint(template_id)
        assert any(e.condition is EdgeCondition.VERIFIED for e in bp.edges), template_id


def test_research_fan_out_is_bounded_and_read_only() -> None:
    bp = template_blueprint("research_fanout", max_width=3)
    (node,) = [n for n in bp.nodes if n.fan_out]
    assert node.fan_out is not None and node.fan_out.max_width == 3
    tools = {t.id: t for t in bp.tools}
    assert node.agent_id is not None
    assert not any(tools[t].external_write for t in bp.agent(node.agent_id).tools)


def test_triage_reader_has_no_tools_and_unrouted_labels_ask_the_human() -> None:
    bp = template_blueprint("triage_route")
    (reader,) = [n for n in bp.nodes if n.kind == "reader"]
    assert reader.agent_id is not None and bp.agent(reader.agent_id).tools == []
    targets = {e.condition: e.target for e in bp.out_edges(reader.id)}
    assert targets[EdgeCondition.OTHER] == "clarify"
    assert targets[EdgeCondition.INCIDENT] == "clarify"
    assert targets[EdgeCondition.QUESTION] == "handle_question"


@pytest.mark.parametrize(
    ("template_id", "overrides", "error"),
    [
        ("single_agent", {"unexpected": 1}, ValidationError),
        ("single_agent", {"max_iterations": 50}, ValidationError),
        ("single_agent", {"deliver_tool": "web_search"}, ValueError),
        ("single_agent", {"deliver_tool": "carrier_pigeon"}, UnknownRegistryIdError),
        ("plan_execute", {"executor_tools": ["email_send"]}, ValueError),
        ("research_fanout", {"max_width": 99}, ValidationError),
        ("triage_route", {"routes": {"other": {"name": "x", "persona": "y"}}}, ValidationError),
    ],
)
def test_template_parameters_are_validated(
    template_id: str, overrides: dict[str, Any], error: type[Exception]
) -> None:
    with pytest.raises(error):
        template_blueprint(template_id, **overrides)


def test_unknown_template() -> None:
    with pytest.raises(UnknownRegistryIdError):
        expand_template(
            "free_for_all",
            1,
            {},
            employment_type=EmploymentType.W2,
            tools=default_tool_registry(),
        )


def test_catalog_lists_every_template_with_schema() -> None:
    text = catalog()
    for template_id in TEMPLATE_IDS:
        assert f"### {template_id} (version 1)" in text
    assert '"max_iterations"' in text
