"""Quota contracts at the real SDK boundary, including durable replay inputs."""

import asyncio
import json
import logging
import sqlite3
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
import sentry_sdk
import structlog
from sentry_sdk.integrations.dedupe import DedupeIntegration
from sentry_sdk.integrations.logging import LoggingIntegration
from sentry_sdk.transport import Transport

from vestry.application.services.session_history import RuntimeSessionHistoryBackend
from vestry.infrastructure.sentry_event_policy import SentryEventPolicy, before_send
from vestry.logging import _wrap_for_formatter
from vestry.presentation.routers.agents import _bootstrap_ws_send_loop
from vestry.runtime.chat_turn_control import ChatReplaySnapshot


@pytest.mark.asyncio
async def test_repeated_bootstrap_reports_one_original_failure(monkeypatch, tmp_path):
    policy = SentryEventPolicy(tmp_path / "reports.sqlite3")
    monkeypatch.setattr("vestry.infrastructure.sentry_event_policy._policy", policy)
    counts = {"events": 0, "logs": 0}
    first = []

    class CountingTransport(Transport):
        def capture_envelope(self, envelope):
            counts["events"] += sum(
                item.headers["type"] == "event" for item in envelope.items
            )
            counts["logs"] += sum(
                len(item.payload.json["items"])
                for item in envelope.items
                if item.headers["type"] == "log"
            )
            if not first:
                first.extend(
                    item.payload.json
                    for item in envelope.items
                    if item.headers["type"] == "event"
                )

    monkeypatch.setattr(
        "vestry.infrastructure.telemetry_consent.crash_reports_enabled", lambda: True
    )
    raw = logging.getLogger("audit.bootstrap")
    raw.setLevel(logging.ERROR)
    raw.addHandler(logging.NullHandler())
    raw.propagate = False
    monkeypatch.setattr(
        "vestry.presentation.routers.agents.logger",
        structlog.wrap_logger(raw, processors=[_wrap_for_formatter]),
    )

    async def read(*_args, **_kwargs):
        # A retry executes the decoder again and creates a new exception object.
        raise ValueError("Invalid persisted turn")

    async def pages(**_kwargs):
        for page in ():
            yield page

    history = RuntimeSessionHistoryBackend(SimpleNamespace(retrieve_turn_sidecars=read))
    actor = SimpleNamespace(
        replay_snapshot=AsyncMock(
            return_value=ChatReplaySnapshot(
                through_sequence=0, visible_turn_ids=("run-1",), active_turn_id=None
            )
        ),
        fetch_replay_pages=pages,
    )
    with sentry_sdk.init(
        dsn="https://public@example.com/1",
        transport=CountingTransport,
        default_integrations=False,
        integrations=[
            DedupeIntegration(),
            LoggingIntegration(event_level=logging.ERROR, sentry_logs_level=None),
        ],
        before_send=before_send,
        enable_logs=True,
        sample_rate=1.0,
        include_local_variables=False,
    ):
        for attempt in range(1000):
            await _bootstrap_ws_send_loop(
                SimpleNamespace(send_json=AsyncMock(), close=AsyncMock()),
                actor,
                None,
                session_id="same-session",
                analysis_service=history,
                actor="audit-user",
                after_seq=0,
                subscribe_request_id=f"subscription-{attempt}",
                ready=asyncio.Event(),
            )
        sentry_sdk.flush()
    assert counts["events"] == 1
    assert counts["logs"] == 0
    assert first[0]["exception"]["values"][-1]["type"] == "ValueError"
    assert first[0]["tags"]["session_id"] == "same-session"
    assert first[0]["tags"]["request_id"] == "subscription-0"
    print(
        json.dumps(
            {
                "scenario": "same_bootstrap_failure",
                "attempts": 1000,
                **counts,
                "desired_events": 1,
            }
        )
    )
    policy.close()


def test_repeated_decode_keeps_one_technical_sample(monkeypatch, tmp_path):
    import tests.test_sentry_failure_contracts as sdk
    from tests.test_sentry_record_privacy import failure_metadata
    from vestry.attribution.history import read_persisted_run_snapshot

    policy = SentryEventPolicy(tmp_path / "reports.sqlite3")
    monkeypatch.setattr("vestry.infrastructure.sentry_event_policy._policy", policy)
    monkeypatch.setattr(sdk, "enrich_sentry_event", before_send)
    payload = {
        "schema_version": 999,
        "session_id": "same-session",
        "run_id": "run-1",
        "raw_input": "evidence" * 10000 + "END_CANARY",
    }
    with sdk.envelopes(monkeypatch) as sent:
        for _ in range(10000):
            try:
                read_persisted_run_snapshot(payload)
            except Exception as exc:
                sentry_sdk.capture_exception(exc)
    assert len(sdk.events(sent)) == 1
    assert failure_metadata(sent)["schema_version"] == 999
    policy.close()


def event(message="A", release="v1"):
    return {
        "event_id": "first-event",
        "release": release,
        "message": message,
        "tags": {"session_id": "session-1", "error_code": "bootstrap"},
    }


def test_alternating_failures_persistence_release_and_recovery(tmp_path):
    path = tmp_path / "reports.sqlite3"
    first = SentryEventPolicy(path)
    second = SentryEventPolicy(path)
    for n in range(10000):
        policy = first if n % 2 else second
        assert policy.accept(event("A" if n % 2 else "B"), {}) is (n < 2)
    first.close()
    first = SentryEventPolicy(path)
    assert not first.accept(event("A"), {})
    assert first.accept(event("A", "v2"), {})
    first.recovered("bootstrap", "another-session")
    assert not second.accept(event("A"), {})
    first.recovered("bootstrap", "session-1")
    assert second.accept(event("A"), {})
    first.close()
    second.close()


def test_bootstrap_outages_are_independent_per_session_and_recovery(tmp_path):
    path = tmp_path / "reports.sqlite3"
    first = SentryEventPolicy(path)
    second = SentryEventPolicy(path)

    def bootstrap(session_id):
        value = event("Database unavailable")
        value["tags"] = {
            "session_id": session_id,
            "error_code": "ws_session_bootstrap_failed",
        }
        return value

    try:
        assert first.accept(bootstrap("session-a"), {})
        assert second.accept(bootstrap("session-b"), {})
        assert not first.accept(bootstrap("session-b"), {})
        second.recovered("ws_session_bootstrap_failed", "session-a")
        assert not first.accept(bootstrap("session-b"), {})
        assert first.accept(bootstrap("session-a"), {})
    finally:
        first.close()
        second.close()


def _claim_in_process(path):
    policy = SentryEventPolicy(path)
    result = policy.accept(event("shared failure"), {})
    policy.close()
    return result


def test_multiple_processes_share_one_atomic_claim(tmp_path):
    from concurrent.futures import ProcessPoolExecutor

    path = tmp_path / "reports.sqlite3"
    with ProcessPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(_claim_in_process, [path] * 16))
    assert sum(results) == 1
    # Its owner exited before its SDK worker could send the sample.
    restarted = SentryEventPolicy(path)
    assert restarted.accept(event("shared failure"), {})
    restarted.delivered("first-event")
    restarted.close()
    with ProcessPoolExecutor(max_workers=1) as pool:
        assert not pool.submit(_claim_in_process, path).result()


def test_distinct_validation_paths_stacks_and_schema_are_not_merged(tmp_path):
    from pydantic import BaseModel, ValidationError
    from sentry_sdk.utils import event_from_exception

    from vestry.infrastructure.failure_diagnostics import annotate_failure

    class Input(BaseModel):
        name: str
        count: int

    policy = SentryEventPolicy(tmp_path / "reports.sqlite3")
    accepted = []
    for index, payload in enumerate(
        [
            {"name": 1, "count": 2},
            {"name": 9, "count": 2},
            {"name": "valid", "count": "invalid"},
        ]
    ):
        try:
            Input.model_validate(payload)
        except ValidationError as exc:
            annotate_failure(
                exc,
                operation="decode",
                identity={"session_id": f"session-{index}"},
            )
            value, hint = event_from_exception(exc)
            accepted.append(policy.accept(value, hint))
    assert accepted == [True, False, True]
    policy.close()


@pytest.fixture
def sdk_relay(monkeypatch, tmp_path):
    from sentry_sdk.envelope import Envelope

    from vestry.infrastructure.sentry_event_policy import ReportingHttpTransport

    preferences = tmp_path / "preferences.json"

    def consent(crashes, analytics):
        preferences.write_text(
            json.dumps(
                {
                    "consentGranted": True,
                    "crashReports": crashes,
                    "productAnalytics": analytics,
                }
            )
        )

    monkeypatch.setenv("VESTRY_RUNTIME_MODE", "local_app")
    monkeypatch.setenv("VESTRY_TELEMETRY_PREFERENCES_FILE", str(preferences))
    monkeypatch.setattr("vestry.infrastructure.sentry_event_policy._policy", None)
    consent(True, False)
    relay = SimpleNamespace(status=200, posts=[], consent=consent)

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = self.rfile.read(int(self.headers["Content-Length"]))
            relay.posts.append(Envelope.deserialize(body))
            if relay.status is None:
                self.close_connection = True
                return
            self.send_response(relay.status)
            if relay.status == 429:
                self.send_header("X-Sentry-Rate-Limits", "60:error")
            self.end_headers()

        def log_message(self, *args):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = threading.Thread(target=server.serve_forever)
        thread.start()
        client = sentry_sdk.Client(
            dsn=f"http://public@127.0.0.1:{server.server_port}/1",
            transport=ReportingHttpTransport,
            http_proxy="",
            default_integrations=False,
            transport_queue_size=1,
            before_send=before_send,
            send_client_reports=False,
            _experiments={"transport_compression_level": 0},
        )
        try:
            yield client, relay
        finally:
            client.close()
            server.shutdown()
            thread.join()


@pytest.mark.parametrize("status", [None, 413, 500, 429])
def test_sdk_http_transport_retries_unacknowledged_samples(sdk_relay, status):
    from sentry_sdk.attachments import Attachment

    client, relay = sdk_relay

    def capture():
        return client.capture_event(
            {"message": "terminal failure"},
            hint={
                "attachments": [Attachment(bytes=b"evidence", filename="evidence.txt")]
            },
        )

    relay.status = status
    assert capture()
    client.flush()
    assert relay.posts
    if status == 429:
        count = len(relay.posts)
        assert capture()
        client.flush()
        assert len(relay.posts) == count  # No orphaned attachment during error backoff.
        client.transport._disabled_until.clear()
    relay.status = 200
    assert capture()
    client.flush()
    assert [item.type for item in relay.posts[-1].items] == ["event"]
    assert capture() is None


def test_queued_consent_and_queue_overflow_release_only_unsent_samples(sdk_relay):
    from sentry_sdk.envelope import Envelope, Item, PayloadRef

    client, relay = sdk_relay
    waiting = threading.Event()
    resume = threading.Event()

    def pause_worker():
        waiting.set()
        resume.wait(timeout=10)

    assert client.transport._worker.submit(pause_worker)
    assert waiting.wait(timeout=5)
    try:
        assert client.capture_event({"message": "queued"})
        assert client.capture_event({"message": "overflow"})
        relay.consent(False, True)
    finally:
        resume.set()
    client.flush()
    assert not relay.posts
    assert client.capture_event({"message": "queued"}) is None
    client.transport.options["send_client_reports"] = True
    client.transport.record_lost_event("queue_overflow", data_category="error")
    client.transport._last_client_report_sent = 0
    metrics = Envelope(
        items=[
            Item(type="trace_metric", payload=PayloadRef(json={"items": []})),
            Item(type="log", payload=PayloadRef(json={"items": []})),
        ]
    )
    client.transport.capture_envelope(metrics)
    client.flush()
    assert [item.type for item in relay.posts[0].items] == ["trace_metric"]
    relay.consent(True, False)
    for message in ["queued", "overflow"]:
        assert client.capture_event({"message": message})
        client.flush()
        assert client.capture_event({"message": message}) is None


def test_third_party_errors_method_is_never_invoked_by_sdk_policy(
    monkeypatch, tmp_path
):
    import tests.test_sentry_failure_contracts as sdk

    class ProviderFailure(RuntimeError):
        def errors(self):
            raise AssertionError("Unrelated provider API")

    policy = SentryEventPolicy(tmp_path / "reports.sqlite3")
    monkeypatch.setattr("vestry.infrastructure.sentry_event_policy._policy", policy)
    monkeypatch.setattr(sdk, "enrich_sentry_event", before_send)
    with sdk.envelopes(monkeypatch) as sent:
        for _ in range(2):
            try:
                raise ProviderFailure("Invalid provider response")
            except ProviderFailure as exc:
                sentry_sdk.capture_exception(exc)
    [sample] = sdk.events(sent)
    original = sample["exception"]["values"][-1]
    assert original["type"] == ProviderFailure.__qualname__
    assert original["type"].endswith("ProviderFailure")
    assert "Invalid provider response" not in original["value"]
    assert original["stacktrace"]["frames"]
    policy.close()


def test_plain_log_messages_are_not_all_merged(tmp_path):
    policy = SentryEventPolicy(tmp_path / "reports.sqlite3")
    assert policy.accept({"logentry": {"message": "Database unavailable"}}, {})
    assert not policy.accept({"logentry": {"message": "Database unavailable"}}, {})
    assert policy.accept({"logentry": {"message": "Provider unavailable"}}, {})
    assert policy.accept({"logentry": {"message": "Rejected request_id=alpha"}}, {})
    assert not policy.accept({"logentry": {"message": "Rejected request_id=beta"}}, {})
    policy.close()


def test_real_sdk_collapses_rotating_references_and_keeps_original_sample(
    monkeypatch, tmp_path
):
    import tests.test_sentry_failure_contracts as sdk

    policy = SentryEventPolicy(tmp_path / "reports.sqlite3")
    monkeypatch.setattr("vestry.infrastructure.sentry_event_policy._policy", policy)
    monkeypatch.setattr(sdk, "enrich_sentry_event", before_send)

    def lookup(message):
        raise KeyError(message)

    with sdk.envelopes(monkeypatch) as sent:
        for message in [
            *(f"Unknown tool result reference 'tr_{i}'" for i in range(100)),
            "Missing contract field 'amount'",
        ]:
            try:
                lookup(message)
            except KeyError as exc:
                sentry_sdk.capture_exception(exc)
    samples = sdk.events(sent)
    assert len(samples) == 2
    assert "tr_0" not in samples[0]["exception"]["values"][-1]["value"]
    policy.close()


def test_only_exception_free_structured_tool_failures_get_a_server_group(monkeypatch):
    from vestry.desktop.sentry import enrich_sentry_event

    monkeypatch.setattr(
        "vestry.infrastructure.telemetry_consent.crash_reports_enabled", lambda: True
    )

    def project(tool, code, call_id="one", event="tool_invocation_completed", **extra):
        payload = {
            "message": "private detail",
            "fingerprint": ["private detail"],
            **extra,
        }
        hint = {
            "log_record": SimpleNamespace(
                msg={
                    "event": event,
                    "tool_name": tool,
                    "error_code": code,
                    "call_id": call_id,
                }
            )
        }
        result = enrich_sentry_event(payload, hint)
        assert "private detail" not in json.dumps(result)
        return result.get("fingerprint")

    group = project("Read", "rate_limited")
    assert group and group == project("Read", "rate_limited", "two")
    assert (
        len(
            {
                tuple(group),
                tuple(project("Write", "rate_limited")),
                tuple(project("Read", "internal_error")),
            }
        )
        == 3
    )
    assert project("Read", "rate_limited", event="other_event") is None
    assert project("Read", "private detail") is None
    assert (
        project("Read", "rate_limited", exception={"values": [{"type": "OSError"}]})
        is None
    )


def test_shared_http_call_site_separates_status_codes_and_operations(tmp_path):
    import httpx
    from sentry_sdk.utils import event_from_exception

    def rejected(tool, status, identifier):
        request = httpx.Request("GET", f"https://example.invalid/private/{identifier}")
        response = httpx.Response(status, request=request)
        try:
            response.raise_for_status()
        except httpx.HTTPStatusError as exc:
            value, hint = event_from_exception(exc)
            hint["log_record"] = SimpleNamespace(
                msg={
                    "event": "tool_invocation_completed",
                    "tool_name": tool,
                    "stage": "execution",
                    "request_id": identifier,
                }
            )
            return policy.accept(value, hint)

    policy = SentryEventPolicy(tmp_path / "reports.sqlite3")
    results = [
        rejected("Read", status, f"dynamic-{i}")
        for i, status in enumerate([401, 401, 503])
    ]
    assert results == [True, False, True]
    assert rejected("Write", 401, "other")
    policy.close()


def test_annotated_failures_retain_distinct_reasons_at_one_call_site(tmp_path):
    from sentry_sdk.utils import event_from_exception

    from vestry.infrastructure.failure_diagnostics import annotate_failure

    policy = SentryEventPolicy(tmp_path / "reports.sqlite3")
    outcomes = []
    for reason in ["Unknown tr_1", "Unknown tr_2", "Invalid currency"]:
        try:
            raise ValueError(reason)
        except ValueError as exc:
            annotate_failure(exc, operation="decode", identity={})
            payload, hint = event_from_exception(exc)
            outcomes.append(policy.accept(payload, hint))
    assert outcomes == [True, False, True]
    policy.close()


def test_legacy_hashes_expire_once_and_outage_can_recover_after_restart(
    monkeypatch, tmp_path
):
    import vestry.infrastructure.sentry_event_policy as diagnostics

    path = tmp_path / "sentry-reported.sqlite3"
    with sqlite3.connect(path) as old:
        old.execute(
            "CREATE TABLE reports (signature TEXT PRIMARY KEY, family TEXT, "
            "scope TEXT, event_id TEXT)"
        )
        old.execute(
            "INSERT INTO reports VALUES ('opaque-v1', 'exception', '', 'old-id')"
        )
    first = SentryEventPolicy(path)
    sample = event()
    sample["tags"]["error_code"] = "ws_session_bootstrap_failed"
    assert first.accept(sample, {})
    first.close()
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT count(*) FROM reports").fetchone() == (1,)
    restarted = SentryEventPolicy(path)
    assert not restarted.accept(sample, {})
    restarted.close()

    monkeypatch.setenv(
        "VESTRY_TELEMETRY_PREFERENCES_FILE", str(tmp_path / "prefs.json")
    )
    monkeypatch.setattr(diagnostics, "_policy", None)
    diagnostics.recovered("ws_session_bootstrap_failed", "session-1")
    assert diagnostics._policy.accept(sample, {})
    diagnostics._policy.close()
