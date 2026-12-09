"""Outbound delivery runners: per-engagement credentials, fixed recipients."""

from __future__ import annotations

import base64
import json
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest

from chimera.core.errors import ExternalToolError
from chimera.execution_env.delivery import DeliveryRunners
from chimera.execution_env.interceptors.base import InboundItem, reply_address
from chimera.execution_env.settings import ExecutionSettings
from chimera.swarm_architect.registry import ToolCall

A, B = uuid.uuid4(), uuid.uuid4()


@pytest.fixture
def settings(tmp_path: Path) -> ExecutionSettings:
    path = tmp_path / "interceptors.json"
    path.write_text(
        json.dumps(
            {
                str(A): [
                    {"source": "slack", "channels": ["C1"], "token_env": "A_SLACK"},
                    {"source": "email", "token_env": "A_GMAIL", "send_token_env": "A_SEND"},
                    {
                        "source": "jira",
                        "base_url": "https://a.atlassian.net",
                        "jql": "x",
                        "email_env": "A_JIRA_EMAIL",
                        "token_env": "A_JIRA",
                    },
                ],
                str(B): [{"source": "slack", "channels": ["C9"], "token_env": "B_SLACK"}],
            }
        )
    )
    return ExecutionSettings(interceptors_config=path)


ENV = {
    "A_SLACK": "xoxb-a",
    "B_SLACK": "xoxb-b",
    "A_SEND": json.dumps({"token": "t"}),
    "A_JIRA_EMAIL": "me@example.com",
    "A_JIRA": "tok",
}


def call(tool: str, recipient: str | None, workload: uuid.UUID = A) -> ToolCall:
    return ToolCall(
        tool_id=tool,
        idempotency_key="k",
        workload_id=workload,
        input="Approved.",
        recipient=recipient,
    )


class FakeSlack:
    def __init__(self, token: str) -> None:
        self.token = token
        self.posts: list[dict[str, Any]] = []

    async def chat_postMessage(self, **kw: Any) -> dict[str, Any]:
        self.posts.append(kw)
        return {"ts": "1.2"}


def test_reply_addresses() -> None:
    now = datetime.now(UTC)
    base = {"text": "t", "received_at": now}
    slack = InboundItem(source="slack", channel="C1", sender="U1", external_id="C1:1.1", **base)
    email = InboundItem(source="email", channel="q", sender="a@b.c", external_id="m1", **base)
    jira = InboundItem(source="jira", channel="QA", sender="Ann", external_id="QA-7", **base)
    assert [reply_address(i) for i in (slack, email, jira)] == ["C1:1.1", "a@b.c", "QA-7"]


async def test_slack_uses_the_engagements_own_token(settings: ExecutionSettings) -> None:
    clients: list[FakeSlack] = []

    def factory(token: str) -> FakeSlack:
        clients.append(FakeSlack(token))
        return clients[-1]

    runners = DeliveryRunners(settings, ENV, slack=factory)
    result = await runners.slack_post(call("slack_post", "C1:1.1"), {})
    assert result.external_id == "1.2"
    assert clients[0].token == "xoxb-a"
    assert clients[0].posts == [{"channel": "C1", "text": "Approved.", "thread_ts": "1.1"}]
    # Engagement A may not post into engagement B's channel, even if asked to.
    with pytest.raises(ExternalToolError, match="not one of this engagement"):
        await runners.slack_post(call("slack_post", "C9:1.1"), {})


async def test_email_needs_a_send_token(settings: ExecutionSettings) -> None:
    sent: list[dict[str, Any]] = []

    class Service:
        def users(self) -> Service:
            return self

        def messages(self) -> Service:
            return self

        def send(self, userId: str, body: dict[str, Any]) -> Service:  # noqa: N803
            sent.append(body)
            return self

        def execute(self) -> dict[str, str]:
            return {"id": "m2"}

    runners = DeliveryRunners(settings, ENV, gmail=lambda info: Service())
    result = await runners.email_send(call("email_send", "a@b.c"), {})
    assert result.external_id == "m2"
    raw = base64.urlsafe_b64decode(sent[0]["raw"]).decode()
    assert "To: a@b.c" in raw and "Approved." in raw
    with pytest.raises(ExternalToolError, match="no GmailSourceConfig"):
        await runners.email_send(call("email_send", "a@b.c", workload=B), {})


async def test_jira_comment(settings: ExecutionSettings) -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(201, json={"id": "10"})

    def factory(config: Any, email: str, token: str) -> httpx.AsyncClient:
        assert (email, token) == ("me@example.com", "tok")
        return httpx.AsyncClient(base_url=config.base_url, transport=httpx.MockTransport(handler))

    runners = DeliveryRunners(settings, ENV, jira=factory)
    result = await runners.jira_comment(call("jira_comment", "QA-7"), {})
    assert result.external_id == "10"
    assert requests[0].url.path == "/rest/api/3/issue/QA-7/comment"
    with pytest.raises(ExternalToolError, match="valid issue key"):
        await runners.jira_comment(call("jira_comment", "../admin"), {})
