"""Quota contracts at the real SDK boundary, including durable replay inputs."""

import asyncio
import json
import logging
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
    raw.setLevel(logging.WARNING)
    raw.addHandler(logging.NullHandler())
    raw.propagate = False
    monkeypatch.setattr(
        "vestry.presentation.routers.agents.logger",
        structlog.wrap_logger(raw, processors=[_wrap_for_formatter]),
    )

    async def read(*_args, **_kwargs):
        # A retry executes the decoder again and creates a new exception object.
        raise ConnectionError("Same database unavailable")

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
            LoggingIntegration(event_level=logging.WARNING, sentry_logs_level=None),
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
    assert policy.suppressed_count == 999
    assert first[0]["exception"]["values"][-1]["type"] == "ConnectionError"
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


def test_repeated_decode_keeps_one_complete_replay_attachment(monkeypatch, tmp_path):
    import tests.test_sentry_failure_contracts as sdk
    from tests.test_sentry_reproduction import reproduction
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
    assert reproduction(sent)["inputs"]["payload"] == payload
    assert policy.suppressed_count == 9999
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
                inputs=payload,
            )
            value, hint = event_from_exception(exc)
            accepted.append(policy.accept(value, hint))
    assert accepted == [True, False, True]
    policy.close()


def test_failed_sdk_delivery_releases_claim(monkeypatch, tmp_path):
    from sentry_sdk.envelope import Envelope, Item, PayloadRef

    from vestry.infrastructure.sentry_event_policy import ReportingHttpTransport

    policy = SentryEventPolicy(tmp_path / "reports.sqlite3")
    monkeypatch.setattr("vestry.infrastructure.sentry_event_policy._policy", policy)
    options = sentry_sdk.Client(
        dsn="https://public@example.com/1", default_integrations=False
    ).options
    transport = ReportingHttpTransport(options)
    value = event()
    item = Item(payload=PayloadRef(json=value), headers={"type": "event"})
    assert policy.accept(value, {})
    assert not policy.accept(event(), {})
    transport.record_lost_event("network_error", item=item)
    assert policy.accept(event(), {})
    response = SimpleNamespace(status=429, headers={"Retry-After": "60"}, data=b"")
    transport._handle_response(response, Envelope(items=[item]))
    assert policy.accept(event(), {})
    transport.kill()
    policy.close()


def test_plain_log_messages_are_not_all_merged(tmp_path):
    policy = SentryEventPolicy(tmp_path / "reports.sqlite3")
    assert policy.accept({"logentry": {"message": "Database unavailable"}}, {})
    assert not policy.accept({"logentry": {"message": "Database unavailable"}}, {})
    assert policy.accept({"logentry": {"message": "Provider unavailable"}}, {})
    policy.close()
