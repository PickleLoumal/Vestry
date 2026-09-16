"""Exercise the real provider -> SDK -> privacy scrubber boundary, offline."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest
from sentry_sdk.utils import event_from_exception

from vestry.desktop.sentry import scrub_sentry_event
from vestry.infrastructure.clients.qwen_responses import QwenResponsesClient

PRIVATE = "alice@example.com sk-private-secret /Users/alice/bank.csv"


@pytest.fixture(autouse=True)
def allow_crash_reports(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "vestry.infrastructure.telemetry_consent.crash_reports_enabled", lambda: True
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.parametrize(
    ("status", "code"),
    [
        (400, "invalid_request"),
        (401, "authentication_failed"),
        (403, "permission_denied"),
        (404, "not_found"),
        (429, "rate_limited"),
        (500, "upstream_server_error"),
        (503, "upstream_server_error"),
    ],
)
async def test_qwen_error_survives_wrapping_and_scrubbing_without_private_data(
    stream: bool, status: int, code: str
) -> None:
    async def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, json={"error": {"message": PRIVATE}})

    client = QwenResponsesClient(api_key="test-key", base_url="https://example.com/v1")
    client._http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    try:
        try:
            result = await client.create(
                model="Qwen3.6-27B",
                input=[{"role": "user", "content": PRIVATE}],
                stream=stream,
            )
            if stream:
                _ = [item async for item in result]
        except Exception as cause:
            raise RuntimeError(
                "Transaction suggestions could not be loaded."
            ) from cause
    except RuntimeError as exc:
        event, hint = event_from_exception(exc)
    finally:
        await client.close()

    event["request"] = {
        "url": "http://127.0.0.1:58512/transactions/suggest-defaults?token=private",
        "method": "POST",
        "data": PRIVATE,
        "headers": {"Authorization": PRIVATE},
    }
    event["message"] = PRIVATE
    event["tags"] = {"provider": PRIVATE, "http_status": PRIVATE}
    event["contexts"] = {"failure": {"body": PRIVATE}}
    event["fingerprint"] = [PRIVATE]
    scrubbed = scrub_sentry_event(event, hint)

    assert scrubbed is not None
    assert scrubbed["tags"]["provider"] == "qwen"
    assert scrubbed["tags"]["http_status"] == status
    assert scrubbed["tags"]["error_code"] == code
    assert scrubbed["message"] == f"qwen HTTP {status} ({code})"
    assert scrubbed["exception"]["values"][0]["value"] == scrubbed["message"]
    assert scrubbed["exception"]["values"][-1]["value"] == (
        f"Caused by {scrubbed['message']}"
    )
    assert scrubbed["exception"]["values"][-1]["mechanism"]["handled"] is True
    assert scrubbed["request"] == {
        "url": "http://127.0.0.1:58512/transactions/suggest-defaults",
        "method": "POST",
    }
    assert scrubbed["fingerprint"] == ["{{ default }}", "qwen", code, str(status)]
    payload = json.dumps(scrubbed)
    for secret in [*PRIVATE.split(), "Authorization", "token="]:
        assert secret not in payload


@pytest.mark.parametrize(
    ("exc", "code", "summary"),
    [
        (httpx.ReadTimeout(PRIVATE), "network_timeout", "Network request timed out"),
        (httpx.ConnectError(PRIVATE), "network_error", "Network transport failed"),
        (
            PermissionError(PRIVATE),
            "filesystem_permission_denied",
            "Filesystem access denied",
        ),
        (FileNotFoundError(PRIVATE), "file_not_found", "Required file not found"),
    ],
)
def test_common_failures_keep_safe_categories(
    exc: Exception, code: str, summary: str
) -> None:
    event, hint = event_from_exception(exc)
    scrubbed = scrub_sentry_event(event, hint)
    assert scrubbed is not None
    assert scrubbed["tags"]["error_code"] == code
    assert scrubbed["exception"]["values"][0]["value"] == summary
    assert PRIVATE not in json.dumps(scrubbed)


def test_free_form_error_text_is_not_treated_as_diagnostics() -> None:
    exc = RuntimeError(f"Qwen API error 403: {PRIVATE}")
    exc.provider = PRIVATE
    event, hint = event_from_exception(exc)
    scrubbed = scrub_sentry_event(event, hint)
    assert scrubbed is not None
    assert (
        scrubbed["exception"]["values"][0]["value"] == "RuntimeError (details redacted)"
    )
    assert not scrubbed["tags"]
    assert "fingerprint" not in scrubbed
    assert PRIVATE not in json.dumps(scrubbed)


def test_sdk_breadcrumb_shape_keeps_http_method_and_status_without_payloads() -> None:
    event: dict[str, Any] = {
        "breadcrumbs": {
            "values": [
                {
                    "category": "httplib",
                    "type": "http",
                    "level": "info",
                    "message": PRIVATE,
                    "data": {
                        "url": f"https://example.com/{PRIVATE}",
                        "method": "POST",
                        "status_code": 429,
                        "body": PRIVATE,
                        "headers": {"Authorization": PRIVATE},
                    },
                }
            ]
        }
    }
    scrubbed = scrub_sentry_event(event, {})
    assert scrubbed is not None
    assert scrubbed["breadcrumbs"][0]["data"] == {"method": "POST", "status_code": 429}
    assert PRIVATE not in json.dumps(scrubbed)


def test_diagnostics_respect_current_consent(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "vestry.infrastructure.telemetry_consent.crash_reports_enabled", lambda: False
    )
    event, hint = event_from_exception(httpx.ReadTimeout(PRIVATE))
    assert scrub_sentry_event(event, hint) is None


def test_exported_routes_match_the_canonical_api() -> None:
    from scripts.export_sentry_routes import ROOT, route_templates

    assert (
        json.loads((ROOT / "vestry/desktop/sentry_routes.json").read_text())
        == route_templates()
    )


def test_non_exception_log_events_keep_thread_stacks_without_thread_names() -> None:
    event = {
        "threads": {
            "values": [
                {
                    "id": 1,
                    "current": True,
                    "name": PRIVATE,
                    "stacktrace": {
                        "frames": [
                            {
                                "filename": (
                                    "/Users/alice/vestry/logging.py?token=secret"
                                ),
                                "function": "emit",
                                "lineno": 7,
                                "vars": {"body": PRIVATE},
                            }
                        ]
                    },
                }
            ]
        }
    }
    result = scrub_sentry_event(event, {})
    assert result["threads"]["values"] == [
        {
            "id": 1,
            "current": True,
            "stacktrace": {
                "frames": [
                    {
                        "filename": "app:///vestry/logging.py",
                        "function": "emit",
                        "lineno": 7,
                    }
                ]
            },
        }
    ]
    assert PRIVATE not in json.dumps(result)


def test_sqlstate_survives_without_query_or_bind_values() -> None:
    from sqlalchemy.exc import IntegrityError

    original = RuntimeError(PRIVATE)
    original.sqlstate = "23505"
    event, hint = event_from_exception(
        IntegrityError(PRIVATE, {"name": PRIVATE}, original)
    )
    result = scrub_sentry_event(event, hint)
    assert result["tags"]["db_sqlstate"] == "23505"
    assert (
        result["exception"]["values"][0]["value"] == "Database error (SQLSTATE 23505)"
    )
    assert PRIVATE not in json.dumps(result)


def test_live_sdk_envelope_preserves_diagnostics_and_excludes_attachments() -> None:
    from sentry_sdk import Client
    from sentry_sdk.attachments import Attachment
    from sentry_sdk.transport import Transport

    envelopes = []

    class MemoryTransport(Transport):
        def capture_envelope(self, envelope):
            envelopes.append(envelope)

    request = httpx.Request("POST", "https://example.com/private", content=PRIVATE)
    error = httpx.HTTPStatusError(
        PRIVATE, request=request, response=httpx.Response(429, request=request)
    )
    event, hint = event_from_exception(error)
    hint["attachments"] = [Attachment(bytes=PRIVATE.encode(), filename="private.csv")]
    client = Client(
        dsn="https://public@example.com/1",
        transport=MemoryTransport,
        default_integrations=False,
        before_send=scrub_sentry_event,
        send_client_reports=False,
    )
    try:
        assert client.capture_event(event, hint=hint)
        assert len(envelopes) == 1
        assert [item.type for item in envelopes[0].items] == ["event"]
        payload = envelopes[0].get_event()
        assert payload["tags"]["http_status"] == 429
        assert payload["exception"]["values"][0]["mechanism"]["handled"] is True
        assert PRIVATE not in json.dumps(payload)
    finally:
        client.close()
