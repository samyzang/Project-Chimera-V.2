"""Module 4 units with fakes: workspaces, interceptors, review gate, presence (no services)."""

from __future__ import annotations

import base64
import json
import random
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest

from chimera.core.enums import AIUsePolicy, DataClass, EmploymentType
from chimera.core.errors import DataPolicyError, ExternalToolError
from chimera.core.policy import EngagementPolicy
from chimera.execution_env import presence as presence_mod
from chimera.execution_env.interceptors import (
    GmailInterceptor,
    JiraInterceptor,
    SlackInterceptor,
    SlackSourceConfig,
    build_interceptor,
    load_source_configs,
)
from chimera.execution_env.interceptors.jira import adf_text
from chimera.execution_env.presence import (
    ActivityReport,
    ActivityStore,
    BusyBlock,
    GoogleFreeBusyCalendar,
    PresenceStatus,
    apply_disclosure_label,
    current_presence,
    derive_presence,
)
from chimera.execution_env.review_gate import (
    DraftFeatures,
    Route,
    choose_threshold,
    clopper_pearson_upper,
    decide,
    edit_similarity,
    fit_gate,
    fit_isotonic,
    is_material_edit,
    raw_score,
)
from chimera.execution_env.settings import ExecutionSettings
from chimera.execution_env.workspace import WORKLOAD_LABEL, WorkspaceManager

NOW = datetime(2026, 12, 9, 15, 0, tzinfo=UTC)


def policy(**kw: Any) -> EngagementPolicy:
    base: dict[str, Any] = {
        "workload_id": uuid.uuid4(),
        "employment_type": EmploymentType.CONTRACT,
        "ai_use_policy": AIUsePolicy.ALLOWED,
    }
    return EngagementPolicy(**{**base, **kw})


# --- workspaces -----------------------------------------------------------------


class FakeContainer:
    def __init__(self, cid: str, labels: dict[str, str], status: str = "running") -> None:
        self.id = cid
        self.labels = labels
        self.status = status
        self.started = False
        self.removed = False

    def start(self) -> None:
        self.started = True

    def remove(self, force: bool = False) -> None:
        self.removed = force


class FakeContainers:
    def __init__(self) -> None:
        self.items: list[FakeContainer] = []
        self.run_calls: list[dict[str, Any]] = []

    def list(self, all: bool, filters: dict[str, str]) -> list[FakeContainer]:
        key, _, value = filters["label"].partition("=")
        return [c for c in self.items if c.labels.get(key) == value]

    def run(self, **kwargs: Any) -> FakeContainer:
        self.run_calls.append(kwargs)
        container = FakeContainer(f"c{len(self.items)}", kwargs["labels"])
        self.items.append(container)
        return container


class FakeDocker:
    def __init__(self) -> None:
        self.containers = FakeContainers()


class FakeEgress:
    def __init__(self) -> None:
        self.calls: list[tuple[uuid.UUID, str, list[str]]] = []

    def apply(self, workload_id: uuid.UUID, container_id: str, allowlist: list[str]) -> None:
        self.calls.append((workload_id, container_id, allowlist))


def manager(tmp_path: Path, **settings: Any) -> tuple[WorkspaceManager, FakeDocker, FakeEgress]:
    docker, egress = FakeDocker(), FakeEgress()
    mgr = WorkspaceManager(
        docker,
        image="python:3.12-slim",
        root=tmp_path,
        settings=ExecutionSettings(**settings),
        egress_hook=egress,
    )
    return mgr, docker, egress


def test_standard_workspace_is_hardened_and_isolated(tmp_path: Path) -> None:
    mgr, docker, egress = manager(tmp_path)
    a, b = policy(), policy(data_class=DataClass.FCI)
    cid = mgr.ensure(a)
    mgr.ensure(b)
    kw_a, kw_b = docker.containers.run_calls
    assert kw_a["read_only"] is True
    assert kw_a["privileged"] is False
    assert kw_a["cap_drop"] == ["ALL"]
    assert "no-new-privileges:true" in kw_a["security_opt"]
    assert kw_a["mem_limit"] == "2g" and kw_a["nano_cpus"] == 1_000_000_000
    assert kw_a["network_mode"] == "none"
    assert kw_a["labels"][WORKLOAD_LABEL] == str(a.workload_id)
    assert kw_a["labels"]["chimera.tier"] == "A" == kw_b["labels"]["chimera.tier"]
    vols_a, vols_b = set(kw_a["volumes"]), set(kw_b["volumes"])
    assert vols_a.isdisjoint(vols_b)
    assert Path(next(iter(vols_a))) == tmp_path.resolve() / str(a.workload_id)
    assert (tmp_path / str(a.workload_id)).is_dir()
    assert egress.calls == []  # no network, nothing to allow
    # Idempotent: the existing container is reused.
    assert mgr.ensure(a) == cid
    assert len(docker.containers.run_calls) == 2
    assert mgr.remove(a.workload_id)
    assert not mgr.remove(uuid.uuid4())


def test_networked_workspace_gets_allowlist_hook(tmp_path: Path) -> None:
    mgr, docker, egress = manager(
        tmp_path, workspace_network="chimera-egress", workspace_egress_allowlist=["api.slack.com"]
    )
    p = policy()
    cid = mgr.ensure(p)
    assert docker.containers.run_calls[0]["network"] == "chimera-egress"
    assert egress.calls == [(p.workload_id, cid, ["api.slack.com"])]


def test_cui_refused_without_enclave(tmp_path: Path) -> None:
    mgr, docker, _ = manager(tmp_path)
    with pytest.raises(DataPolicyError, match="CUI enclave not configured"):
        mgr.ensure(policy(data_class=DataClass.CUI))
    assert docker.containers.run_calls == []


def test_cui_enclave_has_no_network(tmp_path: Path) -> None:
    mgr, docker, egress = manager(
        tmp_path,
        cui_enclave_enabled=True,
        enclave_runtime="runsc",
        workspace_network="chimera-egress",
    )
    mgr.ensure(policy(data_class=DataClass.CUI))
    kw = docker.containers.run_calls[0]
    assert kw["labels"]["chimera.tier"] == "B"
    assert kw["network_mode"] == "none" and "network" not in kw
    assert kw["runtime"] == "runsc"
    assert egress.calls == []


def test_stopped_workspace_is_restarted(tmp_path: Path) -> None:
    mgr, docker, _ = manager(tmp_path)
    p = policy()
    stopped = FakeContainer("old", {WORKLOAD_LABEL: str(p.workload_id)}, status="exited")
    docker.containers.items.append(stopped)
    assert mgr.ensure(p) == "old"
    assert stopped.started


# --- interceptors ---------------------------------------------------------------


class FakeSlack:
    def __init__(self, messages: list[dict[str, Any]]) -> None:
        self.messages = messages
        self.calls: list[dict[str, Any]] = []

    def conversations_history(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(kwargs)
        return {"ok": True, "messages": self.messages}


def test_slack_interceptor_normalises() -> None:
    client = FakeSlack(
        [
            {"ts": "1765290000.000100", "user": "U1", "text": "Can you review PR 12?"},
            {"ts": "1765290001.000100", "subtype": "channel_join", "user": "U2"},
        ]
    )
    since = datetime(2026, 12, 9, tzinfo=UTC)
    items = SlackInterceptor(client, ["C1"]).fetch(since=since, limit=10)
    assert len(items) == 1
    item = items[0]
    assert (item.source, item.channel, item.sender) == ("slack", "C1", "U1")
    assert item.external_id == "C1:1765290000.000100"
    assert item.received_at.tzinfo is not None
    assert client.calls[0]["oldest"] == f"{since.timestamp():.6f}"
    # Readers expose nothing that writes.
    assert not any(hasattr(SlackInterceptor, m) for m in ("send", "post", "reply", "delete"))


def test_slack_errors_are_external_tool_errors() -> None:
    class Broken:
        def conversations_history(self, **_: Any) -> dict[str, Any]:
            raise RuntimeError("boom")

    with pytest.raises(ExternalToolError, match="slack"):
        SlackInterceptor(Broken(), ["C1"]).fetch(since=None, limit=1)


class _Exec:
    def __init__(self, value: Any) -> None:
        self.value = value

    def execute(self) -> Any:
        return self.value


class FakeGmailMessages:
    def __init__(self, messages: dict[str, dict[str, Any]]) -> None:
        self.messages = messages
        self.queries: list[str] = []

    def list(self, userId: str, q: str, maxResults: int) -> _Exec:  # noqa: N803
        self.queries.append(q)
        return _Exec({"messages": [{"id": k} for k in self.messages]})

    def get(self, userId: str, id: str, format: str) -> _Exec:  # noqa: N803
        return _Exec(self.messages[id])


class FakeGmail:
    def __init__(self, messages: dict[str, dict[str, Any]]) -> None:
        self._messages = FakeGmailMessages(messages)

    def users(self) -> FakeGmail:
        return self

    def messages(self) -> FakeGmailMessages:
        return self._messages


def test_gmail_interceptor_reads_plain_text_body() -> None:
    body = base64.urlsafe_b64encode(b"Please send the report.").decode().rstrip("=")
    service = FakeGmail(
        {
            "m1": {
                "id": "m1",
                "internalDate": "1765290000000",
                "snippet": "Please send",
                "payload": {
                    "mimeType": "multipart/alternative",
                    "headers": [
                        {"name": "From", "value": "boss@acme.test"},
                        {"name": "Subject", "value": "Report"},
                    ],
                    "parts": [
                        {"mimeType": "text/html", "body": {"data": ""}},
                        {"mimeType": "text/plain", "body": {"data": body}},
                    ],
                },
            }
        }
    )
    items = GmailInterceptor(service, "in:inbox").fetch(since=NOW, limit=5)
    assert len(items) == 1
    assert items[0].sender == "boss@acme.test"
    assert items[0].text == "Subject: Report\n\nPlease send the report."
    assert items[0].external_id == "m1"
    assert service.messages().queries == [f"in:inbox after:{int(NOW.timestamp())}"]


def test_jira_interceptor_uses_get_search() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(
            200,
            json={
                "issues": [
                    {
                        "key": "QA-7",
                        "fields": {
                            "summary": "Flaky login test",
                            "description": {
                                "type": "doc",
                                "content": [
                                    {
                                        "type": "paragraph",
                                        "content": [{"type": "text", "text": "Fails on CI."}],
                                    }
                                ],
                            },
                            "reporter": {"displayName": "Dana"},
                            "updated": "2026-12-09T10:00:00.000+0000",
                            "project": {"key": "QA"},
                        },
                    }
                ]
            },
        )

    client = httpx.Client(
        base_url="https://acme.atlassian.test", transport=httpx.MockTransport(handler)
    )
    items = JiraInterceptor(client, "project = QA").fetch(since=None, limit=20)
    assert seen[0].method == "GET"
    assert seen[0].url.path == "/rest/api/3/search/jql"
    assert items[0].external_id == "QA-7"
    assert items[0].text == "QA-7: Flaky login test\n\nFails on CI."
    assert items[0].channel == "QA" and items[0].sender == "Dana"
    assert adf_text(None) == ""


def test_jira_http_error() -> None:
    client = httpx.Client(
        base_url="https://x.test", transport=httpx.MockTransport(lambda _: httpx.Response(500))
    )
    with pytest.raises(ExternalToolError, match="jira"):
        JiraInterceptor(client, "x").fetch(since=None, limit=1)


def test_source_configs_name_env_vars_only(tmp_path: Path) -> None:
    wid = uuid.uuid4()
    path = tmp_path / "interceptors.json"
    path.write_text(
        json.dumps({str(wid): [{"source": "slack", "channels": ["C1"], "token_env": "ACME_SLACK"}]})
    )
    configs = load_source_configs(path)
    assert isinstance(configs[wid][0], SlackSourceConfig)
    assert load_source_configs(tmp_path / "missing.json") == {}
    path.write_text(
        json.dumps({str(wid): [{"source": "slack", "channels": ["C1"], "token_env": "xoxb-123"}]})
    )
    with pytest.raises(ValueError, match="token_env"):
        load_source_configs(path)
    with pytest.raises(ExternalToolError, match="ACME_SLACK"):
        build_interceptor(SlackSourceConfig(channels=["C1"], token_env="ACME_SLACK"), env={})
    built = build_interceptor(
        SlackSourceConfig(channels=["C1"], token_env="ACME_SLACK"), env={"ACME_SLACK": "t"}
    )
    assert built.source == "slack"


# --- review gate ----------------------------------------------------------------


def test_clopper_pearson_upper_bound() -> None:
    # Zero errors in n: upper bound is 1 - delta**(1/n).
    assert clopper_pearson_upper(0, 45, 0.1) == pytest.approx(1 - 0.1 ** (1 / 45), abs=1e-6)
    assert clopper_pearson_upper(0, 0, 0.1) == 1.0
    assert clopper_pearson_upper(5, 5, 0.1) == 1.0
    assert 0.1 < clopper_pearson_upper(10, 100, 0.1) < 0.2


def test_isotonic_is_monotone() -> None:
    cal = fit_isotonic([0.1, 0.2, 0.3, 0.4, 0.5], [True, False, False, True, True])
    preds = [cal.predict(x) for x in (0.0, 0.1, 0.25, 0.35, 0.5, 0.9)]
    assert preds == sorted(preds)
    assert preds[-1] == 1.0


def test_threshold_controls_error_rate() -> None:
    # 200 high scores all good, 200 low scores mostly bad.
    scores = [0.9 + i / 10_000 for i in range(200)] + [0.3 + i / 10_000 for i in range(200)]
    labels = [True] * 200 + [i % 4 == 0 for i in range(200)]
    threshold, bound = choose_threshold(scores, labels, target_error=0.05, delta=0.1)
    assert threshold is not None and bound is not None
    assert 0.32 < threshold <= 0.9
    assert bound <= 0.05
    # Too few labels, or wrong best items: nothing is certified.
    assert choose_threshold([0.9] * 20, [True] * 20, target_error=0.05, delta=0.1) == (None, None)
    assert choose_threshold([0.9, 0.8], [False, True], target_error=0.05, delta=0.1) == (
        None,
        None,
    )


def test_gate_flags_everything_until_enough_labels() -> None:
    settings = ExecutionSettings(review_min_labels=50)
    model = fit_gate("slack_message", [0.99] * 49, [True] * 49, settings)
    decision = decide(model, DraftFeatures(self_confidence=0.99), settings)
    assert decision.route is Route.NEEDS_HUMAN
    assert "49/50" in decision.reason


def test_gate_routes_ready_and_keeps_audit_sample() -> None:
    settings = ExecutionSettings(review_min_labels=50, review_audit_rate=0.0)
    scores = [0.95] * 150 + [0.4] * 100
    labels = [True] * 150 + [False] * 100
    model = fit_gate("t", scores, labels, settings)
    ready = decide(model, DraftFeatures(self_confidence=0.96), settings)
    assert ready.route is Route.READY_FOR_REVIEW
    assert "human approval still required" in ready.reason
    assert ready.calibrated == 1.0
    low = decide(model, DraftFeatures(self_confidence=0.42), settings)
    assert low.route is Route.NEEDS_HUMAN

    audit_all = settings.model_copy(update={"review_audit_rate": 1.0})
    audited = decide(model, DraftFeatures(self_confidence=0.96), audit_all, random.Random(1))
    assert audited.route is Route.NEEDS_HUMAN and audited.audit


def test_raw_score_combines_signals() -> None:
    f = DraftFeatures(self_confidence=0.9, sample_agreement=0.5, verifier_score=0.7)
    assert raw_score(f, 0.0) == pytest.approx(0.7)
    with_precedent = f.model_copy(update={"memory_precedent": True})
    assert raw_score(with_precedent, 0.1) == pytest.approx(0.73)


def test_material_edit() -> None:
    draft = "Thanks, I will send the report by Friday."
    assert edit_similarity(draft, "  thanks, I will send the report by friday. ") == 1.0
    assert not is_material_edit(draft, "Thanks, I'll send the report by Friday.", 0.9)
    assert is_material_edit(draft, "No. The report is cancelled.", 0.9)


# --- presence and disclosure ----------------------------------------------------


def test_presence_comes_only_from_calendar_and_real_activity() -> None:
    s = ExecutionSettings(presence_idle_minutes=10)
    block = BusyBlock(NOW - timedelta(minutes=5), NOW + timedelta(minutes=25))
    assert derive_presence(now=NOW, busy=[block], last_activity=NOW, settings=s).status is (
        PresenceStatus.BUSY
    )
    active = derive_presence(now=NOW, busy=[], last_activity=NOW - timedelta(minutes=3), settings=s)
    assert active.status is PresenceStatus.ACTIVE
    stale = derive_presence(now=NOW, busy=[], last_activity=NOW - timedelta(hours=1), settings=s)
    assert stale.status is PresenceStatus.AWAY
    assert derive_presence(now=NOW, busy=[], last_activity=None, settings=s).status is (
        PresenceStatus.AWAY
    )


def test_activity_store_rejects_fabricated_timestamps() -> None:
    store = ActivityStore(ExecutionSettings(presence_max_clock_skew_s=60))
    with pytest.raises(ValueError, match="future"):
        store.record(ActivityReport(NOW + timedelta(hours=1), "desktop"), now=NOW)
    with pytest.raises(ValueError, match="timezone"):
        store.record(ActivityReport(datetime(2026, 12, 9, 15), "desktop"), now=NOW)
    store.record(ActivityReport(NOW - timedelta(minutes=1), "desktop"), now=NOW)
    store.record(ActivityReport(NOW - timedelta(minutes=30), "desktop"), now=NOW)
    assert store.last_activity == NOW - timedelta(minutes=1)


def test_no_presence_faking_api() -> None:
    names = {n.lower() for n in dir(presence_mod)} | {n.lower() for n in dir(ActivityStore)}
    for forbidden in ("heartbeat", "simulate", "keepalive", "jiggle", "set_active", "fake"):
        assert not any(forbidden in n for n in names)


def test_google_freebusy_calendar() -> None:
    class FreeBusy:
        def __init__(self) -> None:
            self.body: dict[str, Any] = {}

        def freebusy(self) -> FreeBusy:
            return self

        def query(self, body: dict[str, Any]) -> _Exec:
            self.body = body
            return _Exec(
                {
                    "calendars": {
                        "primary": {
                            "busy": [
                                {"start": "2026-12-09T14:30:00Z", "end": "2026-12-09T15:30:00Z"}
                            ]
                        }
                    }
                }
            )

    service = FreeBusy()
    cal = GoogleFreeBusyCalendar(service)
    p = current_presence(cal, ActivityStore(ExecutionSettings()), ExecutionSettings(), now=NOW)
    assert p.status is PresenceStatus.BUSY
    assert service.body["items"] == [{"id": "primary"}]


def test_disclosure_label_when_required() -> None:
    s = ExecutionSettings(ai_disclosure_label="[AI-assisted]")
    required = policy(disclosure_required=True)
    labelled = apply_disclosure_label("Done, merged.", required, s)
    assert labelled == "Done, merged.\n\n[AI-assisted]"
    assert apply_disclosure_label(labelled, required, s) == labelled
    assert apply_disclosure_label("Done.", policy(), s) == "Done."
    always = s.model_copy(update={"ai_disclosure_always": True})
    assert apply_disclosure_label("Done.", policy(), always).endswith("[AI-assisted]")


def test_interceptor_example_config_parses() -> None:
    from chimera.core.config import PROJECT_ROOT
    from chimera.execution_env.interceptors.base import load_source_configs

    configs = load_source_configs(PROJECT_ROOT / "config" / "interceptors.example.json")
    assert [c.source for c in next(iter(configs.values()))] == ["slack", "email", "jira"]
