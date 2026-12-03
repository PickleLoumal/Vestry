"""Offline real-SDK diagnostics, exception chains, and credential counterexamples."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest
from sentry_sdk.utils import event_from_exception

from vestry.desktop.sentry import enrich_sentry_event
from vestry.infrastructure.clients.qwen_responses import QwenResponsesClient

BULK_CONTENT = "BULK_" + "CONTENT_CANARY"
ATTACHMENT_CONTENT = b"PRIVATE_" + b"FILE"


@pytest.fixture(autouse=True)
def allow_crash_reports(monkeypatch):
    monkeypatch.setattr(
        "vestry.infrastructure.telemetry_consent.crash_reports_enabled", lambda: True
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.parametrize("status", [400, 401, 403, 404, 429, 500, 503])
async def test_provider_failure_keeps_original_cause_and_status_without_response_body(
    stream, status
):
    async def handler(_request):
        return httpx.Response(
            status,
            json={
                "error": {
                    "code": "quota_exceeded",
                    "message": "Model quota exhausted",
                    "api_key": "CREDENTIAL",
                }
            },
            headers={"x-request-id": "provider-request-1"},
        )

    client = QwenResponsesClient(api_key="test-key", base_url="https://example.com/v1")
    client._http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    try:
        try:
            result = await client.create(
                model="Qwen3.6-27B",
                input=[{"role": "user", "content": BULK_CONTENT}],
                stream=stream,
            )
            if stream:
                _ = [item async for item in result]
        except Exception as cause:
            raise RuntimeError("Transaction suggestions could not be loaded") from cause
    except RuntimeError as exc:
        event, hint = event_from_exception(exc)
    finally:
        await client.close()
    result = enrich_sentry_event(event, hint)
    assert result["tags"]["http_status"] == status
    assert result["tags"]["provider"] == "qwen"
    assert result["exception"]["values"][-1]["type"] == "RuntimeError"
    assert result["exception"]["values"][0]["stacktrace"]["frames"]
    serialized = json.dumps(result)
    assert "quota_exceeded" not in serialized and "CREDENTIAL" not in serialized
    assert BULK_CONTENT not in serialized


def test_python_stack_and_log_location_omit_user_directories():
    from types import SimpleNamespace

    path = "/Users/PRIVATE/workspace/vestry/worker.py"
    frame = {"filename": path, "module": "vestry.worker", "lineno": 18}
    payload = enrich_sentry_event(
        {
            "exception": {
                "values": [{"type": "OSError", "stacktrace": {"frames": [frame]}}]
            }
        },
        {
            "log_record": SimpleNamespace(
                msg={"event": "worker_failed", "code.file.path": path}
            )
        },
    )
    assert payload["exception"]["values"][0]["stacktrace"]["frames"] == [
        {"filename": "worker.py", "module": "vestry.worker", "lineno": 18}
    ]
    assert payload["contexts"]["log"]["code.file.path"] == "worker.py"
    assert "PRIVATE" not in json.dumps(payload)


def test_fixture_excludes_business_fields_and_credentials():
    fixture = json.loads(
        Path("benchmarks/sentry_diagnostics/detail_fixture.json").read_text()
    )
    result = enrich_sentry_event(fixture["event"], {})
    serialized = json.dumps(result)
    assert "headers" not in result["request"]
    assert "BULK_CONTENT_CANARY" not in serialized
    assert not any(
        value in serialized
        for value in ("COOKIE_CREDENTIAL", "PASSWORD_CREDENTIAL", "NESTED_CREDENTIAL")
    )


@pytest.mark.parametrize(
    "text,secret",
    [
        ("Authorization: Bearer ABC_CREDENTIAL", "ABC_CREDENTIAL"),
        ('api_key="KEY WITH SPACES"', "KEY WITH SPACES"),
        ("https://alice:DB_PASSWORD@example.com/db", "DB_PASSWORD"),
        ("Bearer eyJheader.payload.signature", "eyJheader.payload.signature"),
        ("token=QUERY_SECRET&attempt=2", "QUERY_SECRET"),
    ],
)
def test_arbitrary_exception_text_stays_local(text, secret):
    event, hint = event_from_exception(RuntimeError(text))
    result = enrich_sentry_event(event, hint)
    assert secret not in json.dumps(result)


def test_consent_is_checked_at_send_time(monkeypatch):
    monkeypatch.setattr(
        "vestry.infrastructure.telemetry_consent.crash_reports_enabled", lambda: False
    )
    assert enrich_sentry_event({"message": "diagnostic"}, {}) is None


def test_live_sdk_envelope_preserves_stack_without_scope_attachments():
    from sentry_sdk import Client
    from sentry_sdk.attachments import Attachment
    from sentry_sdk.transport import Transport

    envelopes = []

    class MemoryTransport(Transport):
        def capture_envelope(self, envelope):
            envelopes.append(envelope)

    try:
        raise ValueError("Missing field liquidity_flag; api_key=sk-secret-value")
    except ValueError as exc:
        event, hint = event_from_exception(exc)
    event["user"] = {"id": "account-a", "username": "Alice"}
    event["contexts"] = {"operation": {"run_id": "run-1"}}
    hint["attachments"] = [Attachment(bytes=ATTACHMENT_CONTENT, filename="private.csv")]
    client = Client(
        dsn="https://public@example.com/1",
        transport=MemoryTransport,
        default_integrations=False,
        before_send=enrich_sentry_event,
        include_local_variables=False,
        send_client_reports=False,
    )
    try:
        assert client.capture_event(event, hint=hint)
        payload = envelopes[0].get_event()
        assert [item.type for item in envelopes[0].items] == ["event"]
        assert payload["user"]["username"] == "Alice"
        assert payload["contexts"]["operation"]["run_id"] == "run-1"
        assert payload["exception"]["values"][0]["stacktrace"]["frames"]
        assert "sk-secret-value" not in json.dumps(payload)
    finally:
        client.close()


def test_structlog_exception_reaches_sdk_as_exception_not_only_a_string():
    import logging

    import sentry_sdk
    import structlog
    from sentry_sdk.integrations.logging import LoggingIntegration
    from sentry_sdk.transport import Transport

    from vestry.logging import _wrap_for_formatter

    envelopes = []

    class MemoryTransport(Transport):
        def capture_envelope(self, envelope):
            envelopes.append(envelope)

    # Same terminal processor as configure_logging, without altering app logging.
    logger = structlog.wrap_logger(
        logging.getLogger("diagnostic-test"), processors=[_wrap_for_formatter]
    )
    with sentry_sdk.init(
        dsn="https://public@example.com/1",
        transport=MemoryTransport,
        default_integrations=False,
        integrations=[LoggingIntegration()],
        before_send=enrich_sentry_event,
        include_local_variables=False,
        send_client_reports=False,
    ):
        try:
            try:
                raise ValueError("Inner diagnostic cause")
            except ValueError as cause:
                raise RuntimeError("Outer operation failure") from cause
        except RuntimeError:
            logger.exception(
                "vestry_loop_failed",
                run_id="run-42",
                stage="verification",
                duration_ms=123,
            )
        sentry_sdk.flush()
    payload = envelopes[0].get_event()
    assert [entry["type"] for entry in payload["exception"]["values"]] == [
        "ValueError",
        "RuntimeError",
    ]
    assert payload["tags"]["run_id"] == "run-42"
    assert payload["tags"]["stage"] == "verification"
    assert payload["contexts"]["log"]["event"] == "vestry_loop_failed"
    assert payload["contexts"]["log"]["duration_ms"] == 123
    assert "duration_ms" not in payload["tags"]
    assert payload["exception"]["values"][0]["stacktrace"]["frames"]


@pytest.mark.parametrize(
    "variant,expected_attempts,expected_events",
    [
        ("warning_without_dedupe", 101, 101),
        ("warning_with_dedupe", 101, 2),
        ("production", 1, 1),
    ],
)
def test_warning_threshold_ablation_preserves_terminal_diagnostics(
    variant, expected_attempts, expected_events, monkeypatch, tmp_path
):
    import logging

    import sentry_sdk
    import structlog
    from sentry_sdk.integrations.logging import LoggingIntegration
    from sentry_sdk.transport import Transport

    from vestry.desktop.serve import _init_sentry
    from vestry.infrastructure.sentry_event_policy import SentryEventPolicy
    from vestry.logging import _wrap_for_formatter

    options = {}
    monkeypatch.setenv("SENTRY_DSN", "https://public@example.invalid/1")
    with monkeypatch.context() as setup:
        setup.setattr(sentry_sdk, "is_initialized", lambda: False)
        setup.setattr(sentry_sdk, "init", lambda **kwargs: options.update(kwargs))
        _init_sentry()
    # Exercise the configured logging integration and SDK hooks offline. Other
    # process-global integrations are unrelated to this logging experiment.
    policy = SentryEventPolicy(tmp_path / "claims.sqlite3")
    monkeypatch.setattr("vestry.infrastructure.sentry_event_policy._policy", policy)
    if variant != "production":
        options["integrations"] = [
            LoggingIntegration(event_level=logging.WARNING, sentry_logs_level=None)
        ]
    hook = (
        enrich_sentry_event
        if variant == "warning_without_dedupe"
        else options["before_send"]
    )
    attempts = []

    def observe(event, hint):
        attempts.append(event["level"])
        return hook(event, hint)

    envelopes = []

    class MemoryTransport(Transport):
        def capture_envelope(self, envelope):
            envelopes.append(envelope)

    options.update(
        before_send=observe, transport=MemoryTransport, default_integrations=False
    )
    logger = structlog.wrap_logger(
        logging.getLogger("warning-ablation"), processors=[_wrap_for_formatter]
    )
    with sentry_sdk.init(**options), sentry_sdk.isolation_scope() as scope:
        scope.clear_breadcrumbs()
        for attempt in range(1, 101):
            try:
                raise TimeoutError("Transient provider timeout")
            except TimeoutError as exc:
                logger.warning("provider_retry", error=str(exc), attempt=attempt)
        try:
            raise RuntimeError("Provider retries exhausted")
        except RuntimeError:
            logger.exception("provider_failed", stage="request", run_id="run-42")
        sentry_sdk.flush()

    events = [envelope.get_event() for envelope in envelopes if envelope.get_event()]
    assert len(attempts) == expected_attempts
    assert len(events) == expected_events
    assert not any(
        item.type == "log" for envelope in envelopes for item in envelope.items
    )
    terminal = events[-1]
    assert terminal["level"] == "error"
    assert terminal["exception"]["values"][-1]["type"] == "RuntimeError"
    assert terminal["exception"]["values"][-1]["value"] == "provider_failed"
    assert terminal["exception"]["values"][-1]["stacktrace"]["frames"]
    assert terminal["tags"]["run_id"] == "run-42"
    assert terminal["contexts"]["log"]["stage"] == "request"
    retries = [
        crumb["data"]["attempt"]
        for crumb in terminal["breadcrumbs"]["values"]
        if crumb.get("data", {}).get("event") == "provider_retry"
    ]
    assert retries == list(range(1, 101))
    policy.close()


def test_log_boundary_respects_explicit_no_exception_and_success():
    from vestry.logging import _wrap_for_formatter

    try:
        raise RuntimeError("unrelated active exception")
    except RuntimeError:
        for method, fields in [("info", {}), ("warning", {"exc_info": False})]:
            _, kwargs = _wrap_for_formatter(
                None, method, {"event": "control", **fields}
            )
            assert not kwargs.get("exc_info")


@pytest.mark.asyncio
async def test_concurrent_requests_keep_user_and_request_context_isolated(monkeypatch):
    import asyncio
    from uuid import UUID

    import sentry_sdk
    from fastapi import Depends, FastAPI
    from sentry_sdk.integrations.fastapi import FastApiIntegration
    from sentry_sdk.integrations.starlette import StarletteIntegration
    from sentry_sdk.transport import Transport

    from vestry.presentation.app import _logging_middleware
    from vestry.presentation.dependencies import auth

    envelopes = []

    class MemoryTransport(Transport):
        def capture_envelope(self, envelope):
            envelopes.append(envelope)

    ids = [str(UUID(int=1)), str(UUID(int=2))]

    async def resolve(_authorization, _session_cookie, request):
        user_id = request.headers["x-test-user"]
        return auth.CurrentUser(
            id=UUID(user_id),
            username=f"beta-{user_id[-1]}",
            display_name=f"User {user_id[-1]}",
            avatar_url=None,
            is_admin=False,
        )

    monkeypatch.setattr(auth, "_resolve_current_user", resolve)
    app = FastAPI()
    app.middleware("http")(_logging_middleware)

    async def endpoint(user=Depends(auth.get_current_user)):
        await asyncio.sleep(0.01)
        sentry_sdk.capture_exception(
            RuntimeError(f"Failure for beta-{str(user.id)[-1]}")
        )
        return {"ok": True}

    app.get("/diagnostic")(endpoint)
    with sentry_sdk.init(
        dsn="https://public@example.com/1",
        transport=MemoryTransport,
        default_integrations=False,
        integrations=[StarletteIntegration(), FastApiIntegration()],
        before_send=enrich_sentry_event,
        include_local_variables=False,
        send_client_reports=False,
    ):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://local"
        ) as client:
            responses = await asyncio.gather(
                *[
                    client.get(
                        "/diagnostic",
                        headers={"x-test-user": user_id, "X-Request-ID": user_id},
                    )
                    for user_id in ids
                ]
            )
        sentry_sdk.flush()
    assert [response.headers["X-Request-ID"] for response in responses] == ids
    events = [envelope.get_event() for envelope in envelopes if envelope.get_event()]
    assert len(events) == 2
    for event in events:
        assert event["user"]["id"] == event["contexts"]["http_request"]["request_id"]
        assert event["user"]["username"] not in event["exception"]["values"][0]["value"]
        assert event["user"]["name"] == f"User {event['user']['id'][-1]}"


def test_background_runtime_identity_overrides_stale_request_user():
    from vestry.orchestrator.runtime_context import set_runtime_identity

    owner = "00000000-0000-0000-0000-000000000002"
    with set_runtime_identity(
        user_id=owner,
        session_id="session-b",
        run_id="run-b",
        provider="qwen",
        provider_model="Qwen3.6-27B",
    ):
        result = enrich_sentry_event(
            {"user": {"id": "old-user", "username": "Old name"}}, {}
        )
    assert result["user"] == {"id": owner}
    assert result["contexts"]["run"]["run_id"] == "run-b"
    assert result["contexts"]["run"]["model"] == "Qwen3.6-27B"
    assert "Old name" not in json.dumps(result)
    assert "run" not in enrich_sentry_event({}, {})["contexts"]


def test_structured_log_extra_remains_json_serializable_and_handles_cycles():
    import logging
    from uuid import UUID

    data = {"event": "diagnostic_log", "record_id": UUID(int=1)}
    data["cycle"] = data
    record = logging.LogRecord("test", logging.ERROR, __file__, 1, data, (), None)
    result = enrich_sentry_event({}, {"log_record": record})
    assert "cycle" not in json.dumps(result)
    assert result["contexts"]["log"]["event"] == "diagnostic_log"


def test_free_text_logs_cannot_include_credentials():
    value = (
        "{'Cookie': 'sid=COOKIE_ONE; csrf=COOKIE_TWO', "
        "'x-api-key': 'API_CREDENTIAL', 'client_secret': 'CLIENT_CREDENTIAL'}"
    )
    result = enrich_sentry_event({"logentry": {"message": value}}, {})
    for secret in ["COOKIE_ONE", "COOKIE_TWO", "API_CREDENTIAL", "CLIENT_CREDENTIAL"]:
        assert secret not in json.dumps(result)


@pytest.mark.asyncio
async def test_unhandled_http_exception_retains_request_context():
    import sentry_sdk
    from fastapi import FastAPI
    from sentry_sdk.integrations.fastapi import FastApiIntegration
    from sentry_sdk.integrations.starlette import StarletteIntegration
    from sentry_sdk.transport import Transport

    from vestry.presentation.app import _logging_middleware

    envelopes = []

    class MemoryTransport(Transport):
        def capture_envelope(self, envelope):
            envelopes.append(envelope)

    app = FastAPI()
    app.middleware("http")(_logging_middleware)

    @app.get("/diagnostic-failure")
    async def fail():
        sentry_sdk.set_user({"id": "user-a", "username": "Alice"})
        raise RuntimeError("Unhandled database connection failure")

    request_id = "00000000-0000-0000-0000-000000000003"
    with sentry_sdk.init(
        dsn="https://public@example.com/1",
        transport=MemoryTransport,
        default_integrations=False,
        integrations=[StarletteIntegration(), FastApiIntegration()],
        before_send=enrich_sentry_event,
        include_local_variables=False,
        send_client_reports=False,
    ):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app, raise_app_exceptions=False),
            base_url="http://local",
        ) as client:
            response = await client.get(
                "/diagnostic-failure", headers={"X-Request-ID": request_id}
            )
        sentry_sdk.flush()
    assert response.status_code == 500
    event = envelopes[0].get_event()
    assert event["user"]["username"] == "Alice"
    assert event["contexts"]["http_request"]["request_id"] == request_id
    assert event["exception"]["values"][-1]["value"] == "RuntimeError"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "actor", ["legacy-secret", "00000000-0000-0000-0000-000000000001"]
)
async def test_legacy_bearer_principal_clears_diagnostic_user(monkeypatch, actor):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock, Mock

    from vestry.presentation.dependencies import auth

    monkeypatch.setattr(
        auth,
        "_resolve_current_user",
        AsyncMock(
            return_value=SimpleNamespace(
                id=actor,
                actor=actor,
                username="legacy",
                display_name=None,
            )
        ),
    )
    set_user = Mock()
    monkeypatch.setattr(auth.sentry_sdk, "set_user", set_user)
    await auth.get_current_user()
    set_user.assert_called_once_with(None)
