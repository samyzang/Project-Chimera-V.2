"""Read-only inbound interceptors (Slack, Gmail, Jira) that queue tasks per workload."""

from __future__ import annotations

import json
import os
from collections.abc import Mapping

import httpx

from chimera.core.errors import ExternalToolError
from chimera.execution_env.interceptors.base import (
    GmailSourceConfig,
    InboundItem,
    Interceptor,
    JiraSourceConfig,
    SlackSourceConfig,
    SourceConfig,
    default_task_type,
    ingest,
    load_source_configs,
)
from chimera.execution_env.interceptors.gmail import READONLY_SCOPE, GmailInterceptor
from chimera.execution_env.interceptors.jira import JiraInterceptor
from chimera.execution_env.interceptors.slack import SlackInterceptor

__all__ = [
    "GmailInterceptor",
    "GmailSourceConfig",
    "InboundItem",
    "Interceptor",
    "JiraInterceptor",
    "JiraSourceConfig",
    "SlackInterceptor",
    "SlackSourceConfig",
    "SourceConfig",
    "build_interceptor",
    "default_task_type",
    "ingest",
    "load_source_configs",
]


def _secret(env: Mapping[str, str], name: str) -> str:
    value = env.get(name)
    if not value:
        raise ExternalToolError(f"credential env var {name} is not set")
    return value


def build_interceptor(config: SourceConfig, env: Mapping[str, str] | None = None) -> Interceptor:
    """Build a real reader from its config; credentials come only from named env vars."""
    env = os.environ if env is None else env
    if isinstance(config, SlackSourceConfig):
        from slack_sdk import WebClient

        return SlackInterceptor(WebClient(token=_secret(env, config.token_env)), config.channels)
    if isinstance(config, GmailSourceConfig):
        from google.oauth2.credentials import Credentials
        from googleapiclient.discovery import build

        info = json.loads(_secret(env, config.token_env))
        creds = Credentials.from_authorized_user_info(  # type: ignore[no-untyped-call]
            info, scopes=[READONLY_SCOPE]
        )
        service = build("gmail", "v1", credentials=creds, cache_discovery=False)
        return GmailInterceptor(service, config.query)
    client = httpx.Client(
        base_url=config.base_url,
        auth=(_secret(env, config.email_env), _secret(env, config.token_env)),
        timeout=30.0,
    )
    return JiraInterceptor(client, config.jql)
