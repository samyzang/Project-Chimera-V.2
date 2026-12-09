"""The Meta-Agent: pick a vetted template for a workload, or (rarely) propose a graph.

The Meta-Agent's normal output is ``{template_id, version, parameters}``; the
template turns those into a :class:`SwarmBlueprint`. Only when no template
fits may it emit a full blueprint. That free-form blueprint is validated more
strictly (registered tools with matching labels, size and loop limits) and is
stored with ``blueprint_approved=False``, so it cannot run until a human
approves it.
"""

from __future__ import annotations

import json
import logging
from typing import Any

from pydantic import BaseModel, Field, ValidationError

from chimera.core.enums import EmploymentType
from chimera.core.errors import ChimeraError, ExternalToolError
from chimera.core.llm import StructuredLLM
from chimera.core.policy import EngagementPolicy
from chimera.core.prompts import get_prompt_loader
from chimera.integrations.hindsight_memory import SwarmMemory
from chimera.swarm_architect.blueprint import SwarmBlueprint
from chimera.swarm_architect.registry import SwarmCompileError, ToolRegistry
from chimera.swarm_architect.settings import SwarmSettings, get_swarm_settings
from chimera.swarm_architect.templates import catalog, expand_template

logger = logging.getLogger(__name__)

_FREE_FORM_MAX_WIDTH = 4
_FREE_FORM_MAX_ITERATIONS = 3
_FREE_FORM_MAX_TEXT = 4000


class MetaAgentError(ChimeraError):
    """The Meta-Agent could not produce a valid swarm design."""


class WorkloadBrief(BaseModel):
    """What the Meta-Agent knows about the engagement."""

    company: str
    role: str
    employment_type: EmploymentType
    job_description: str = ""
    onboarding_documents: str = ""
    initial_tasks: list[str] = Field(default_factory=list)


class TemplateChoice(BaseModel):
    """The Meta-Agent's structured answer."""

    use_template: bool = Field(description="False only when no template fits the work.")
    template_id: str = Field(default="", description="Template id from the catalogue.")
    template_version: int = Field(default=1)
    parameters_json: str = Field(
        default="{}", description="JSON object matching the template's parameter schema."
    )
    rationale: str = Field(description="Why this template and these parameters, briefly.")


class SwarmDesign(BaseModel):
    """A validated design ready to be stored as a ``SwarmConfig`` version."""

    blueprint: SwarmBlueprint
    template_id: str | None
    template_version: int | None
    parameters: dict[str, Any] | None
    rationale: str
    lessons: list[str] = Field(default_factory=list)

    @property
    def free_form(self) -> bool:
        return self.template_id is None


def validate_free_form(
    blueprint: SwarmBlueprint, tools: ToolRegistry, settings: SwarmSettings | None = None
) -> SwarmBlueprint:
    """Stricter checks for a blueprint that did not come from a vetted template."""
    settings = settings or get_swarm_settings()
    problems: list[str] = []
    if len(blueprint.nodes) > settings.swarm_free_form_max_nodes:
        problems.append(f"more than {settings.swarm_free_form_max_nodes} nodes")
    if len(blueprint.agents) > settings.swarm_free_form_max_agents:
        problems.append(f"more than {settings.swarm_free_form_max_agents} agents")
    for spec in blueprint.tools:
        try:
            tools.check_spec(spec)
        except SwarmCompileError as exc:
            problems.append(str(exc))
    for node in blueprint.nodes:
        if node.fan_out and node.fan_out.max_width > _FREE_FORM_MAX_WIDTH:
            problems.append(f"{node.id}: fan-out wider than {_FREE_FORM_MAX_WIDTH}")
        if node.max_iterations and node.max_iterations > _FREE_FORM_MAX_ITERATIONS:
            problems.append(f"{node.id}: max_iterations above {_FREE_FORM_MAX_ITERATIONS}")
        if len(node.instruction) > _FREE_FORM_MAX_TEXT:
            problems.append(f"{node.id}: instruction too long")
    for agent in blueprint.agents:
        if agent.model != "default":
            problems.append(f"{agent.id}: free-form blueprints must use the default model")
        if len(agent.persona) > _FREE_FORM_MAX_TEXT:
            problems.append(f"{agent.id}: persona too long")
    if not any(n.purpose == "clarification" for n in blueprint.nodes):
        problems.append("needs a clarification human_approval node")
    if problems:
        raise MetaAgentError("free-form blueprint rejected: " + "; ".join(problems))
    return blueprint


class MetaAgent:
    def __init__(
        self,
        llm: StructuredLLM,
        *,
        tools: ToolRegistry,
        memory: SwarmMemory | None = None,
    ) -> None:
        self._llm = llm
        self._tools = tools
        self._memory = memory
        self._prompts = get_prompt_loader()

    async def _lessons(self, policy: EngagementPolicy, brief: WorkloadBrief) -> list[str]:
        if self._memory is None:
            return []
        try:
            return await self._memory.recall_guidance(
                policy, f"How should the swarm for {brief.role} at {brief.company} work?"
            )
        except ExternalToolError as exc:
            logger.warning("meta-agent: recall failed: %s", exc)
            return []

    def _render(self, name: str, brief: WorkloadBrief, lessons: list[str], error: str) -> str:
        return self._prompts.render(
            name,
            employment_type=brief.employment_type.value,
            role=brief.role,
            company=brief.company,
            job_description=brief.job_description or "(none)",
            onboarding_documents=brief.onboarding_documents or "(none)",
            initial_tasks="\n".join(f"- {t}" for t in brief.initial_tasks) or "(none)",
            lessons="\n".join(f"- {lesson}" for lesson in lessons) or "(none)",
            templates=catalog(),
            tools="\n".join(
                f"- {t.id}: {t.description} (reads_private={t.reads_private}, "
                f"untrusted_source={t.untrusted_source}, external_write={t.external_write})"
                for t in (self._tools.get(i) for i in self._tools.ids())
            ),
            previous_error=error or "(none)",
        )

    async def design(self, brief: WorkloadBrief, policy: EngagementPolicy) -> SwarmDesign:
        """Choose and expand a template, or produce a strictly validated free-form design.

        Raises:
            DataPolicyError: The workload's policy forbids sending its data to the LLM.
            MetaAgentError: No valid design after one retry.
        """
        lessons = await self._lessons(policy, brief)
        system = self._prompts.render("swarm_architect/meta_agent_system")
        error = ""
        for _attempt in range(2):
            choice = await self._llm.generate(
                system=system,
                user=self._render("swarm_architect/meta_agent", brief, lessons, error)
                + "\n\n"
                + self._render("swarm_architect/meta_agent_catalog", brief, lessons, error),
                schema=TemplateChoice,
                policy=policy,
            )
            if not choice.use_template:
                return await self._free_form(brief, policy, lessons, choice.rationale)
            try:
                params = json.loads(choice.parameters_json)
                if not isinstance(params, dict):
                    raise ValueError("parameters_json must be a JSON object")
                blueprint = expand_template(
                    choice.template_id,
                    choice.template_version,
                    params,
                    employment_type=brief.employment_type,
                    tools=self._tools,
                )
            except (ValueError, ValidationError, SwarmCompileError) as exc:
                error = f"{type(exc).__name__}: {exc}"
                logger.info("meta-agent: template choice rejected: %s", error)
                continue
            return SwarmDesign(
                blueprint=blueprint,
                template_id=choice.template_id,
                template_version=choice.template_version,
                parameters=params,
                rationale=choice.rationale,
                lessons=lessons,
            )
        raise MetaAgentError(f"no valid template choice: {error}")

    async def _free_form(
        self,
        brief: WorkloadBrief,
        policy: EngagementPolicy,
        lessons: list[str],
        rationale: str,
    ) -> SwarmDesign:
        blueprint = await self._llm.generate(
            system=self._prompts.render("swarm_architect/meta_agent_system"),
            user=self._render("swarm_architect/free_form_blueprint", brief, lessons, ""),
            schema=SwarmBlueprint,
            policy=policy,
        )
        blueprint = SwarmBlueprint.model_validate(blueprint.model_dump())
        validate_free_form(blueprint, self._tools)
        return SwarmDesign(
            blueprint=blueprint,
            template_id=None,
            template_version=None,
            parameters=None,
            rationale=rationale,
            lessons=lessons,
        )
