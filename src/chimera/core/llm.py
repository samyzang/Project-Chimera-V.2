"""LLM access for every module.

Modules depend on the :class:`StructuredLLM` protocol, never on a vendor SDK, so
tests can inject a fake and a local model can be added later. The default
implementation calls Claude through the official Anthropic SDK and returns
validated Pydantic objects using structured outputs.

Data policy: a workload's data reaches a cloud LLM only if the workload allows
it (see :func:`require_cloud_llm_allowed`).
"""

from __future__ import annotations

from typing import Protocol, TypeVar

import anthropic
from anthropic.types.beta import BetaOutputConfigParam
from pydantic import BaseModel

from chimera.core.config import Settings
from chimera.core.enums import EmploymentType
from chimera.core.errors import DataPolicyError, LLMError, LLMRefusalError

T = TypeVar("T", bound=BaseModel)

_FALLBACK_BETA = "server-side-fallback-2026-07-01"


class StructuredLLM(Protocol):
    """Anything that turns a prompt into a validated Pydantic object."""

    async def generate(self, *, system: str, user: str, schema: type[T]) -> T:
        """Return ``schema`` populated by the model.

        Raises:
            LLMRefusalError: The model declined the request.
            LLMError: The call failed or produced unusable output.
        """
        ...


class AnthropicLLM:
    """Claude via the Anthropic Messages API with structured outputs.

    Adaptive thinking is always on for the default model; depth is controlled
    with ``effort``. Server-side refusal fallbacks are enabled unless disabled
    in settings.
    """

    def __init__(self, settings: Settings, client: anthropic.AsyncAnthropic | None = None) -> None:
        if client is None:
            api_key = settings.anthropic_api_key
            # Without an explicit key the SDK resolves credentials itself
            # (ANTHROPIC_API_KEY, `ant auth login` profile, workload identity).
            client = anthropic.AsyncAnthropic(
                api_key=api_key.get_secret_value() if api_key else None
            )
        self._client = client
        self._model = settings.llm_model
        self._effort = settings.llm_effort
        self._max_tokens = settings.llm_max_tokens
        self._fallbacks = settings.llm_refusal_fallbacks

    async def generate(self, *, system: str, user: str, schema: type[T]) -> T:
        extra: dict[str, object] = {}
        if self._fallbacks:
            extra = {"betas": [_FALLBACK_BETA], "fallbacks": "default"}
        try:
            response = await self._client.beta.messages.parse(
                model=self._model,
                max_tokens=self._max_tokens,
                system=system,
                messages=[{"role": "user", "content": user}],
                output_config=BetaOutputConfigParam(effort=self._effort),
                output_format=schema,
                **extra,  # type: ignore[arg-type]
            )
        except anthropic.RateLimitError as exc:
            raise LLMError(f"rate limited by Anthropic API: {exc}") from exc
        except anthropic.APIStatusError as exc:
            raise LLMError(f"Anthropic API error {exc.status_code}: {exc.message}") from exc
        except anthropic.APIConnectionError as exc:
            raise LLMError(f"could not reach Anthropic API: {exc}") from exc

        if response.stop_reason == "refusal":
            raise LLMRefusalError("model declined the request")
        if response.stop_reason == "max_tokens":
            raise LLMError("output truncated at max_tokens; raise CHIMERA_LLM_MAX_TOKENS")
        parsed = response.parsed_output
        if parsed is None:
            raise LLMError("model returned no structured output")
        return parsed


def require_cloud_llm_allowed(*, allow_cloud_llm: bool, employment_type: EmploymentType) -> None:
    """Refuse to send a workload's data to a cloud LLM unless its policy allows it.

    GOVCON workloads may hold Controlled Unclassified Information, which must not
    go to a commercial endpoint that is not authorized for CUI, so they are
    refused regardless of the flag until an authorized endpoint is configured.

    Raises:
        DataPolicyError: If the data must stay local.
    """
    if employment_type is EmploymentType.GOVCON:
        raise DataPolicyError(
            "GOVCON workload data may contain CUI; configure an authorized endpoint first"
        )
    if not allow_cloud_llm:
        raise DataPolicyError("workload does not permit sending its data to a cloud LLM")
