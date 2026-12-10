"""Tool-using LLM access for research agents (Module 7).

:class:`~chimera.core.llm.StructuredLLM` turns one prompt into one validated
object. A research agent instead runs a loop: the model calls the API's
server-side web search and web fetch tools, asks the caller to run client tools
(read-only GitHub lookups, recording findings), and continues until it is done.
:class:`ResearchLLM` is the small protocol for that loop. Modules depend on the
protocol; :class:`AnthropicResearchLLM` is the Anthropic implementation and tests
use a scripted fake.

The caller owns the loop and every budget decision: each :meth:`step` is one
Messages API request, and the caller decides whether to make the next one.

Data policy: only public material may enter a research conversation (topic
text, dependency names, public URLs, the repository's own docs). No workload
data, so no engagement policy applies.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, Literal, Protocol, cast

import anthropic
from anthropic.types.beta import BetaOutputConfigParam
from pydantic import BaseModel, ConfigDict, Field

from chimera.core.errors import LLMError
from chimera.core.policy import LLMRoute

_FALLBACK_BETA = "server-side-fallback-2026-07-01"
_TASK_BUDGET_BETA = "task-budgets-2026-03-13"
WEB_SEARCH_TOOL = "web_search_20260318"
WEB_FETCH_TOOL = "web_fetch_20260318"

StopReason = Literal["end_turn", "tool_use", "pause_turn", "max_tokens", "refusal", "other"]


class ClientToolSpec(BaseModel):
    """A tool the caller runs itself. Its input schema must be strict-compatible."""

    model_config = ConfigDict(frozen=True)

    name: str
    description: str
    input_schema: dict[str, Any]


class WebToolConfig(BaseModel):
    """The API's server-side web tools. Only one of the two domain lists may be set."""

    model_config = ConfigDict(frozen=True)

    enabled: bool = True
    allowed_domains: tuple[str, ...] = ()
    blocked_domains: tuple[str, ...] = ()
    max_uses_per_request: int = Field(default=5, ge=1)


class ResearchUsage(BaseModel):
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    web_search_requests: int = 0
    web_fetch_requests: int = 0

    @property
    def total_tokens(self) -> int:
        return (
            self.input_tokens
            + self.output_tokens
            + self.cache_read_tokens
            + self.cache_write_tokens
        )

    @property
    def server_tool_calls(self) -> int:
        return self.web_search_requests + self.web_fetch_requests


class ToolCall(BaseModel):
    id: str
    name: str
    input: dict[str, Any]


class ToolResult(BaseModel):
    tool_call_id: str
    content: str
    is_error: bool = False


class AgentStep(BaseModel):
    """What one request produced."""

    stop_reason: StopReason
    tool_calls: list[ToolCall] = Field(default_factory=list)
    text: str = ""
    usage: ResearchUsage = Field(default_factory=ResearchUsage)
    model: str | None = None


class ResearchConversation(Protocol):
    async def step(
        self,
        tool_results: Sequence[ToolResult] = (),
        *,
        max_tokens: int,
        max_server_tool_uses: int,
    ) -> AgentStep:
        """Send the pending tool results (none on the first step) and return the next turn.

        After a ``pause_turn`` step, call again with no results; the conversation
        resumes the paused server-side turn.

        Args:
            max_tokens: Output cap for this request.
            max_server_tool_uses: Web searches plus fetches this request may make in
                total (at least 2; each of the two tools gets half).

        Raises:
            LLMError: The request failed.
        """
        ...


class ResearchLLM(Protocol):
    """Starts research conversations with read-only tools."""

    route: LLMRoute

    def start(
        self,
        *,
        system: str,
        brief: str,
        tools: Sequence[ClientToolSpec],
        web: WebToolConfig,
    ) -> ResearchConversation: ...


class AnthropicResearchLLM:
    """Research conversations on the Anthropic Messages API (manual tool loop).

    Each request: server-side ``web_search``/``web_fetch`` with domain filters and
    ``max_uses``; strict client tools; adaptive thinking with ``effort``; automatic
    prompt caching of the growing prefix; an advisory task budget; and server-side
    refusal fallbacks. The full assistant content is appended unchanged after every
    turn, so paused server-tool turns and thinking blocks replay as the API expects.
    """

    route = LLMRoute.COMMERCIAL

    def __init__(
        self,
        *,
        model: str,
        effort: Literal["low", "medium", "high", "xhigh", "max"],
        task_budget_tokens: int = 0,
        refusal_fallbacks: bool = True,
        api_key: str | None = None,
        client: anthropic.AsyncAnthropic | None = None,
    ) -> None:
        # Without an explicit key the SDK resolves credentials itself.
        self._client = client or anthropic.AsyncAnthropic(api_key=api_key)
        self._model = model
        self._effort = effort
        self._task_budget = task_budget_tokens
        self._fallbacks = refusal_fallbacks

    def start(
        self,
        *,
        system: str,
        brief: str,
        tools: Sequence[ClientToolSpec],
        web: WebToolConfig,
    ) -> _AnthropicConversation:
        return _AnthropicConversation(self, system=system, brief=brief, tools=tools, web=web)


def _web_tool(kind: str, name: str, web: WebToolConfig, max_uses: int) -> dict[str, Any]:
    tool: dict[str, Any] = {"type": kind, "name": name, "max_uses": max_uses}
    if web.allowed_domains:
        tool["allowed_domains"] = list(web.allowed_domains)
    elif web.blocked_domains:
        tool["blocked_domains"] = list(web.blocked_domains)
    return tool


class _AnthropicConversation:
    def __init__(
        self,
        llm: AnthropicResearchLLM,
        *,
        system: str,
        brief: str,
        tools: Sequence[ClientToolSpec],
        web: WebToolConfig,
    ) -> None:
        self._llm = llm
        self._system = system
        self._client_tools = [
            {
                "name": t.name,
                "description": t.description,
                "input_schema": t.input_schema,
                "strict": True,
            }
            for t in tools
        ]
        self._web = web
        self._messages: list[dict[str, Any]] = [{"role": "user", "content": brief}]
        self._container: str | None = None

    def _tools(self, max_server_tool_uses: int) -> list[dict[str, Any]]:
        tools: list[dict[str, Any]] = []
        if self._web.enabled:
            uses = max(1, min(self._web.max_uses_per_request, max_server_tool_uses // 2))
            tools.append(_web_tool(WEB_SEARCH_TOOL, "web_search", self._web, uses))
            tools.append(_web_tool(WEB_FETCH_TOOL, "web_fetch", self._web, uses))
        return tools + self._client_tools

    async def step(
        self,
        tool_results: Sequence[ToolResult] = (),
        *,
        max_tokens: int,
        max_server_tool_uses: int,
    ) -> AgentStep:
        if tool_results:
            self._messages.append(
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "tool_result",
                            "tool_use_id": r.tool_call_id,
                            "content": r.content,
                            "is_error": r.is_error,
                        }
                        for r in tool_results
                    ],
                }
            )
        llm = self._llm
        betas: list[str] = []
        extra: dict[str, Any] = {}
        output_config: dict[str, Any] = {"effort": llm._effort}
        if llm._fallbacks:
            betas.append(_FALLBACK_BETA)
            extra["fallbacks"] = "default"
        if llm._task_budget:
            betas.append(_TASK_BUDGET_BETA)
            output_config["task_budget"] = {"type": "tokens", "total": llm._task_budget}
        if self._container:
            extra["container"] = self._container
        if betas:
            extra["betas"] = betas
        try:
            response = await llm._client.beta.messages.create(
                model=llm._model,
                max_tokens=max_tokens,
                system=self._system,
                messages=cast(Any, self._messages),
                tools=cast(Any, self._tools(max_server_tool_uses)),
                output_config=cast(BetaOutputConfigParam, output_config),
                cache_control={"type": "ephemeral"},
                **extra,
            )
        except anthropic.RateLimitError as exc:
            raise LLMError(f"rate limited by Anthropic API: {exc}") from exc
        except anthropic.APIStatusError as exc:
            raise LLMError(f"Anthropic API error {exc.status_code}: {exc.message}") from exc
        except anthropic.APIConnectionError as exc:
            raise LLMError(f"could not reach Anthropic API: {exc}") from exc

        # Append the whole turn unchanged: thinking, server-tool and fallback blocks
        # must replay exactly, and a paused turn resumes from its trailing block.
        self._messages.append({"role": "assistant", "content": response.content})
        container = getattr(response, "container", None)
        if container is not None and getattr(container, "id", None):
            self._container = container.id

        calls: list[ToolCall] = []
        texts: list[str] = []
        for block in response.content:
            if block.type == "tool_use":
                calls.append(ToolCall(id=block.id, name=block.name, input=dict(block.input)))
            elif block.type == "text":
                texts.append(block.text)

        usage = response.usage
        server = usage.server_tool_use
        stop = response.stop_reason
        known: tuple[StopReason, ...] = (
            "end_turn",
            "tool_use",
            "pause_turn",
            "max_tokens",
            "refusal",
        )
        return AgentStep(
            stop_reason=cast(StopReason, stop) if stop in known else "other",
            tool_calls=calls,
            text="\n".join(texts),
            model=response.model,
            usage=ResearchUsage(
                input_tokens=usage.input_tokens,
                output_tokens=usage.output_tokens,
                cache_read_tokens=usage.cache_read_input_tokens or 0,
                cache_write_tokens=usage.cache_creation_input_tokens or 0,
                web_search_requests=server.web_search_requests if server else 0,
                web_fetch_requests=server.web_fetch_requests if server else 0,
            ),
        )
