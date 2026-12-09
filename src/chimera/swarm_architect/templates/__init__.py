"""Vetted swarm templates, addressed by ``(template_id, version)``."""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

from chimera.core.enums import EmploymentType
from chimera.swarm_architect.blueprint import SwarmBlueprint
from chimera.swarm_architect.registry import ToolRegistry, UnknownRegistryIdError
from chimera.swarm_architect.templates.base import SwarmTemplate, TemplateParams
from chimera.swarm_architect.templates.library import (
    DraftCritic,
    PlanExecute,
    QATestWriter,
    ResearchFanOut,
    SingleAgent,
    TriageRoute,
)

TEMPLATES: dict[tuple[str, int], SwarmTemplate[Any]] = {
    (t.template_id, t.version): t
    for t in (
        SingleAgent(),
        PlanExecute(),
        ResearchFanOut(),
        DraftCritic(),
        TriageRoute(),
        QATestWriter(),
    )
}


def get_template(template_id: str, version: int) -> SwarmTemplate[Any]:
    try:
        return TEMPLATES[(template_id, version)]
    except KeyError:
        raise UnknownRegistryIdError(f"unknown template {template_id!r} v{version}") from None


def expand_template(
    template_id: str,
    version: int,
    params: Mapping[str, Any],
    *,
    employment_type: EmploymentType,
    tools: ToolRegistry,
) -> SwarmBlueprint:
    """Validate ``params`` against the template and return its blueprint."""
    return get_template(template_id, version).expand(
        params, employment_type=employment_type, tools=tools
    )


def catalog() -> str:
    """Human- and model-readable list of templates and their parameter schemas."""
    entries = []
    for (template_id, version), template in sorted(TEMPLATES.items()):
        schema = json.dumps(template.params_model.model_json_schema(), indent=1)
        entries.append(
            f"### {template_id} (version {version})\n{template.description}\n\n"
            f"Parameters (JSON Schema):\n{schema}"
        )
    return "\n\n".join(entries)


__all__ = [
    "TEMPLATES",
    "SwarmTemplate",
    "TemplateParams",
    "catalog",
    "expand_template",
    "get_template",
]
