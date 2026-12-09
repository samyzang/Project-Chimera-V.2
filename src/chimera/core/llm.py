"""LLM access for every module.

Modules depend on the :class:`StructuredLLM` protocol, never on a vendor SDK, so
tests can inject a fake and a local model can be added later. The default
implementation calls Claude through the official Anthropic SDK and returns
validated Pydantic objects using structured outputs.

Data policy: callers pass the :class:`~chimera.core.policy.EngagementPolicy` of
the workload whose data is in the prompt; the client refuses the call if that
policy does not allow its route. ``policy=None`` is only for data that belongs
to no engagement (public postings, the user's own vault).
"""

from __future__ import annotations

from typing import Protocol, TypeVar

import anthropic
from anthropic.types.beta import BetaOutputConfigParam
from pydantic import BaseModel

from chimera.core.config import Settings
from chimera.core.errors import LLMError, LLMRefusalError
from chimera.core.policy import EngagementPolicy, LLMRoute, require_llm_route_allowed

T = TypeVar("T", bound=BaseModel)

_FALLBACK_BETA = "server-side-fallback-2026-07-01"


class StructuredLLM(Protocol):
    """Anything that turns a prompt into a validated Pydantic object."""

    async def generate(
        self,
        *,
        system: str,
        user: str,
        schema: type[T],
        policy: EngagementPolicy | None = None,
    ) -> T:
        """Return ``schema`` populated by the model.

        Args:
            policy: Policy of the engagement whose data is in the prompt, if any.

        Raises:
            DataPolicyError: The engagement's policy forbids this model route.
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

    route = LLMRoute.COMMERCIAL
    tool_name = "anthropic"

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

    async def generate(
        self,
        *,
        system: str,
        user: str,
        schema: type[T],
        policy: EngagementPolicy | None = None,
    ) -> T:
        if policy is not None:
            require_llm_route_allowed(policy, self.route, tool=self.tool_name)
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
