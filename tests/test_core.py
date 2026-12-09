"""Settings, prompts, scoring, data policy, LLM client and memory (no services needed)."""

import uuid
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from pydantic import BaseModel, ValidationError

from chimera.acquisition.scoring import VolumeScore, VolumeSubScores
from chimera.core.config import PROJECT_ROOT, Settings
from chimera.core.enums import AIUsePolicy, DataClass, EmploymentType
from chimera.core.errors import DataPolicyError, LLMError, LLMRefusalError, PromptNotFoundError
from chimera.core.llm import AnthropicLLM
from chimera.core.policy import EngagementPolicy, LLMRoute, require_llm_route_allowed
from chimera.core.prompts import PromptLoader
from chimera.integrations.hindsight_memory import SwarmMemory, bank_id_for

# --- settings -------------------------------------------------------------


def test_settings_reject_sync_driver() -> None:
    with pytest.raises(ValidationError, match="asyncpg"):
        Settings(database_url="postgresql://u:p@h/db")


def test_secrets_are_masked() -> None:
    s = Settings(anthropic_api_key="sk-ant-secret")  # type: ignore[arg-type]
    assert "sk-ant-secret" not in repr(s)
    assert s.sync_database_url.startswith("postgresql+psycopg://")


# --- prompts --------------------------------------------------------------

PROMPT_PLACEHOLDERS = {
    "acquisition/govcon_requirements": {"solicitation_id", "document"},
    "swarm_architect/meta_agent": {
        "employment_type",
        "role",
        "company",
        "job_description",
        "onboarding_documents",
        "initial_tasks",
        "lessons",
    },
}


@pytest.mark.parametrize(("name", "fields"), PROMPT_PLACEHOLDERS.items())
def test_prompts_render(name: str, fields: set[str]) -> None:
    loader = PromptLoader(PROJECT_ROOT / "prompts")
    rendered = loader.render(name, **{f: f"<{f}>" for f in fields})
    assert all(f"<{f}>" in rendered for f in fields)
    with pytest.raises(KeyError):
        loader.render(name)


@pytest.mark.parametrize(
    "path",
    sorted(p for p in (PROJECT_ROOT / "prompts").rglob("*.md") if p.name != "README.md"),
    ids=lambda p: str(p.relative_to(PROJECT_ROOT / "prompts")),
)
def test_every_prompt_is_a_valid_template(path: Path) -> None:
    from string import Template

    template = Template(path.read_text(encoding="utf-8"))
    assert template.is_valid(), f"{path} has a malformed $placeholder (use $$ for a dollar sign)"
    template.substitute({name: "x" for name in template.get_identifiers()})


def test_prompt_loader_blocks_traversal(tmp_path: Path) -> None:
    (tmp_path / "prompts").mkdir()
    (tmp_path / "secret.md").write_text("x")
    loader = PromptLoader(tmp_path / "prompts")
    with pytest.raises(PromptNotFoundError):
        loader.raw("../secret")
    with pytest.raises(PromptNotFoundError):
        loader.raw("missing")


# --- scoring --------------------------------------------------------------


def test_volume_score_weights() -> None:
    score = VolumeScore(
        sub_scores=VolumeSubScores(
            automatability=100, low_friction_entry=80, workflow_compatibility=60, rationale="r"
        )
    )
    assert score.total == 50 + 24 + 12
    assert score.passes(85.0)
    assert not score.passes(86.0)


def test_threshold_is_strict() -> None:
    score = VolumeScore(
        sub_scores=VolumeSubScores(
            automatability=85, low_friction_entry=85, workflow_compatibility=85, rationale="r"
        )
    )
    assert not score.passes(85.0)


# --- LLM client -----------------------------------------------------------


class Out(BaseModel):
    answer: str


class FakeMessages:
    def __init__(self, response: Any) -> None:
        self.response = response
        self.kwargs: dict[str, Any] = {}

    async def parse(self, **kwargs: Any) -> Any:
        self.kwargs = kwargs
        return self.response


def fake_llm(response: Any, **settings: Any) -> tuple[AnthropicLLM, FakeMessages]:
    messages = FakeMessages(response)
    client = SimpleNamespace(beta=SimpleNamespace(messages=messages))
    return AnthropicLLM(Settings(**settings), client=client), messages  # type: ignore[arg-type]


async def test_llm_returns_parsed_output() -> None:
    llm, messages = fake_llm(
        SimpleNamespace(stop_reason="end_turn", parsed_output=Out(answer="ok"))
    )
    result = await llm.generate(system="s", user="u", schema=Out)
    assert result == Out(answer="ok")
    assert messages.kwargs["fallbacks"] == "default"
    assert messages.kwargs["output_format"] is Out
    assert messages.kwargs["model"] == "claude-opus-5-5"


async def test_llm_fallbacks_can_be_disabled() -> None:
    llm, messages = fake_llm(
        SimpleNamespace(stop_reason="end_turn", parsed_output=Out(answer="ok")),
        llm_refusal_fallbacks=False,
    )
    await llm.generate(system="s", user="u", schema=Out)
    assert "fallbacks" not in messages.kwargs


@pytest.mark.parametrize(
    ("stop_reason", "parsed", "error"),
    [
        ("refusal", None, LLMRefusalError),
        ("max_tokens", None, LLMError),
        ("end_turn", None, LLMError),
    ],
)
async def test_llm_errors(stop_reason: str, parsed: Any, error: type[Exception]) -> None:
    llm, _ = fake_llm(SimpleNamespace(stop_reason=stop_reason, parsed_output=parsed))
    with pytest.raises(error):
        await llm.generate(system="s", user="u", schema=Out)


def policy(**overrides: Any) -> EngagementPolicy:
    fields: dict[str, Any] = {
        "workload_id": uuid.uuid4(),
        "employment_type": EmploymentType.CONTRACT,
        "ai_use_policy": AIUsePolicy.ALLOWED,
        "allow_cloud_llm": True,
    }
    return EngagementPolicy(**(fields | overrides))


def test_policy_allows_permitted_cloud_use() -> None:
    require_llm_route_allowed(policy(), LLMRoute.COMMERCIAL, tool="anthropic")


@pytest.mark.parametrize(
    ("overrides", "route", "match"),
    [
        ({"ai_use_policy": AIUsePolicy.UNKNOWN}, LLMRoute.LOCAL, "AI-use policy"),
        ({"ai_use_policy": AIUsePolicy.PROHIBITED}, LLMRoute.LOCAL, "prohibits"),
        ({"allow_cloud_llm": False}, LLMRoute.COMMERCIAL, "cloud LLM"),
        ({"data_class": DataClass.CUI}, LLMRoute.COMMERCIAL, "CUI"),
        (
            {"ai_use_policy": AIUsePolicy.APPROVED_TOOLS_ONLY, "approved_ai_tools": {"copilot"}},
            LLMRoute.COMMERCIAL,
            "not an approved",
        ),
    ],
)
def test_policy_fails_closed(overrides: dict[str, Any], route: LLMRoute, match: str) -> None:
    with pytest.raises(DataPolicyError, match=match):
        require_llm_route_allowed(policy(**overrides), route, tool="anthropic")


def test_cui_allowed_on_gov_cloud_and_local() -> None:
    cui = policy(data_class=DataClass.CUI, allow_cloud_llm=False)
    require_llm_route_allowed(cui, LLMRoute.GOV_CLOUD, tool="bedrock")
    require_llm_route_allowed(cui, LLMRoute.LOCAL, tool="llama")


def test_approved_tools_are_case_insensitive() -> None:
    p = policy(ai_use_policy=AIUsePolicy.APPROVED_TOOLS_ONLY, approved_ai_tools={"anthropic"})
    require_llm_route_allowed(p, LLMRoute.COMMERCIAL, tool="Anthropic")


async def test_llm_checks_policy_before_calling() -> None:
    llm, messages = fake_llm(SimpleNamespace(stop_reason="end_turn", parsed_output=None))
    with pytest.raises(DataPolicyError):
        await llm.generate(system="s", user="u", schema=Out, policy=policy(allow_cloud_llm=False))
    assert messages.kwargs == {}


async def test_llm_runs_with_permitted_policy() -> None:
    llm, _ = fake_llm(SimpleNamespace(stop_reason="end_turn", parsed_output=Out(answer="ok")))
    assert await llm.generate(system="s", user="u", schema=Out, policy=policy()) == Out(answer="ok")


# --- integrations ---------------------------------------------------------


def test_hindsight_bank_is_per_workload() -> None:
    a, b = uuid.uuid4(), uuid.uuid4()
    assert bank_id_for(a) != bank_id_for(b)
    assert bank_id_for(a) == f"chimera-{a}"


class FakeHindsight:
    def __init__(self) -> None:
        self.retained: list[tuple[str, str]] = []

    async def aretain(self, bank: str, content: str, **_: Any) -> None:
        self.retained.append((bank, content))


@pytest.mark.parametrize(
    "overrides",
    [
        {"data_class": DataClass.CUI},
        {"allow_cloud_llm": False},
        {"ai_use_policy": AIUsePolicy.UNKNOWN},
    ],
)
async def test_memory_retain_is_policy_checked(overrides: dict[str, Any]) -> None:
    fake = FakeHindsight()
    memory = SwarmMemory(Settings(), client=fake)  # type: ignore[arg-type]
    with pytest.raises(DataPolicyError):
        await memory.record_outcome(policy(**overrides), summary="secret")
    assert fake.retained == []


async def test_memory_retain_goes_to_workload_bank() -> None:
    fake = FakeHindsight()
    memory = SwarmMemory(Settings(), client=fake)  # type: ignore[arg-type]
    p = policy()
    await memory.record_lesson(p, lesson_key="k", content="Lesson: say hello.", support=3)
    assert fake.retained == [(bank_id_for(p.workload_id), "Lesson: say hello.")]


async def test_memory_lesson_retain_is_policy_checked() -> None:
    fake = FakeHindsight()
    memory = SwarmMemory(Settings(), client=fake)  # type: ignore[arg-type]
    with pytest.raises(DataPolicyError):
        await memory.record_lesson(
            policy(ai_use_policy=AIUsePolicy.UNKNOWN), lesson_key="k", content="x", support=3
        )
    assert fake.retained == []
    assert not hasattr(memory, "record_correction")  # single corrections are never retained
