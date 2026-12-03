"""Project SDK envelopes onto technical metadata before transmission."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping
from typing import Any
from uuid import UUID

import httpx
import sentry_sdk


def diagnostic_user(
    actor: object, username: str | None = None, display_name: str | None = None
) -> dict[str, str] | None:
    """Project an account identity without leaking legacy bearer principals."""
    try:
        account_id = str(UUID(str(actor)))
    except (ValueError, TypeError):
        return None
    user = {"id": account_id}
    if username:
        user["username"] = username
    if display_name:
        user["name"] = display_name
    return user


_PROVIDERS = {
    "qwen",
    "deepseek",
    "glm",
    "gemini",
    "xai",
    "openai",
    "anthropic",
    "typesafe",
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


def exception_tree(exc: BaseException | None) -> list[tuple[str, BaseException]]:
    result: list[tuple[str, BaseException]] = []
    seen: set[int] = set()

    def visit(error: BaseException, path: str) -> None:
        if id(error) in seen:
            return
        seen.add(id(error))
        cause = error.__cause__
        if cause is not None:
            visit(cause, path + ".cause")
        if error.__context__ is not None and error.__context__ is not cause:
            visit(error.__context__, path + ".context")
        if isinstance(error, BaseExceptionGroup):
            for index, child in enumerate(error.exceptions):
                visit(child, f"{path}.exceptions.{index}")
        result.append((path, error))

    if exc is not None:
        visit(exc, "exception")
    return result


def exception_summary(exc: BaseException) -> str:
    leaves = [
        f"{type(error).__name__}: {error}"
        for _, error in exception_tree(exc)
        if not isinstance(error, BaseExceptionGroup)
    ]
    return "; ".join(leaves) or f"{type(exc).__name__}: {exc}"


def _diagnosis(exc: BaseException) -> dict[str, Any]:
    status = getattr(exc, "status_code", None)
    if isinstance(exc, httpx.HTTPStatusError):
        status = exc.response.status_code
    provider = getattr(exc, "provider", None)
    tb = exc.__traceback__
    while tb is not None:
        module = tb.tb_frame.f_globals.get("__name__", "")
        if module.startswith("vestry.infrastructure.clients."):
            candidate = module.rsplit(".", 1)[-1].split("_")[0]
            if candidate in _PROVIDERS and not provider:
                provider = candidate
        tb = tb.tb_next
    identity = {"provider": provider} if isinstance(provider, str) else {}
    model = getattr(exc, "model", None)
    if isinstance(exc, httpx.HTTPStatusError):
        identity["provider_request_id"] = exc.response.headers.get(
            "x-request-id"
        ) or exc.response.headers.get("request-id")
    if isinstance(model, str):
        identity["model"] = model
    if type(status) is int and 100 <= status <= 599:
        return {
            **identity,
            "error_code": _HTTP_CODES.get(
                status, "upstream_server_error" if status >= 500 else "http_error"
            ),
            "http_status": status,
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
            return {**identity, "error_code": code}
    original = getattr(exc, "orig", exc)
    sqlstate = getattr(original, "sqlstate", None) or getattr(original, "pgcode", None)
    if isinstance(sqlstate, str) and re.fullmatch(r"[0-9A-Z]{5}", sqlstate):
        return {**identity, "error_code": "database_error", "db_sqlstate": sqlstate}
    if type(exc).__name__ in {
        "ValidationError",
        "ResponseValidationError",
        "RequestValidationError",
    }:
        return {**identity, "error_code": "validation_error"}
    return identity


# Index only fields used for diagnosing or correlating a failure.
_INDEXED = {
    "stage",
    "action",
    "operation",
    "method",
    "error_code",
    "cause_error_code",
    "failure_type",
    "http_status",
    "db_sqlstate",
    "status_code",
    "failure_signature",
    "failure_operation",
    "business_source_sha",
    "build_sha",
    "log_event",
    "provider",
    "model",
    "runtime",
    "runtime_provider",
    "runtime_model",
    "tool_name",
    "schema_version",
    "request_id",
    "provider_request_id",
    "session_id",
    "user_id",
    "run_id",
    "turn_id",
    "job_id",
    "call_id",
    "automation_id",
}

# Keep measurements and source coordinates in non-indexed event context.
_TECHNICAL = _INDEXED | {
    "event",
    "delta_count",
    "done_count",
    "response_bytes",
    "attempt",
    "attempts",
    "retry_attempt",
    "retryable",
    "kind",
    "response_id",
    "record_id",
    "record_kind",
    "record_seq",
    "record_ordinal",
    "table",
    "provider_turn",
    "tool_ref",
    "attempt_timeout_seconds",
    "duration_ms",
    "elapsed_ms",
    "retry_after_ms",
    "after_seq",
    "last_seq",
    "seq",
    "through_sequence",
    "trace_id",
    "span_id",
    "parent_span_id",
    "op",
    "status",
    "origin",
    "thread_id",
    "gen_ai.operation.name",
    "gen_ai.agent.name",
    "gen_ai.conversation.id",
    "gen_ai.request.model",
    "gen_ai.response.id",
    "gen_ai.response.model",
    "gen_ai.tool.name",
    "gen_ai.tool.call.id",
    "gen_ai.provider.name",
    "error.type",
    "tool.outcome",
    "tool.source",
    "runtime.status",
    "code.function.name",
    "code.file.path",
    "code.line.number",
    "code.function",
    "code.namespace",
}


def _code_filename(value: Any) -> str | None:
    if isinstance(value, str):
        name = value.replace("\\", "/").rsplit("/", 1)[-1]
        if re.fullmatch(r"[\w.-]+\.(?:py|pyx|pyc)", name, re.ASCII):
            return name
    return None


def technical_fields(value: Any) -> dict[str, Any]:
    if not isinstance(value, Mapping):
        return {}
    fields = {
        key: item
        for key, item in value.items()
        if (
            key in _TECHNICAL or (key.startswith("gen_ai.usage.") and type(item) is int)
        )
        and (
            type(item) in (int, float, bool)
            or (
                isinstance(item, str)
                and re.fullmatch(r"[\w./:@<>-]{1,160}", item, re.ASCII)
            )
        )
    }
    if "code.file.path" in value:
        fields.pop("code.file.path", None)
        if name := _code_filename(value["code.file.path"]):
            fields["code.file.path"] = name
    return fields


def _pick(data, *keys):
    return {key: data[key] for key in keys if key in data}


def structure_sentry_breadcrumb(breadcrumb, hint):
    message = getattr(hint.get("log_record"), "msg", None)
    data = technical_fields(
        message if isinstance(message, dict) else breadcrumb.get("data")
    )
    if (
        not data.get("event")
        and isinstance(message, str)
        and re.fullmatch(r"[a-z][a-z0-9_.]{0,80}", message)
    ):
        data["event"] = message
    if not data.get("event"):
        return None
    return {
        **_pick(breadcrumb, "timestamp", "level"),
        "category": "vestry",
        "message": data["event"],
        "data": data,
    }


def enrich_sentry_event(event, hint):
    from vestry.infrastructure.telemetry_consent import crash_reports_enabled
    from vestry.orchestrator import runtime_context

    if not crash_reports_enabled():
        return None
    hint.pop("attachments", None)
    tags = technical_fields(event.get("tags"))
    contexts = event.get("contexts") or {}
    trace = contexts.get("trace") or {}
    if event.get("type") == "transaction":
        # A sampled run is kept in memory so a failing operation has its trace.
        # Successful runs and repeated failures without an accepted sample expire here.
        if not (trace.get("data") or {}).get("vestry.has_error_sample"):
            return None
    elif trace.get("trace_id"):
        root = sentry_sdk.get_current_scope().transaction
        if root is not None and root.trace_id == trace["trace_id"]:
            root.set_data("vestry.has_error_sample", True)
    clean = _pick(
        event,
        "event_id",
        "timestamp",
        "start_timestamp",
        "type",
        "level",
        "release",
        "environment",
        "platform",
        "sdk",
        "dist",
    )
    clean["contexts"] = contexts_out = {
        key: technical_fields(contexts[key])
        for key in ("trace", "http_request", "operation")
        if key in contexts
    }
    log = getattr(hint.get("log_record"), "msg", None)
    if isinstance(log, dict):
        fields = technical_fields(log)
        contexts_out["log"] = fields
        tags.update(fields)
        if fields.get("event"):
            tags["log_event"] = fields["event"]
    runtime = technical_fields(
        {
            "run_id": runtime_context.get_runtime_run_id(),
            "session_id": runtime_context.get_runtime_session_id(),
            "user_id": runtime_context.get_runtime_user_id(),
            "provider": runtime_context.get_runtime_provider(),
            "model": runtime_context.get_runtime_provider_model(),
            "automation_id": runtime_context.get_runtime_automation_id(),
        }
    )
    if runtime.get("run_id"):
        contexts_out["run"] = runtime
        for key, value in runtime.items():
            tags.setdefault(key, value)
            if key in ("provider", "model"):
                tags["runtime_" + key] = value
    exc_info = hint.get("exc_info")
    for _, exc in exception_tree(exc_info[1] if exc_info else None):
        diagnosis = technical_fields(_diagnosis(exc))
        if code := diagnosis.get("error_code"):
            tags.setdefault("cause_error_code", code)
        for key, value in diagnosis.items():
            if key in ("provider", "model"):
                tags[key] = value
            else:
                tags.setdefault(key, value)
        if failure := getattr(exc, "vestry_failure", None):
            fields = technical_fields(
                {"operation": failure["operation"], **failure["identity"]}
            )
            contexts_out.setdefault("failure", fields)
            if fields.get("operation"):
                tags.setdefault("failure_operation", fields["operation"])
            for key, value in fields.items():
                tags.setdefault(key, value)
    clean["tags"] = {key: value for key, value in tags.items() if key in _INDEXED}
    user = event.get("user") or {}
    actor = runtime.get("user_id") or tags.get("user_id")
    if actor and user.get("id") != actor:
        user = diagnostic_user(actor) or {}
    clean["user"] = _pick(user, "id", "username", "name")
    if request := event.get("request"):
        clean["request"] = _pick(request, "method")
    values = []
    for error in (event.get("exception") or {}).get("values", []):
        entry = _pick(error, "type", "module", "thread_id")
        entry["value"] = (
            tags.get("cause_error_code")
            or tags.get("log_event")
            or entry.get("type", "Application error")
        )
        if mechanism := error.get("mechanism"):
            entry["mechanism"] = _pick(
                mechanism,
                "type",
                "handled",
                "exception_id",
                "parent_id",
                "is_exception_group",
            )
        if stack := error.get("stacktrace"):
            frames = []
            for frame in stack.get("frames", []):
                location = _pick(
                    frame, "module", "function", "lineno", "colno", "in_app"
                )
                if name := _code_filename(frame.get("filename")):
                    location["filename"] = name
                frames.append(location)
            entry["stacktrace"] = {"frames": frames}
        values.append(entry)
    if values:
        clean["exception"] = {"values": values}
    elif event.get("type") != "transaction":
        clean["message"] = (
            tags.get("log_event") or tags.get("error_code") or "Application error"
        )
        # Exception-free tool failures all have the same safe message. Group
        # only the structured dimensions, never a caller-supplied fingerprint.
        tool_log = contexts_out.get("log", {})
        if tool_log.get("event") == "tool_invocation_completed":
            dimensions = (tool_log.get("tool_name"), tool_log.get("error_code"))
            if all(isinstance(item, str) and item for item in dimensions):
                digest = hashlib.sha256(json.dumps(dimensions).encode()).hexdigest()
                clean["fingerprint"] = ["tool_invocation_completed", digest]
    crumbs = event.get("breadcrumbs") or {}
    if isinstance(crumbs, dict):
        clean["breadcrumbs"] = {
            "values": [
                safe
                for crumb in crumbs.get("values", [])
                if (safe := structure_sentry_breadcrumb(crumb, {}))
            ]
        }
    if event.get("type") == "transaction":
        clean["transaction"] = contexts_out.get("trace", {}).get("op", "runtime")
        clean["spans"] = [
            {
                **_pick(
                    span,
                    "span_id",
                    "parent_span_id",
                    "trace_id",
                    "op",
                    "start_timestamp",
                    "timestamp",
                    "status",
                    "origin",
                ),
                "data": technical_fields(span.get("data")),
            }
            for span in event.get("spans", [])
        ]
    return clean
