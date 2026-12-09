from typing import Any

import pytest
from pydantic import ValidationError

from chimera.swarm_architect.blueprint import SwarmBlueprint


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
            {"id": "review", "kind": "human_approval", "instruction": "Human reviews."},
        ],
        "edges": [
            {"source": "parse_ticket", "target": "write_code"},
            {"source": "write_code", "target": "review"},
            {"source": "review", "target": "END", "condition": "approved"},
            {"source": "review", "target": "write_code", "condition": "changes_requested"},
        ],
        "entry_node": "parse_ticket",
    }
    data.update(overrides)
    return data


def test_valid_blueprint() -> None:
    bp = SwarmBlueprint.model_validate(blueprint())
    assert bp.entry_node == "parse_ticket"


def test_path_to_end_must_pass_human_approval() -> None:
    data = blueprint()
    data["edges"].append({"source": "write_code", "target": "END", "condition": "trivial"})
    with pytest.raises(ValidationError, match="human_approval"):
        SwarmBlueprint.model_validate(data)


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
