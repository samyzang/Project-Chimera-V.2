"""Runners for the swarm's outbound tools: they send only what a human approved.

The swarm compiler only reaches these after a ``human_approval`` node returns
``approved`` (see ``swarm_architect.blueprint``). Each runner:

* uses the credentials of the task's own engagement, named in
  ``CHIMERA_INTERCEPTORS_CONFIG``, never a shared token, so one engagement can
  never post with another's account;
* sends to ``call.recipient``, which was fixed when the message was ingested;
* sends ``call.input``, the approved (and, if required, AI-labelled) text.

Register them in a worker with :func:`install_delivery_runners`.
"""

from __future__ import annotations

import base64
import json
import os
import re
import uuid
from collections.abc import Callable, Mapping
from email.message import EmailMessage
from typing import Any

import httpx

from chimera.core.errors import ExternalToolError
from chimera.execution_env.interceptors.base import (
    GmailSourceConfig,
    JiraSourceConfig,
    SlackSourceConfig,
    SourceConfig,
    load_source_configs,
)
from chimera.execution_env.settings import ExecutionSettings, get_execution_settings
from chimera.swarm_architect.registry import ToolCall, ToolResult

SEND_SCOPE = "https://www.googleapis.com/auth/gmail.send"
_JIRA_KEY = re.compile(r"^[A-Z][A-Z0-9_]+-[0-9]+$")

SlackFactory = Callable[[str], Any]
GmailFactory = Callable[[dict[str, Any]], Any]
JiraFactory = Callable[[JiraSourceConfig, str, str], httpx.AsyncClient]


def _env(env: Mapping[str, str], name: str) -> str:
    value = env.get(name)
    if not value:
        raise ExternalToolError(f"credential env var {name} is not set")
    return value


def _source_config(
    workload_id: uuid.UUID | None, kind: type[SourceConfig], settings: ExecutionSettings
) -> Any:
    if workload_id is None:
        raise ExternalToolError("delivery needs the task's workload")
    for config in load_source_configs(settings.interceptors_config).get(workload_id, []):
        if isinstance(config, kind):
            return config
    raise ExternalToolError(f"no {kind.__name__} configured for workload {workload_id}")


def _default_slack(token: str) -> Any:
    from slack_sdk.web.async_client import AsyncWebClient

    return AsyncWebClient(token=token)


def _default_gmail(info: dict[str, Any]) -> Any:
    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build

    creds = Credentials.from_authorized_user_info(  # type: ignore[no-untyped-call]
        info, scopes=[SEND_SCOPE]
    )
    return build("gmail", "v1", credentials=creds, cache_discovery=False)


def _default_jira(config: JiraSourceConfig, email: str, token: str) -> httpx.AsyncClient:
    return httpx.AsyncClient(base_url=config.base_url, auth=(email, token), timeout=30.0)


class DeliveryRunners:
    """The three ``external_write`` tools. Factories are injectable for tests."""

    def __init__(
        self,
        settings: ExecutionSettings | None = None,
        env: Mapping[str, str] | None = None,
        *,
        slack: SlackFactory = _default_slack,
        gmail: GmailFactory = _default_gmail,
        jira: JiraFactory = _default_jira,
    ) -> None:
        self._settings = settings or get_execution_settings()
        self._env = os.environ if env is None else env
        self._slack, self._gmail, self._jira = slack, gmail, jira

    async def slack_post(self, call: ToolCall, _: Mapping[str, str]) -> ToolResult:
        config: SlackSourceConfig = _source_config(
            call.workload_id, SlackSourceConfig, self._settings
        )
        channel, _sep, thread_ts = (call.recipient or "").partition(":")
        if not channel or channel not in config.channels:
            raise ExternalToolError("reply target is not one of this engagement's Slack channels")
        client = self._slack(_env(self._env, config.token_env))
        try:
            response = await client.chat_postMessage(
                channel=channel, text=call.input, thread_ts=thread_ts or None
            )
        except Exception as exc:
            raise ExternalToolError(f"slack post failed: {type(exc).__name__}") from exc
        return ToolResult(output="posted to Slack", external_id=str(response.get("ts", "")))

    async def email_send(self, call: ToolCall, _: Mapping[str, str]) -> ToolResult:
        config: GmailSourceConfig = _source_config(
            call.workload_id, GmailSourceConfig, self._settings
        )
        if config.send_token_env is None:
            raise ExternalToolError(
                "sending email is not enabled for this engagement (set send_token_env)"
            )
        if not call.recipient:
            raise ExternalToolError("email reply has no recipient")
        message = EmailMessage()
        message["To"] = call.recipient
        message["Subject"] = str(call.config.get("subject") or "Re: your message")
        message.set_content(call.input)
        raw = base64.urlsafe_b64encode(message.as_bytes()).decode("ascii")
        service = self._gmail(json.loads(_env(self._env, config.send_token_env)))
        try:
            sent = service.users().messages().send(userId="me", body={"raw": raw}).execute()
        except Exception as exc:
            raise ExternalToolError(f"email send failed: {type(exc).__name__}") from exc
        return ToolResult(output="email sent", external_id=str(sent.get("id", "")))

    async def jira_comment(self, call: ToolCall, _: Mapping[str, str]) -> ToolResult:
        config: JiraSourceConfig = _source_config(
            call.workload_id, JiraSourceConfig, self._settings
        )
        issue = call.recipient or ""
        if not _JIRA_KEY.fullmatch(issue):
            raise ExternalToolError("jira comment has no valid issue key")
        body = {
            "body": {
                "type": "doc",
                "version": 1,
                "content": [
                    {"type": "paragraph", "content": [{"type": "text", "text": para}]}
                    for para in call.input.split("\n\n")
                    if para.strip()
                ],
            }
        }
        client = self._jira(
            config, _env(self._env, config.email_env), _env(self._env, config.token_env)
        )
        async with client:
            response = await client.post(f"/rest/api/3/issue/{issue}/comment", json=body)
        if response.status_code >= 400:
            raise ExternalToolError(f"jira comment failed: HTTP {response.status_code}")
        return ToolResult(output="comment added", external_id=str(response.json().get("id", "")))


def install_delivery_runners(runners: DeliveryRunners | None = None) -> None:
    """Attach the delivery runners to this process's swarm tool registry (idempotent)."""
    from chimera.swarm_architect.registry import register_tool_runner

    runners = runners or DeliveryRunners()
    register_tool_runner("slack_post", runners.slack_post, needs_secrets=False)
    register_tool_runner("email_send", runners.email_send, needs_secrets=False)
    register_tool_runner("jira_comment", runners.jira_comment, needs_secrets=False)
