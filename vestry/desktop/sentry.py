"""Sidecar diagnostics: retain SDK events and exception detail, redact credentials.

Keep imports independent of application settings: the launcher imports this before
it exports the embedded database environment.
"""

from __future__ import annotations

import json
import re
from contextlib import suppress
from typing import Any
from uuid import UUID

import httpx

_PROVIDERS = {"qwen", "deepseek", "glm", "gemini", "xai", "openai", "anthropic"}
_HTTP_CODES = {
    400: "invalid_request",
    401: "authentication_failed",
    402: "payment_required",
    403: "permission_denied",
    404: "not_found",
    408: "request_timeout",
    409: "conflict",
    422: "invalid_request",
    429: "rate_limited",
}


def _status(value: Any) -> int | None:
    return value if type(value) is int and 100 <= value <= 599 else None


def _diagnosis(exc: BaseException) -> dict[str, Any]:
    status = _status(getattr(exc, "status_code", None))
    if isinstance(exc, httpx.HTTPStatusError):
        status = _status(exc.response.status_code)
    provider = getattr(exc, "provider", None)
    provider = (
        provider if isinstance(provider, str) and provider in _PROVIDERS else None
    )
    tb = exc.__traceback__
    while tb is not None:
        module = tb.tb_frame.f_globals.get("__name__", "")
        if module.startswith("vestry.infrastructure.clients."):
            candidate = module.rsplit(".", 1)[-1].split("_")[0]
            if candidate in _PROVIDERS:
                provider = candidate
        tb = tb.tb_next
    if status:
        code = _HTTP_CODES.get(
            status, "upstream_server_error" if status >= 500 else "http_error"
        )
        return {
            "error_code": code,
            "http_status": status,
            **({"provider": provider} if provider else {}),
        }
    for kind, code in (
        (httpx.TimeoutException, "network_timeout"),
        (TimeoutError, "timeout"),
        (httpx.TransportError, "network_error"),
        (ConnectionError, "connection_error"),
        (PermissionError, "filesystem_permission_denied"),
        (FileNotFoundError, "file_not_found"),
        (json.JSONDecodeError, "invalid_json"),
    ):
        if isinstance(exc, kind):
            return {"error_code": code, **({"provider": provider} if provider else {})}
    # SQLSTATE is a standardized code, not SQL, bind values, or a driver message.
    original = getattr(exc, "orig", exc)
    sqlstate = getattr(original, "sqlstate", None) or getattr(original, "pgcode", None)
    if isinstance(sqlstate, str) and re.fullmatch(r"[0-9A-Z]{5}", sqlstate):
        return {"error_code": "database_error", "db_sqlstate": sqlstate}
    if type(exc).__name__ in {
        "ValidationError",
        "ResponseValidationError",
        "RequestValidationError",
    }:
        return {"error_code": "validation_error"}
    return {}


_SECRET_KEY = re.compile(
    r"^(?:authorization|proxy[-_]authorization|cookie|cookies|set[-_]cookie|password|passwd|secret|client[-_]?secret|(?:x[-_])?api[-_]?key|access[-_]?token|refresh[-_]?token|id[-_]?token|token|auth|csrf[-_]?token|sessionid|credentials?|private[-_]?key)$",
    re.I,
)
_BULK_KEYS = {
    "vars",
    "rawData",
    "raw_data",
    "body",
    "request_body",
    "response_body",
    "prompt",
    "completion",
    "messages",
    "attachments",
    "gen_ai.input.messages",
    "gen_ai.output.messages",
    "gen_ai.tool.call.arguments",
    "gen_ai.tool.call.result",
}
_TEXT_RULES = (
    (re.compile(r"\b(Bearer|Basic)\s+[A-Za-z0-9._~+/=-]+", re.I), r"\1 [Filtered]"),
    (re.compile(r"\bsk-[A-Za-z0-9_-]+"), "[Filtered]"),
    (re.compile(r"\beyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+"), "[Filtered]"),
    (re.compile(r"([a-z][a-z0-9+.-]*://)[^\s/@]+:[^\s/@]+@", re.I), r"\1[Filtered]@"),
    (
        re.compile(
            r"""((?:password|passwd|(?:x[_-])?api[_-]?key|access[_-]?token|refresh[_-]?token|id[_-]?token|client[_-]?secret|token|secret|authorization|(?:set[-_])?cookie)["']?\s*[:=]\s*)(?:"[^"\n]*"|'[^'\n]*'|[^\s&,;"'<>}]+)""",
            re.I,
        ),
        r"\1[Filtered]",
    ),
)


def _redact(value: Any, seen: set[int] | None = None) -> Any:
    # The SDK serializes events before before_send; no application objects remain.
    if isinstance(value, str):
        for pattern, replacement in _TEXT_RULES:
            value = pattern.sub(replacement, value)
        return value
    if isinstance(value, (list, tuple, dict)):
        seen = seen if seen is not None else set()
        if id(value) in seen:
            return "[Circular]"
        seen.add(id(value))
        if isinstance(value, dict):
            result = {
                str(key): "[Filtered]"
                if _SECRET_KEY.fullmatch(str(key))
                else _redact(item, seen)
                for key, item in value.items()
                if key not in _BULK_KEYS
            }
        else:
            result = [_redact(item, seen) for item in value]
        seen.remove(id(value))
        return result
    if value is None or isinstance(value, (int, float, bool)):
        return value
    return _redact(str(value))


def scrub_sentry_breadcrumb(
    breadcrumb: dict[str, Any], hint: dict[str, Any]
) -> dict[str, Any]:
    # The SDK otherwise stringifies structlog dictionaries before storing them;
    # retain their structure so bulk-field removal also works on breadcrumbs.
    record = hint.get("log_record")
    message = getattr(record, "msg", None)
    if isinstance(message, dict):
        breadcrumb["message"] = str(message.get("event", record.name))
        breadcrumb["data"] = {
            key: value for key, value in message.items() if key != "exc_info"
        }
    return _redact(breadcrumb)


def scrub_sentry_event(
    event: dict[str, Any], hint: dict[str, Any]
) -> dict[str, Any] | None:
    from vestry.infrastructure.telemetry_consent import crash_reports_enabled

    if not crash_reports_enabled():
        return None
    hint.pop("attachments", None)
    request = event.get("request")
    if isinstance(request, dict):
        request.pop("data", None)
        request.pop("cookies", None)
    contexts = event.get("contexts") or {}
    event["contexts"] = contexts
    tags = event.get("tags") or {}
    event["tags"] = tags
    exc_info = hint.get("exc_info")
    exc = exc_info[1] if exc_info else None
    chain = []
    while isinstance(exc, BaseException) and not any(exc is item for item in chain):
        chain.append(exc)
        exc = exc.__cause__ if exc.__suppress_context__ else exc.__context__
    details = []
    for exc in reversed(chain):
        tags.update(_diagnosis(exc))
        detail = {"type": type(exc).__name__}
        if isinstance(exc, httpx.HTTPStatusError):
            detail.update(method=exc.request.method, url=str(exc.request.url))
            detail["provider_request_id"] = exc.response.headers.get(
                "x-request-id"
            ) or exc.response.headers.get("request-id")
            detail["retry_after"] = exc.response.headers.get("retry-after")
            with suppress(ValueError, httpx.ResponseNotRead):
                detail["api_error"] = exc.response.json()
        details.append(detail)
    if details:
        contexts["exception_details"] = {"exceptions": details}
    log_record = hint.get("log_record")
    log_message = getattr(log_record, "msg", None)
    if isinstance(log_message, dict):
        contexts["log"] = {
            key: value for key, value in log_message.items() if key != "exc_info"
        }
        # Do not ship a second stringified copy of the structured payload: it
        # bypasses structural bulk-field removal and fragments issue grouping.
        event["logentry"] = {"message": str(log_message.get("event", log_record.name))}
        for key in (
            "run_id",
            "session_id",
            "stage",
            "user_id",
            "request_id",
            "tool_name",
            "call_id",
            "tool_ref",
            "provider_turn",
            "error_code",
            "kind",
            "provider",
            "model",
        ):
            if isinstance(log_message.get(key), (str, int)):
                tags[key] = log_message[key]
        if isinstance(log_message.get("event"), str):
            tags["log_event"] = log_message["event"]
        if log_message.get("event") == "tool_invocation_completed" and log_message.get(
            "error_code"
        ):
            event["fingerprint"] = [
                "{{ default }}",
                str(log_message.get("tool_name")),
                str(log_message["error_code"]),
            ]
    from vestry.orchestrator import runtime_context

    run_context = {
        "run_id": runtime_context.get_runtime_run_id(),
        "session_id": runtime_context.get_runtime_session_id(),
        "user_id": runtime_context.get_runtime_user_id(),
        "provider": runtime_context.get_runtime_provider(),
        "model": runtime_context.get_runtime_provider_model(),
        "current_route": runtime_context.get_runtime_current_route(),
        "automation_id": runtime_context.get_runtime_automation_id(),
    }
    if run_context["run_id"]:
        contexts["run"] = {
            key: value for key, value in run_context.items() if value is not None
        }
        tags.update(contexts["run"])
    actor = run_context["user_id"] or tags.get("user_id")
    if actor:
        try:
            account_id = str(UUID(str(actor)))
        except ValueError:
            # The legacy development principal can be the bearer credential.
            contexts.get("run", {}).pop("user_id", None)
            tags.pop("user_id", None)
            contexts.get("log", {}).pop("user_id", None)
        else:
            if (event.get("user") or {}).get("id") != account_id:
                event["user"] = {"id": account_id}
    # Keep the SDK's stack/cause ordering, source context, debug IDs and grouping.
    return _redact(event)
