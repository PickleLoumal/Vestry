"""Bridge persisted Chat runtime events back into durable Automation state."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol

from vestry.automation.service import AutomationNotFoundError
from vestry.ledger.tenancy import ledger_owner_scope
from vestry.logging import get_logger
from vestry.runtime.chat_run_events import ChatRunEventRecord

logger = get_logger(__name__)

_DREAM_TOOL_NAME = "memory_dream_consolidate"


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


def build_automation_event_listener(
    service: AutomationLifecycleService,
    *,
    clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    lease_duration: timedelta = timedelta(minutes=5),
) -> Callable[[ChatRunEventRecord], Awaitable[None]]:
    """Return a lifecycle sink for persisted Automation Chat activity."""

    # Preserve lifecycle ordering when one projection fails. SessionActor must
    # still persist and broadcast later Chat events, so the bridge latches the
    # earliest failed lifecycle record and refuses to project a later terminal
    # past it. The Automation heartbeat replays persisted lifecycle records in
    # sequence and clears the latch once this exact record succeeds.
    blocked_lifecycle_seq: dict[str, int] = {}

    async def _listener(record: ChatRunEventRecord) -> None:
        if not record.run_id.startswith("automation-attempt:"):
            return
        event_type = record.event.get("event")
        lifecycle_event = event_type
        lifecycle_error = _event_error(record.event)
        if (
            event_type == "tool_result"
            and record.event.get("tool_name") == _DREAM_TOOL_NAME
            and record.event.get("status") == "error"
        ):
            # Tool boundaries intentionally turn handler exceptions into an
            # error result so the Chat agent may continue. Dream is also a
            # durable Automation outcome, however, so its consolidation error
            # must win before a later Chat run_completed event is projected.
            lifecycle_event = "run_failed"
            lifecycle_error = "Dream consolidation failed"
        terminal_or_pause_events = {
            "run_completed",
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
                    await service.handle_chat_runtime_event(
                        chat_run_id=record.run_id,
                        event_type=lifecycle_event,
                        error=lifecycle_error,
                    )
                else:
                    now = clock().astimezone(UTC)
                    await service.touch_attempt(
                        chat_run_id=record.run_id,
                        now=now,
                        lease_expires_at=now + lease_duration,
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
