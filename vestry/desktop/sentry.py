"""SDK enrichment preserves diagnostic content and the original exception graph."""

from __future__ import annotations

import hashlib
import json
import math
import re
import traceback
from collections.abc import Mapping
from contextlib import suppress
from typing import Any
from uuid import UUID

import httpx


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


_CREDENTIAL_FIELDS = {
    "authorization",
    "proxyauthorization",
    "cookie",
    "setcookie",
    "apikey",
    "accesstoken",
    "refreshtoken",
    "password",
    "clientsecret",
}


def _credential_field(key: object) -> bool:
    return str(key).lower().replace("-", "").replace("_", "") in _CREDENTIAL_FIELDS


def diagnostic_value(value: Any, seen: set[int] | None = None) -> Any:
    """Preserve diagnostic content while excluding structured credentials."""
    if value is None or isinstance(value, (str, int, bool)):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else str(value)
    if isinstance(value, BaseException):
        return {
            "type": type(value).__name__,
            "message": str(value),
            "traceback": "".join(traceback.format_exception(value)),
        }
    if isinstance(value, (Mapping, list, tuple, set, frozenset)):
        if (
            isinstance(value, (list, tuple))
            and len(value) == 2
            and isinstance(value[0], str)
            and _credential_field(value[0])
        ):
            return [value[0], "[Filtered]"]
        seen = seen if seen is not None else set()
        if id(value) in seen:
            return "[Circular]"
        seen.add(id(value))
        result = (
            {
                str(key): "[Filtered]"
                if _credential_field(key)
                else diagnostic_value(item, seen)
                for key, item in value.items()
            }
            if isinstance(value, Mapping)
            else [diagnostic_value(item, seen) for item in value]
        )
        seen.remove(id(value))
        return result
    return str(value)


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
    if isinstance(exc, httpx.HTTPStatusError) and model is None:
        with suppress(httpx.RequestNotRead, ValueError):
            request_body = json.loads(exc.request.content)
            if isinstance(request_body, dict):
                model = request_body.get("model")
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


def diagnostic_message(event: Mapping[str, Any]) -> str:
    name = str(event.get("event", "runtime.log"))
    identity = [
        f"{key}={event[key]}"
        for key in ("tool_name", "action", "path", "stage", "error_code")
        if event.get(key) is not None
    ]
    reason = event.get("error_message") or event.get("error") or event.get("summary")
    exc_info = event.get("exc_info")
    if isinstance(exc_info, tuple) and isinstance(exc_info[1], BaseException):
        reason = exception_summary(exc_info[1])
    if name == "tool_invocation_completed" and event.get("kind") not in {
        "succeeded",
        "blocked",
        "deferred",
        "cancelled",
    }:
        name = f"{event.get('tool_name', 'Tool')} failed"
    return " | ".join([name, *([str(reason)] if reason else []), *identity])


def structure_sentry_breadcrumb(
    breadcrumb: dict[str, Any], hint: dict[str, Any]
) -> dict[str, Any]:
    record = hint.get("log_record")
    message = getattr(record, "msg", None)
    if isinstance(message, dict):
        breadcrumb["message"] = diagnostic_message(message)
        breadcrumb["data"] = diagnostic_value(
            {key: value for key, value in message.items() if key != "exc_info"}
        )
    return breadcrumb


def enrich_sentry_event(
    event: dict[str, Any], hint: dict[str, Any]
) -> dict[str, Any] | None:
    from vestry.infrastructure.telemetry_consent import crash_reports_enabled

    if not crash_reports_enabled():
        return None
    contexts = event.setdefault("contexts", {})
    tags = event.setdefault("tags", {})
    exc_info = hint.get("exc_info")
    chain = exception_tree(exc_info[1] if exc_info else None)
    details = []
    diagnosis: dict[str, Any] = {}
    failure = None
    failure_exception = None
    for path, exc in chain:
        if failure is None and getattr(exc, "vestry_failure", None) is not None:
            failure = exc.vestry_failure
            failure_exception = exc
        for key, value in _diagnosis(exc).items():
            diagnosis.setdefault(key, value)
        detail: dict[str, Any] = {
            "path": path,
            "type": type(exc).__name__,
            "message": str(exc),
            "module": type(exc).__module__,
            "attributes": diagnostic_value(
                {
                    key: value
                    for key, value in vars(exc).items()
                    if key != "vestry_failure"
                }
            ),
            "traceback": "".join(traceback.format_exception(exc, chain=False)),
            "suppress_context": exc.__suppress_context__,
        }
        if getattr(exc, "__notes__", None):
            detail["notes"] = list(exc.__notes__)
        request = getattr(exc, "_request", None)
        if isinstance(exc, (httpx.HTTPStatusError, httpx.RequestError)) and request:
            detail.update(
                method=request.method,
                url=str(request.url),
                request_headers=dict(request.headers),
            )
            with suppress(httpx.RequestNotRead):
                body = request.content.decode("utf-8", errors="replace")
                try:
                    detail["request_body"] = json.loads(body)
                except ValueError:
                    detail["request_body"] = body
        if isinstance(exc, httpx.HTTPStatusError):
            detail.update(
                method=exc.request.method,
                url=str(exc.request.url),
                http_status=exc.response.status_code,
                response_headers=dict(exc.response.headers),
                provider_request_id=exc.response.headers.get("x-request-id")
                or exc.response.headers.get("request-id"),
                retry_after=exc.response.headers.get("retry-after"),
            )
            with suppress(httpx.ResponseNotRead):
                try:
                    detail["api_error"] = exc.response.json()
                except ValueError:
                    detail["api_error"] = exc.response.text
        errors = getattr(exc, "errors", None)
        if callable(errors):
            detail["validation_issues"] = diagnostic_value(errors())
        details.append(detail)
    if details:
        contexts["exception_details"] = {"exceptions": details}
    log_record = hint.get("log_record")
    log_message = getattr(log_record, "msg", None)
    if isinstance(log_message, dict):
        payload = {
            key: value for key, value in log_message.items() if key != "exc_info"
        }
        contexts["log"] = diagnostic_value(payload)
        event["logentry"] = {
            "message": str(log_message.get("event", log_record.name)),
            "formatted": diagnostic_message(log_message),
        }
        for key in (
            "run_id",
            "session_id",
            "stage",
            "path",
            "user_id",
            "request_id",
            "tool_name",
            "action",
            "call_id",
            "tool_ref",
            "provider_turn",
            "error_code",
            "kind",
            "provider",
            "model",
            "job_id",
            "response_id",
        ):
            if isinstance(log_message.get(key), (str, int)):
                tags[key] = log_message[key]
        tags["log_event"] = str(log_message.get("event", log_record.name))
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
        for key, value in contexts["run"].items():
            if key in {"provider", "model"}:
                tags.setdefault("runtime_" + key, value)
            tags.setdefault(key, value)
    for key, value in diagnosis.items():
        if key == "error_code":
            tags.setdefault(key, value)
            tags["cause_error_code"] = value
        else:
            tags[key] = value
    if failure is not None:
        from sentry_sdk.attachments import Attachment

        reproduction = diagnostic_value(failure)
        for key in ("request_id", "user_id", "session_id", "run_id"):
            if reproduction["identity"].get(key) is None and tags.get(key) is not None:
                reproduction["identity"][key] = tags[key]
        # Stored record JSON is encoded once inside the diagnostic JSON. Apply
        # the existing credential scrubber to that known storage field too.
        inputs = reproduction["inputs"]
        encoded_values = []
        if "payload_json" in inputs:
            encoded_values.append((inputs, "payload_json"))
        encoded_values.extend((row, "payload") for row in inputs.get("rows", []))
        redacted = reproduction["inputs"] != failure["inputs"]
        for container, key in encoded_values:
            raw_value = container.get(key)
            if not isinstance(raw_value, str):
                continue
            try:
                decoded = json.loads(raw_value)
            except ValueError:
                continue  # Preserve invalid JSON verbatim for decoder replay.
            scrubbed = diagnostic_value(decoded)
            if scrubbed != decoded:
                container[key] = json.dumps(scrubbed, ensure_ascii=False)
                redacted = True
        reproduction.update(
            version=1,
            release=event.get("release"),
            build_sha=tags.get("business_source_sha") or tags.get("build_sha"),
            credentials_redacted=redacted,
            expected_exception={
                "type": type(failure_exception).__name__,
                "message": str(failure_exception),
            },
        )
        raw = json.dumps(reproduction, ensure_ascii=False).encode()
        filename = "vestry-reproduction.json"
        hint.setdefault("attachments", []).append(
            Attachment(bytes=raw, filename=filename, content_type="application/json")
        )
        contexts["failure"] = {
            "operation": failure["operation"],
            **reproduction["identity"],
            "reproduction": {
                "filename": filename,
                "bytes": len(raw),
                "sha256": hashlib.sha256(raw).hexdigest(),
                "credentials_redacted": redacted,
            },
        }
        tags["failure_operation"] = failure["operation"]
        for key, value in reproduction["identity"].items():
            if isinstance(value, (str, int)):
                tags.setdefault(key, value)
    actor = run_context["user_id"] or tags.get("user_id")
    if actor:
        identity = diagnostic_user(actor)
        if identity is None or (event.get("user") or {}).get("id") != identity["id"]:
            event["user"] = identity or {}
    contexts = diagnostic_value(contexts)
    event["contexts"] = contexts
    for key in ("request", "extra", "breadcrumbs"):
        if key in event:
            event[key] = diagnostic_value(event[key])
    # Attach the same context with structured credentials removed.
    # Keep the complete diagnostic document as a native attachment when large.
    if event.get("type") != "transaction" and (
        details or isinstance(log_message, dict)
    ):
        from sentry_sdk.attachments import Attachment

        raw = json.dumps(contexts, ensure_ascii=False).encode()
        if len(raw) > 16384:
            reference = {
                "filename": "vestry-diagnostics.json",
                "bytes": len(raw),
                "sha256": hashlib.sha256(raw).hexdigest(),
            }
            hint.setdefault("attachments", []).append(
                Attachment(
                    bytes=raw,
                    filename=reference["filename"],
                    content_type="application/json",
                )
            )
            contexts["diagnostic_attachment"] = reference
            if len(raw) > 512 * 1024:
                for key in ("log", "exception_details"):
                    if key in contexts:
                        contexts[key] = {"attachment": reference["filename"]}
    return event
