"""Settings, prompts, scoring, LLM client and ruflo adapter (no services needed)."""

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from pydantic import BaseModel, ValidationError

from chimera.acquisition.scoring import VolumeScore, VolumeSubScores
from chimera.core.config import PROJECT_ROOT, Settings
from chimera.core.enums import EmploymentType
from chimera.core.errors import DataPolicyError, LLMError, LLMRefusalError, PromptNotFoundError
from chimera.core.llm import AnthropicLLM, require_cloud_llm_allowed
from chimera.core.prompts import PromptLoader
from chimera.integrations.hindsight_memory import bank_id_for
from chimera.integrations.ruflo import _parse_json_tail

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
    "acquisition/volume_scorer": {"language", "employment_type", "posting"},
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


def test_data_policy() -> None:
    require_cloud_llm_allowed(allow_cloud_llm=True, employment_type=EmploymentType.CONTRACT)
    with pytest.raises(DataPolicyError):
        require_cloud_llm_allowed(allow_cloud_llm=False, employment_type=EmploymentType.W2)
    with pytest.raises(DataPolicyError, match="CUI"):
        require_cloud_llm_allowed(allow_cloud_llm=True, employment_type=EmploymentType.GOVCON)


# --- integrations ---------------------------------------------------------


def test_hindsight_bank_is_per_workload() -> None:
    import uuid

    a, b = uuid.uuid4(), uuid.uuid4()
    assert bank_id_for(a) != bank_id_for(b)
    assert bank_id_for(a) == f"chimera-{a}"


def test_ruflo_json_parsing() -> None:
    assert _parse_json_tail('banner\n{"id": "agent-1"}') == {"id": "agent-1"}
    assert _parse_json_tail("no json") == {"output": "no json"}
    assert _parse_json_tail("[1, 2]") == {"output": "[1, 2]"}
