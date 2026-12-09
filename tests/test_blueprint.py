from typing import Any

import pytest
from pydantic import ValidationError

from chimera.swarm_architect.blueprint import SwarmBlueprint, to_mermaid


def blueprint(**overrides: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "name": "qa_swarm",
        "employment_type": "CONTRACT",
        "summary": "Turns Jira tickets into tested patches.",
        "tools": [
            {
                "id": "jira_api",
                "kind": "api",
                "description": "Jira REST",
                "reads_private": True,
                "untrusted_source": True,
                "external_write": False,
                "secret_refs": ["JIRA_TOKEN"],
            }
        ],
        "agents": [
            {
                "id": "parser",
                "name": "Ticket Parser",
                "persona": "Reads tickets.",
                "tools": ["jira_api"],
            },
            {"id": "coder", "name": "Coder", "persona": "Writes code."},
        ],
        "nodes": [
            {"id": "parse_ticket", "kind": "agent", "agent_id": "parser", "instruction": "Parse."},
            {"id": "write_code", "kind": "agent", "agent_id": "coder", "instruction": "Code."},
            {
                "id": "review",
                "kind": "human_approval",
                "instruction": "Human reviews.",
                "max_iterations": 3,
            },
        ],
        "edges": [
            {"source": "parse_ticket", "target": "write_code"},
            {"source": "write_code", "target": "review"},
            {"source": "review", "target": "END", "condition": "approved"},
            {"source": "review", "target": "write_code", "condition": "changes_requested"},
            {"source": "review", "target": "END", "condition": "max_iterations_reached"},
        ],
        "entry_node": "parse_ticket",
    }
    data.update(overrides)
    return data


WRITE_TOOL = {
    "id": "slack_post",
    "kind": "api",
    "description": "Post to Slack",
    "reads_private": False,
    "untrusted_source": False,
    "external_write": True,
    "secret_refs": ["SLACK_BOT_TOKEN"],
}


def test_valid_blueprint() -> None:
    bp = SwarmBlueprint.model_validate(blueprint())
    assert bp.entry_node == "parse_ticket"


def test_path_to_end_must_pass_human_approval() -> None:
    data = blueprint()
    data["edges"].append({"source": "write_code", "target": "END"})
    with pytest.raises(ValidationError, match="human_approval"):
        SwarmBlueprint.model_validate(data)


def _add_delivery(data: dict[str, Any], *, source: str, condition: str | None) -> None:
    data["tools"].append(WRITE_TOOL)
    data["nodes"].append(
        {"id": "deliver", "kind": "tool", "tool_id": "slack_post", "instruction": "Send."}
    )
    data["edges"] = [e for e in data["edges"] if e.get("condition") != "approved"]
    data["edges"].append({"source": source, "target": "deliver", "condition": condition})
    data["edges"].append({"source": "deliver", "target": "END"})


def test_write_tool_behind_approval_is_valid() -> None:
    data = blueprint()
    _add_delivery(data, source="review", condition="approved")
    bp = SwarmBlueprint.model_validate(data)
    assert "deliver" in to_mermaid(bp)


def _trifecta(d: dict[str, Any]) -> None:
    d["tools"].append(WRITE_TOOL)
    d["agents"][0]["tools"].append("slack_post")


def _unbounded_cycle(d: dict[str, Any]) -> None:
    d["nodes"][2].pop("max_iterations")
    d["edges"].pop()


def _exit_back_into_cycle(d: dict[str, Any]) -> None:
    # The capped node's "exit" leads straight back into the loop.
    d["edges"][-1]["target"] = "write_code"


def _write_before_approval(d: dict[str, Any]) -> None:
    d["tools"].append(WRITE_TOOL)
    d["nodes"].append(
        {"id": "deliver", "kind": "tool", "tool_id": "slack_post", "instruction": "Send."}
    )
    d["edges"][1] = {"source": "write_code", "target": "deliver"}
    d["edges"].append({"source": "deliver", "target": "review"})


def _clarify_to_agent(d: dict[str, Any]) -> None:
    d["edges"][0] = {"source": "parse_ticket", "target": "write_code", "condition": "done"}
    d["edges"].append(
        {"source": "parse_ticket", "target": "write_code", "condition": "needs_clarification"}
    )


def _reader_with_tools(d: dict[str, Any]) -> None:
    d["nodes"][0]["kind"] = "reader"
    d["edges"][0] = {"source": "parse_ticket", "target": "write_code", "condition": "bug"}


def _fan_out(width: Any) -> Any:
    def mutate(d: dict[str, Any]) -> None:
        d["nodes"][1]["fan_out"] = {} if width is None else {"max_width": width}

    return mutate


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (lambda d: d["agents"][1].update(tools=["missing"]), "undefined tools"),
        (lambda d: d["nodes"][0].update(agent_id="ghost"), "undefined agent"),
        (lambda d: d.update(entry_node="nope"), "entry_node"),
        (lambda d: d["edges"].append({"source": "x", "target": "END"}), "edge source"),
        (
            lambda d: d["nodes"].append(
                {"id": "orphan", "kind": "agent", "agent_id": "coder", "instruction": "."}
            ),
            "unreachable",
        ),
        (lambda d: d["nodes"].append(dict(d["nodes"][0])), "duplicate node"),
        (lambda d: d["nodes"][0].update(id="Parse-Ticket"), "snake_case"),
        (lambda d: d["nodes"][2].update(agent_id="coder"), "must not bind"),
        (lambda d: d.update(edges=[*d["edges"][:2], d["edges"][3]]), "never reaches END"),
        (lambda d: d["tools"][0].update(api_key="sk-123"), "Extra inputs"),
        # Hardening
        (lambda d: d["edges"][2].update(condition="state['ok'] == True"), "Input should be"),
        (lambda d: d["edges"][0].update(condition="approved"), "may not use conditions"),
        (lambda d: d["edges"][2].update(condition=None), "mixes conditional"),
        (_unbounded_cycle, "every cycle needs"),
        (lambda d: d["edges"].pop(), "needs a 'max_iterations_reached' route"),
        (_exit_back_into_cycle, "every cycle needs"),
        (_trifecta, "lethal trifecta"),
        (
            lambda d: (d["tools"].append(WRITE_TOOL), d["agents"][1].update(tools=["slack_post"])),
            "holds external_write",
        ),
        (_write_before_approval, "must be entered only from"),
        (_clarify_to_agent, "clarification"),
        (_reader_with_tools, "reader node"),
        (_fan_out(None), "max_width"),
        (_fan_out(64), "less than or equal to 16"),
        (lambda d: d["tools"][0].update(secret_refs=["sk-live-abc"]), "env-var names"),
        (lambda d: d["tools"][0].pop("external_write"), "external_write"),
        (
            lambda d: d.update(edges=[e for e in d["edges"] if e.get("condition") != "approved"]),
            "needs an 'approved' route",
        ),
    ],
)
def test_invalid_blueprints(mutate: Any, message: str) -> None:
    data = blueprint()
    mutate(data)
    with pytest.raises(ValidationError, match=message):
        SwarmBlueprint.model_validate(data)


def test_round_trips_through_json() -> None:
    bp = SwarmBlueprint.model_validate(blueprint())
    assert SwarmBlueprint.model_validate_json(bp.model_dump_json()) == bp


def test_mermaid_shows_conditions() -> None:
    text = to_mermaid(SwarmBlueprint.model_validate(blueprint()))
    assert text.startswith("flowchart TD")
    assert "review -->|changes_requested| write_code" in text
    assert "(max 3)" in text
