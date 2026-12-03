"""Embedded worker loop for claiming and dispatching chat-backed Automations."""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy.exc import TimeoutError as PoolTimeout

from vestry.attribution.tool_evidence import EvidenceObservation
from vestry.automation.models import AutomationRunTrigger
from vestry.automation.service import AutomationService
from vestry.ledger.tenancy import ledger_owner_scope
from vestry.logging import get_logger
from vestry.orchestrator.chat_model_modes import (
    expand_automation_provider_options,
    resolve_chat_model_mode_strict,
)

logger = get_logger(__name__)


@dataclass(frozen=True, slots=True)
class AutomationDispatchRequest:
    automation_id: UUID
    automation_run_id: UUID
    attempt_id: UUID
    chat_run_id: str
    session_id: str
    user_id: str
    instruction: str
    provider: str | None
    model: str | None
    options: Mapping[str, Any]
    web_search: bool
    skill_ids: tuple[str, ...]
    enabled_tool_names: tuple[str, ...]
    grant_snapshot: tuple[dict[str, Any], ...]
    trigger: AutomationRunTrigger
    scheduled_for: datetime | None
    trigger_evidence: tuple[EvidenceObservation, ...] = ()
    input_scope: Mapping[str, Any] | None = None
    automation_name: str = "Automation"
    attempt_no: int = 1
    started_at: datetime | None = None
    automation_kind: str = "user"
    prompt_revision: str | None = None


AutomationDispatcher = Callable[[AutomationDispatchRequest], Awaitable[bool]]


def _utc_now() -> datetime:
    return datetime.now(UTC)


class AutomationScheduler:
    """Small, lease-aware scheduler with an injected chat dispatcher."""

    def __init__(
        self,
        *,
        service: AutomationService,
        dispatcher: AutomationDispatcher,
        system_dispatcher: AutomationDispatcher | None = None,
        worker_id: str,
        user_id: str | None = None,
        clock: Callable[[], datetime] = _utc_now,
        lease_duration: timedelta = timedelta(minutes=5),
        poll_interval_seconds: float = 5.0,
        event_relay: Callable[[], Awaitable[int]] | None = None,
        max_dispatches_per_cycle: int = 32,
        dispatch_batch_delay_seconds: float = 0.0,
        online_user_ids: Callable[[], tuple[str, ...]] | None = None,
    ) -> None:
        self._service = service
        self._dispatcher = dispatcher
        self._system_dispatcher = system_dispatcher
        self._worker_id = worker_id
        self._user_id = user_id
        self._clock = clock
        self._lease_duration = lease_duration
        self._poll_interval_seconds = max(0.1, poll_interval_seconds)
        self._event_relay = event_relay
        self._max_dispatches_per_cycle = max(1, max_dispatches_per_cycle)
        self._dispatch_batch_delay_seconds = max(0.0, dispatch_batch_delay_seconds)
        self._wake_event = asyncio.Event()
        self._online_user_ids = online_user_ids

    def wake(self) -> None:
        """Interrupt the idle wait after an HTTP request enqueues manual work."""
        self._wake_event.set()

    async def run_once(
        self,
        *,
        relay_events: bool = True,
    ) -> AutomationDispatchRequest | None:
        now = self._clock().astimezone(UTC)
        if relay_events and self._event_relay is not None:
            await self._event_relay()
        online = self._online_user_ids() if self._online_user_ids is not None else None
        if online is not None and not online:
            return None
        if self._user_id is not None:
            owners = [self._user_id]
        else:
            owners = await self._service.list_runnable_user_ids(now=now)
        if online is not None:
            owners = [owner for owner in owners if owner in online]

        claimed = None
        for owner in owners:
            if (
                self._online_user_ids is not None
                and owner not in self._online_user_ids()
            ):
                continue
            with ledger_owner_scope(owner):
                await self._service.recover_expired_leases(
                    now=now,
                    user_id=owner,
                )
                await self._service.materialize_due_runs(
                    now=now,
                    user_id=owner,
                )
                claimed = await self._service.claim_next_run(
                    worker_id=self._worker_id,
                    user_id=owner,
                    now=now,
                    lease_expires_at=now + self._lease_duration,
                )
            if claimed is not None:
                break
        if claimed is None:
            return None

        config = claimed.run.config_snapshot
        try:
            raw_options = config.get("options")
            options = expand_automation_provider_options(
                raw_options if isinstance(raw_options, dict) else {},
                provider=_optional_text(config.get("provider")),
                model=_optional_text(config.get("model")),
            )
            profile = resolve_chat_model_mode_strict(options.get("mode"))
            request = AutomationDispatchRequest(
                automation_id=claimed.run.automation_id,
                automation_kind=claimed.automation_kind,
                input_scope=config.get("insight_scope"),
                automation_name=claimed.automation_name,
                attempt_no=claimed.attempt.attempt_no,
                started_at=claimed.attempt.started_at,
                automation_run_id=claimed.run.id,
                attempt_id=claimed.attempt.id,
                chat_run_id=claimed.attempt.chat_run_id,
                session_id=claimed.attempt.session_id,
                user_id=claimed.run.user_id,
                instruction=claimed.run.instruction_snapshot,
                prompt_revision=config.get("prompt_revision"),
                provider=profile.provider.value,
                model=profile.provider_model,
                options=options,
                web_search=bool(config.get("web_search", False)),
                skill_ids=_string_tuple(config.get("skill_ids")),
                enabled_tool_names=_string_tuple(config.get("enabled_tool_names")),
                grant_snapshot=tuple(
                    dict(grant) for grant in claimed.run.grants_snapshot
                ),
                trigger_evidence=claimed.run.trigger_evidence_snapshot,
                trigger=claimed.run.trigger,
                scheduled_for=claimed.run.scheduled_for,
            )
        except ValueError as exc:
            with ledger_owner_scope(claimed.run.user_id):
                await self._service.fail_attempt(
                    chat_run_id=claimed.attempt.chat_run_id,
                    error=f"Automation configuration error: {exc}",
                    now=now,
                    retryable=False,
                )
            return None
        accepted = False
        try:
            dispatcher = (
                self._system_dispatcher
                if claimed.automation_kind == "system"
                else self._dispatcher
            )
            if dispatcher is None:
                raise RuntimeError("System Automation executor is unavailable")
            accepted = bool(await dispatcher(request))
        except Exception as exc:
            with ledger_owner_scope(claimed.run.user_id):
                await self._service.fail_attempt(
                    chat_run_id=request.chat_run_id,
                    error=f"dispatcher error: {exc}",
                    now=now,
                )
            return request
        if not accepted:
            with ledger_owner_scope(claimed.run.user_id):
                await self._service.fail_attempt(
                    chat_run_id=request.chat_run_id,
                    error="dispatcher rejected Automation run",
                    now=now,
                )
        return request

    async def run_forever(self, *, stop: asyncio.Event) -> None:
        from vestry.desktop.lifecycle import admission
        from vestry.infrastructure.sentry_event_policy import recovered

        retry_delay = 0.0
        while not stop.is_set():
            self._wake_event.clear()
            dispatched = 0
            last_was_insight = False
            try:
                while dispatched < self._max_dispatches_per_cycle:
                    with admission.background_activity() as admitted:
                        if not admitted:
                            break
                        request = await self.run_once(relay_events=dispatched == 0)
                    if request is None:
                        break
                    last_was_insight = (
                        isinstance(request, AutomationDispatchRequest)
                        and request.automation_kind == "system"
                        and request.input_scope is not None
                    )
                    dispatched += 1
                    if stop.is_set():
                        break
            except Exception as exc:
                # A single failed pool checkout can recover on the next tick.
                # Preserve the first persistent failure and unexpected exceptions.
                transient = isinstance(
                    exc, (PoolTimeout, TimeoutError, ConnectionError)
                )
                log = (
                    logger.warning
                    if transient and not retry_delay
                    else logger.exception
                )
                log(
                    "automation_scheduler_tick_failed",
                    worker_id=self._worker_id,
                    error=str(exc),
                )
                retry_delay = max(
                    self._poll_interval_seconds, min(60.0, retry_delay * 2)
                )
                # Fresh work cannot make an exhausted pool healthy. Only shutdown
                # interrupts this delay; the next tick checks all queued work.
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(stop.wait(), timeout=retry_delay)
                continue
            if retry_delay and admitted:
                recovered("automation_scheduler_tick_failed")
                retry_delay = 0.0
            if stop.is_set():
                break
            if dispatched == self._max_dispatches_per_cycle:
                if last_was_insight or self._dispatch_batch_delay_seconds <= 0:
                    await asyncio.sleep(0)
                else:
                    with contextlib.suppress(TimeoutError):
                        await asyncio.wait_for(
                            stop.wait(),
                            timeout=self._dispatch_batch_delay_seconds,
                        )
                continue
            stop_task = asyncio.create_task(stop.wait())
            wake_task = asyncio.create_task(self._wake_event.wait())
            waiters = (stop_task, wake_task)
            try:
                await asyncio.wait(
                    waiters,
                    timeout=self._poll_interval_seconds,
                    return_when=asyncio.FIRST_COMPLETED,
                )
            finally:
                for task in waiters:
                    task.cancel()
                await asyncio.gather(*waiters, return_exceptions=True)
            if stop.is_set():
                break


def _optional_text(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    normalized = value.strip()
    return normalized or None


def _string_tuple(value: object) -> tuple[str, ...]:
    if not isinstance(value, (list, tuple)):
        return ()
    return tuple(
        text for item in value if isinstance(item, str) and (text := item.strip())
    )
