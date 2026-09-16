"""Sentry's single sidecar egress boundary: technical facts, never business data.

No settings or application imports here: the launcher imports this before it
exports the embedded database configuration. Error messages are reconstructed
from structured facts, not from provider bodies or arbitrary exception strings.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit, urlunsplit

import httpx

_ROUTES = sorted(
    json.loads(Path(__file__).with_name("sentry_routes.json").read_text()),
    key=lambda route: (route.count("{"), -len(route)),
)
_ROUTE_PATTERNS = [
    (
        re.compile("^" + re.sub(r"\\\{[^}]+\\\}", "[^/]+", re.escape(route)) + "/?$"),
        route,
    )
    for route in _ROUTES
]
_METHODS = {
    "GET",
    "POST",
    "PUT",
    "PATCH",
    "DELETE",
    "OPTIONS",
    "HEAD",
    "CONNECT",
    "TRACE",
}
_PROVIDERS = {"qwen", "deepseek", "glm", "gemini", "xai", "openai", "anthropic"}
_CONTEXT_FIELDS = {
    "app": {"app_build", "app_identifier", "app_name", "app_version"},
    "device": {"arch", "brand", "family", "model"},
    "os": {"build", "kernel_version", "name", "version"},
    "runtime": {"name", "version"},
    "trace": {"trace_id", "span_id", "parent_span_id", "op", "status"},
}
_TAGS = {
    "app_version",
    "architecture",
    "build_sha",
    "error_code",
    "exit_code",
    "platform",
    "reason",
    "stage",
}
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


def _record(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _pick(value: Any, keys: set[str]) -> dict[str, Any]:
    return {
        k: v
        for k, v in _record(value).items()
        if k in keys and type(v) in (str, int, float, bool)
    }


def _identifier(value: Any) -> str | None:
    return (
        value
        if isinstance(value, str)
        and re.fullmatch(r"[a-zA-Z_][\w.:-]{0,119}", value, re.ASCII)
        else None
    )


def _status(value: Any) -> int | None:
    return value if type(value) is int and 100 <= value <= 599 else None


def _route(path: str) -> str:
    for pattern, template in _ROUTE_PATTERNS:
        if pattern.fullmatch(path):
            return template
    return "/:unmatched"


def _url(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = urlsplit(value)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            return None
        # Sidecar authorities can include a port. Never retain URL credentials.
        host = parsed.hostname
        if ":" in host:
            host = f"[{host}]"
        authority = f"{host}:{parsed.port}" if parsed.port else host
        return urlunsplit((parsed.scheme, authority, _route(parsed.path), "", ""))
    except ValueError:
        return None


def _file(value: Any) -> str | None:
    if not isinstance(value, str) or not value:
        return None
    # Preserve package-relative module identity; stripping to basename made
    # unrelated service.py modules indistinguishable. Remove the machine prefix.
    path = value.replace("\\", "/").split("?", 1)[0].split("#", 1)[0]
    match = re.search(r"(?:^|/)(vestry/[\w/.-]+\.py)$", path)
    return "app:///" + (match[1] if match else path.rsplit("/", 1)[-1])


def _stacktrace(value: Any) -> dict[str, Any] | None:
    frames = _record(value).get("frames")
    if not isinstance(frames, list):
        return None
    clean_frames = []
    for frame in frames:
        frame = _record(frame)
        clean = _pick(frame, {"function", "module", "lineno", "colno", "in_app"})
        if filename := _file(frame.get("filename") or frame.get("abs_path")):
            clean["filename"] = filename
        clean_frames.append(clean)
    return {"frames": clean_frames}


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


def _summary(diagnostic: dict[str, Any]) -> str:
    code = diagnostic.get("error_code", "")
    if "http_status" in diagnostic:
        provider = diagnostic.get("provider")
        prefix = provider + " " if provider else ""
        return f"{prefix}HTTP {diagnostic['http_status']} ({code})"
    return {
        "network_timeout": "Network request timed out",
        "timeout": "Operation timed out",
        "network_error": "Network transport failed",
        "connection_error": "Connection failed",
        "filesystem_permission_denied": "Filesystem access denied",
        "file_not_found": "Required file not found",
        "invalid_json": "Invalid JSON response",
        "validation_error": "Schema validation failed",
        "database_error": (
            f"Database error (SQLSTATE {diagnostic.get('db_sqlstate', '')})"
        ),
    }.get(code, "Application error")


def _chain(hint: dict[str, Any]) -> list[BaseException]:
    info = hint.get("exc_info")
    exc = info[1] if isinstance(info, tuple) and len(info) == 3 else None
    chain: list[BaseException] = []
    while (
        isinstance(exc, BaseException)
        and not any(exc is seen for seen in chain)
        and len(chain) < 32
    ):
        chain.append(exc)
        exc = exc.__cause__ if exc.__suppress_context__ else exc.__context__
    return chain[::-1]


def scrub_sentry_event(
    event: dict[str, Any], hint: dict[str, Any]
) -> dict[str, Any] | None:
    """Keep SDK identities/grouping and restore diagnostics from live exceptions."""
    from vestry.infrastructure.telemetry_consent import crash_reports_enabled

    if not crash_reports_enabled():
        return None
    hint.pop("attachments", None)
    user = _record(event.get("user"))
    event["user"] = {"id": user["id"]} if isinstance(user.get("id"), str) else None
    request = _record(event.get("request"))
    url = _url(request.get("url"))
    event["request"] = ({"url": url} if url else {}) | (
        {"method": request["method"]}
        if _identifier(request.get("method")) in _METHODS
        else {}
    ) or None
    breadcrumbs = event.get("breadcrumbs")
    if isinstance(breadcrumbs, dict):
        breadcrumbs = breadcrumbs.get("values")
    safe_breadcrumbs = []
    for crumb in breadcrumbs if isinstance(breadcrumbs, list) else []:
        crumb = _record(crumb)
        safe = _pick(crumb, {"category", "level", "timestamp", "type"})
        data = _record(crumb.get("data"))
        safe_data = (
            {"status_code": status}
            if (status := _status(data.get("status_code")))
            else {}
        )
        if _identifier(data.get("method")) in _METHODS:
            safe_data["method"] = data["method"]
        if safe_data:
            safe["data"] = safe_data
        safe_breadcrumbs.append(safe)
    event["breadcrumbs"] = safe_breadcrumbs or None
    contexts = _record(event.get("contexts"))
    event["contexts"] = {
        k: v
        for k, fields in _CONTEXT_FIELDS.items()
        if (v := _pick(contexts.get(k), fields))
    }
    tags = _pick(event.get("tags"), _TAGS)
    event.pop("fingerprint", None)
    chain = _chain(hint)
    diagnoses = [_diagnosis(exc) for exc in chain]
    diagnosis = next((item for item in diagnoses if item), {})
    tags.update(diagnosis)
    event["tags"] = tags or None
    values = _record(event.get("exception")).get("values", [])
    safe_values = []
    for i, value in enumerate(values if isinstance(values, list) else []):
        value = _record(value)
        safe = {
            "type": _identifier(value.get("type")) or "Error",
            "value": "Application error",
        }
        if module := _identifier(value.get("module")):
            safe["module"] = module
        mechanism = _pick(
            value.get("mechanism"),
            {"type", "handled", "exception_id", "parent_id", "is_exception_group"},
        )
        if mechanism:
            safe["mechanism"] = mechanism
        if stack := _stacktrace(value.get("stacktrace")):
            safe["stacktrace"] = stack
        if len(chain) == len(values) and type(chain[i]).__name__ == safe["type"]:
            if diagnoses[i]:
                safe["value"] = _summary(diagnoses[i])
            elif diagnosis and i == len(values) - 1:
                safe["value"] = f"Caused by {_summary(diagnosis)}"
        if safe["value"] == "Application error":
            location = next(
                (
                    f.get("function")
                    for f in reversed(safe.get("stacktrace", {}).get("frames", []))
                    if _identifier(f.get("function"))
                ),
                None,
            )
            safe["value"] = (
                f"{safe['type']} in {location}"
                if location
                else f"{safe['type']} (details redacted)"
            )
        safe_values.append(safe)
    event["exception"] = {"values": safe_values} if safe_values else None
    log_record = hint.get("log_record")
    log_message = getattr(log_record, "msg", None)
    log_event = _identifier(_record(log_message).get("event"))
    if log_event:
        event["tags"] = (event["tags"] or {}) | {"log_event": log_event}
    if event.get("message") or event.get("logentry"):
        event["message"] = (
            _summary(diagnosis) if diagnosis else log_event or "Application error"
        )
    if diagnosis:
        event["fingerprint"] = [
            "{{ default }}",
            diagnosis.get("provider", "application"),
            diagnosis["error_code"],
            str(diagnosis.get("http_status") or diagnosis.get("db_sqlstate") or ""),
        ]
    # These are framework-owned route templates, not URLs supplied by clients.
    transaction = event.get("transaction")
    if (
        _record(event.get("transaction_info")).get("source") != "route"
        or transaction not in _ROUTES
    ):
        event.pop("transaction", None)
        event.pop("transaction_info", None)
    threads = _record(event.get("threads")).get("values")
    safe_threads = []
    for thread in threads if isinstance(threads, list) else []:
        thread = _record(thread)
        if stack := _stacktrace(thread.get("stacktrace")):
            safe_threads.append(
                _pick(thread, {"id", "crashed", "current"}) | {"stacktrace": stack}
            )
    if safe_threads:
        event["threads"] = {"values": safe_threads}
    else:
        event.pop("threads", None)
    if "stacktrace" in event:
        event["stacktrace"] = _stacktrace(event["stacktrace"])
    for key in ("extra", "logentry", "modules", "server_name", "debug_meta"):
        event.pop(key, None)
    if not _identifier(event.get("logger")):
        event.pop("logger", None)
    return event
