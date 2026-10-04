"""Runtime-owned Sentry traces and complete structured diagnostic logs."""

from __future__ import annotations

import json
from collections.abc import Iterator, Mapping
from contextlib import contextmanager, suppress
from typing import TYPE_CHECKING, Any
from uuid import NAMESPACE_URL, UUID, uuid5

import sentry_sdk
from sentry_sdk import logger as sentry_logger
from sentry_sdk.tracing import Span

from vestry.desktop.sentry import (
    diagnostic_message,
    diagnostic_value,
    exception_summary,
)
from vestry.infrastructure import telemetry_consent

if TYPE_CHECKING:
    from vestry.runtime.loop.models import TurnRequest


def runtime_trace_id(run_id: str) -> str:
    """Correlate resumed segments without persisting SDK state."""
    try:
        return UUID(run_id).hex
    except ValueError:
        return uuid5(NAMESPACE_URL, f"vestry:run:{run_id}").hex


def sample_runtime_trace(context: dict[str, Any]) -> float:
    # Runtime traces are complete for this small beta. Do not sample unrelated
    # background HTTP polling, or propagate diagnostic IDs to external providers.
    return float(
        telemetry_consent.crash_reports_enabled()
        and context.get("transaction_context", {}).get("op")
        in {
            "gen_ai.invoke_agent",
            "background.chat_suggestions",
            "background.memory",
        }
    )


@contextmanager
def runtime_trace(request: TurnRequest) -> Iterator[Span]:
    with sentry_sdk.isolation_scope() as scope:
        # A worker task can inherit a previous request/run scope. Establish this
        # run's own identity before starting concurrent provider and tool tasks.
        scope.clear_breadcrumbs()
        sentry_sdk.get_current_scope().set_conversation_id(request.session_id)
        scope.set_attribute("run_id", request.run_id)
        scope.set_attribute("session_id", request.session_id or "")
        scope.set_tag("run_id", request.run_id)
        scope.set_tag("session_id", request.session_id or "")
        scope.set_tag("runtime", "vestry_loop")
        scope.set_tag("provider", str(request.provider))
        actor = request.metadata.get("user_id") or request.metadata.get("actor")
        scope.set_user(None)
        if isinstance(actor, str):
            # Legacy development actor may contain a bearer credential.
            with suppress(ValueError):
                scope.set_user({"id": str(UUID(actor))})
        with sentry_sdk.start_transaction(
            name="invoke_agent Vestry",
            op="gen_ai.invoke_agent",
            source="task",
            trace_id=runtime_trace_id(request.run_id),
        ) as span:
            for key, value in {
                "gen_ai.operation.name": "invoke_agent",
                "gen_ai.agent.name": "Vestry",
                "gen_ai.conversation.id": request.session_id,
                "gen_ai.request.model": request.provider_model,
                "run_id": request.run_id,
                "session_id": request.session_id,
            }.items():
                if value is not None:
                    span.set_data(key, value)
            yield span


def emit_diagnostic_log(method: str, event: Mapping[str, Any]) -> None:
    """Bridge structlog once, before stdlib turns its dictionary into text."""
    if not sentry_sdk.get_client().options.get("enable_logs"):
        return
    from vestry.orchestrator import runtime_context

    # Logs attributes are scalars. Preserve nested diagnostic fields as JSON.
    attributes = {}
    for key, value in event.items():
        if key in {"event", "exc_info"}:
            continue
        converted = diagnostic_value(value)
        attributes[key] = (
            converted
            if isinstance(converted, (str, int, float, bool))
            else json.dumps(converted, ensure_ascii=False)
        )
    exc_info = event.get("exc_info")
    if isinstance(exc_info, tuple) and isinstance(exc_info[1], BaseException):
        attributes["exception"] = exception_summary(exc_info[1])
    for key, value in {
        "run_id": runtime_context.get_runtime_run_id(),
        "session_id": runtime_context.get_runtime_session_id(),
        "provider": runtime_context.get_runtime_provider(),
        "model": runtime_context.get_runtime_provider_model(),
    }.items():
        if value is not None:
            attributes.setdefault(key, value)
    level = {"warn": "warning", "exception": "error", "critical": "fatal"}.get(
        method, method
    )
    log = getattr(sentry_logger, level, sentry_logger.info)
    log(diagnostic_message(event), attributes=attributes)


def authorize_sentry_log(
    log: dict[str, Any], _hint: dict[str, Any]
) -> dict[str, Any] | None:
    return log if telemetry_consent.crash_reports_enabled() else None
