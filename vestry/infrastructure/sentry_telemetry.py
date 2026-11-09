"""Runtime-owned Sentry traces and complete structured diagnostic logs."""

from __future__ import annotations

import json
import logging
from collections.abc import AsyncIterator, Iterator, Mapping
from contextlib import asynccontextmanager, contextmanager
from contextvars import ContextVar
from typing import TYPE_CHECKING, Any
from uuid import NAMESPACE_URL, UUID, uuid5

import sentry_sdk
from sentry_sdk import logger as sentry_logger
from sentry_sdk.tracing import Span
from sqlalchemy.exc import SQLAlchemyError

from vestry.desktop.sentry import (
    diagnostic_message,
    diagnostic_user,
    diagnostic_value,
    exception_summary,
)
from vestry.infrastructure import telemetry_consent

if TYPE_CHECKING:
    from vestry.runtime.loop.models import TurnRequest


# An operation snapshot, reset on exit and inherited only by its child tasks.
# Never retain profiles across operations or put names in persisted run metadata.
_task_user: ContextVar[dict[str, str] | None] = ContextVar(
    "sentry_task_user", default=None
)


async def resolve_diagnostic_user(
    actor: object, *, refresh: bool = False
) -> dict[str, str] | None:
    """Resolve once per operation; workers refresh at each new job boundary."""
    identity = diagnostic_user(actor)
    inherited = _task_user.get()
    if not identity or not telemetry_consent.crash_reports_enabled():
        return identity
    if not refresh and inherited and inherited["id"] == identity["id"]:
        return inherited
    from vestry.application.services.profiles import ProfileService

    try:
        profile = await ProfileService().get_by_auth_user_id(identity["id"])
    except (SQLAlchemyError, OSError, TimeoutError):
        # A failed diagnostic lookup must not prevent the user's task.
        with diagnostic_user_scope(identity):
            logging.getLogger(__name__).warning(
                "Diagnostic profile lookup failed", exc_info=True
            )
        return identity
    if profile is None:
        return identity
    return diagnostic_user(profile.auth_user_id, profile.username, profile.display_name)


@contextmanager
def diagnostic_user_scope(
    identity: dict[str, str] | None,
) -> Iterator[sentry_sdk.Scope]:
    with sentry_sdk.isolation_scope() as scope:
        scope.clear_breadcrumbs()
        scope.set_user(identity)
        scope.set_tag("user_id", identity["id"] if identity else None)
        token = _task_user.set(identity)
        try:
            yield scope
        finally:
            _task_user.reset(token)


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


@asynccontextmanager
async def runtime_trace(request: TurnRequest) -> AsyncIterator[Span]:
    actor = request.metadata.get("user_id") or request.metadata.get("actor")
    with diagnostic_user_scope(await resolve_diagnostic_user(actor)) as scope:
        # A worker task can inherit a previous request/run scope. Establish this
        # run's own identity before starting concurrent provider and tool tasks.
        sentry_sdk.get_current_scope().set_conversation_id(request.session_id)
        scope.set_attribute("run_id", request.run_id)
        scope.set_attribute("session_id", request.session_id or "")
        scope.set_tag("run_id", request.run_id)
        scope.set_tag("session_id", request.session_id or "")
        scope.set_tag("runtime", "vestry_loop")
        scope.set_tag("provider", str(request.provider))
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
    # LoggingIntegration owns these as error events, with the original exception
    # and structured context. A second Logs copy bypasses error deduplication.
    if method in {"warning", "warn", "error", "exception", "critical", "fatal"}:
        return
    if not sentry_sdk.get_client().options.get("enable_logs"):
        return
    from vestry.orchestrator import runtime_context

    # Logs attributes are scalars. Preserve nested diagnostic fields as JSON.
    attributes = {}
    normalized = diagnostic_value(
        {key: value for key, value in event.items() if key not in {"event", "exc_info"}}
    )
    for key, converted in normalized.items():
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
