"""Bridge persisted Chat runtime events back into durable Automation state."""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol

from vestry.automation.models import AutomationRunResult
from vestry.automation.output import build_automation_run_result
from vestry.automation.service import AutomationNotFoundError
from vestry.automation.session_identity import is_automation_attempt_run_id
from vestry.ledger.tenancy import ledger_owner_scope
from vestry.logging import get_logger
from vestry.runtime.chat_run_events import ChatRunEventRecord
from vestry.runtime.contracts import RunCompletedEvent

logger = get_logger(__name__)


class AutomationLifecycleService(Protocol):
    async def touch_attempt(
        self,
        *,
        chat_run_id: str,
        now: datetime,
        lease_expires_at: datetime,
    ) -> bool: ...

    async def handle_chat_runtime_event(
        self,
        *,
        chat_run_id: str,
        event_type: str,
        error: str | None = None,
        retryable: bool = False,
        result: AutomationRunResult | None = None,
    ) -> Any: ...


def _event_error(event: dict[str, Any]) -> str | None:
    reason = event.get("reason")
    if isinstance(reason, str) and reason.strip():
        return reason.strip()
    raw_error = event.get("error")
    if isinstance(raw_error, str) and raw_error.strip():
        return raw_error.strip()
    if isinstance(raw_error, dict):
        message = raw_error.get("message")
        if isinstance(message, str) and message.strip():
            return message.strip()
    return None


def _event_retryable(event: dict[str, Any]) -> bool:
    raw_error = event.get("error")
    if not isinstance(raw_error, dict):
        return False
    retryable = raw_error.get("retryable")
    return retryable if isinstance(retryable, bool) else False


def build_automation_event_listener(
    service: AutomationLifecycleService,
) -> Callable[[ChatRunEventRecord], Awaitable[None]]:
    """Return a lifecycle sink for persisted Automation Chat activity."""

    # Preserve lifecycle ordering when one projection fails. SessionActor must
    # still persist and broadcast later Chat events, so the bridge latches the
    # earliest failed lifecycle record and refuses to project a later terminal
    # past it. The Automation heartbeat replays persisted lifecycle records in
    # sequence and clears the latch once this exact record succeeds.
    blocked_lifecycle_seq: dict[str, int] = {}

    async def _listener(record: ChatRunEventRecord) -> None:
        if not is_automation_attempt_run_id(record.run_id):
            return
        event_type = record.event.get("event")
        lifecycle_event = event_type
        lifecycle_error = _event_error(record.event)
        terminal_or_pause_events = {
            "run_completed",
            "run_interrupted",
            "run_failed",
            "tool_permission_request",
        }
        is_lifecycle_event = lifecycle_event in terminal_or_pause_events
        blocked_seq = blocked_lifecycle_seq.get(record.run_id)
        if (
            is_lifecycle_event
            and blocked_seq is not None
            and blocked_seq != record.global_seq
        ):
            raise RuntimeError(
                "Automation lifecycle projection is waiting for an earlier event"
            )
        try:
            with ledger_owner_scope(record.user_id):
                if lifecycle_event in terminal_or_pause_events:
                    if lifecycle_event in {"run_interrupted", "run_failed"}:
                        await service.handle_chat_runtime_event(
                            chat_run_id=record.run_id,
                            event_type=lifecycle_event,
                            error=(
                                lifecycle_error
                                if lifecycle_event == "run_failed"
                                else None
                            ),
                            retryable=(
                                _event_retryable(record.event)
                                if lifecycle_event == "run_failed"
                                else False
                            ),
                        )
                    elif lifecycle_event == "run_completed":
                        terminal = RunCompletedEvent.model_validate_json(
                            json.dumps(record.event)
                        )
                        await service.handle_chat_runtime_event(
                            chat_run_id=record.run_id,
                            event_type=lifecycle_event,
                            result=build_automation_run_result(
                                terminal.output.document,
                                publication=terminal.output.publication,
                            ),
                        )
                    else:
                        await service.handle_chat_runtime_event(
                            chat_run_id=record.run_id,
                            event_type=lifecycle_event,
                            error=lifecycle_error,
                        )
            if is_lifecycle_event and blocked_seq == record.global_seq:
                blocked_lifecycle_seq.pop(record.run_id, None)
        except AutomationNotFoundError:
            # The Automation may have been hard-deleted while its Chat task was
            # finishing. Its standard Chat history is intentionally retained.
            blocked_lifecycle_seq.pop(record.run_id, None)
            return
        except Exception as exc:
            if is_lifecycle_event:
                blocked_lifecycle_seq.setdefault(record.run_id, record.global_seq)
            logger.warning(
                "automation_chat_event_update_failed",
                chat_run_id=record.run_id,
                event_type=event_type,
                error=str(exc),
            )
            raise

    return _listener


def build_automation_heartbeat(
    service: AutomationLifecycleService,
    *,
    clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    lease_duration: timedelta = timedelta(minutes=5),
) -> Callable[..., Awaitable[bool]]:
    """Build the owner-scoped keepalive used from dispatch until terminal state."""

    async def _heartbeat(*, chat_run_id: str, user_id: str) -> bool:
        now = clock().astimezone(UTC)
        with ledger_owner_scope(user_id):
            return bool(
                await service.touch_attempt(
                    chat_run_id=chat_run_id,
                    now=now,
                    lease_expires_at=now + lease_duration,
                )
            )

    return _heartbeat


__all__ = ["build_automation_event_listener", "build_automation_heartbeat"]
