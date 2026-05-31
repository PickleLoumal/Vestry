from __future__ import annotations

import asyncio
import inspect
import json
from collections import defaultdict
from collections.abc import AsyncGenerator, Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from vestry.application.services.dream_models import (
    DreamRunEventItem,
    DreamRunSummary,
)
from vestry.config import Settings
from vestry.infrastructure.rag.curated import CuratedMemoryService
from vestry.infrastructure.rag.dream import DreamResult, DreamRunner
from vestry.infrastructure.rag.memory import MemoryService
from vestry.orchestrator.chat_model_modes import (
    coerce_chat_model_mode_id,
    resolve_chat_model_mode,
)
from vestry.orchestrator.langgraph.providers.base import ProviderRegistry

TERMINAL_DREAM_RUN_STATUSES = frozenset(
    {"applied", "no_op", "skipped", "error", "cancelled"}
)
ACTIVE_DREAM_RUN_STATUSES = frozenset({"queued", "running"})
TERMINAL_DREAM_RUN_EVENTS = frozenset({"run_completed", "run_failed", "run_cancelled"})


@dataclass(frozen=True, slots=True)
class DreamProgressEvent:
    event: str
    message: str
    phase: str | None = None
    payload: dict[str, Any] = field(default_factory=dict)


class DreamJobService:
    def __init__(
        self,
        *,
        memory: MemoryService,
        curated: CuratedMemoryService,
        provider_registry: ProviderRegistry | None = None,
        settings: Settings | None = None,
        runner_factory: Callable[..., Any] | None = None,
        stream_poll_interval_seconds: float = 0.25,
        stream_terminal_drain_seconds: float = 0.05,
    ) -> None:
        self._memory = memory
        self._curated = curated
        self._provider_registry = provider_registry
        self._settings = settings
        self._runner_factory = runner_factory
        self._stream_poll_interval_seconds = max(0.05, stream_poll_interval_seconds)
        self._stream_terminal_drain_seconds = max(0.01, stream_terminal_drain_seconds)
        self._subscribers: defaultdict[
            UUID,
            set[asyncio.Queue[None]],
        ] = defaultdict(set)

    async def create_run(
        self,
        *,
        user_id: str,
        force: bool,
        trigger: str,
        retry_of_run_id: UUID | str | None = None,
    ) -> DreamRunSummary:
        normalized_user_id = user_id.strip()
        if not normalized_user_id:
            raise ValueError("Dream run requires a user_id")
        retry_uuid = self._coerce_uuid(retry_of_run_id) if retry_of_run_id else None

        async with self._memory._connection() as conn, conn.transaction():
            await conn.execute("""
                LOCK TABLE rag_memory_dream_runs IN SHARE ROW EXCLUSIVE MODE
            """)
            active_row = await conn.fetchrow(
                """
                SELECT *
                FROM rag_memory_dream_runs
                WHERE user_id = $1 AND status IN ('queued', 'running')
                ORDER BY created_at DESC
                LIMIT 1
                """,
                normalized_user_id,
            )
            if active_row is not None:
                run = self._run_summary_from_row(active_row)
            else:
                run_row = await conn.fetchrow(
                    """
                    INSERT INTO rag_memory_dream_runs (
                        user_id,
                        trigger,
                        force,
                        retry_of_run_id,
                        status,
                        current_phase
                    ) VALUES ($1, $2, $3, $4, 'queued', 'queued')
                    RETURNING *
                    """,
                    normalized_user_id,
                    trigger,
                    force,
                    retry_uuid,
                )
                if run_row is None:
                    raise RuntimeError("Failed to create Dream run")
                return self._run_summary_from_row(run_row)

        await self.append_event(
            run.id,
            DreamProgressEvent(
                event="attached_existing_run",
                phase=run.current_phase,
                message="Attached to existing active Dream run",
                payload={
                    "requested_force": force,
                    "requested_trigger": trigger,
                    **(
                        {"retry_of_run_id": str(retry_uuid)}
                        if retry_uuid is not None
                        else {}
                    ),
                },
            ),
        )
        return run

    async def read_run(self, run_id: UUID | str) -> DreamRunSummary | None:
        run_uuid = self._coerce_uuid(run_id)
        async with self._memory._connection() as conn:
            row = await conn.fetchrow(
                "SELECT * FROM rag_memory_dream_runs WHERE id = $1",
                run_uuid,
            )
        return self._run_summary_from_row(row) if row is not None else None

    async def list_runs(
        self,
        *,
        user_id: str,
        limit: int = 50,
        status: str | None = None,
    ) -> list[DreamRunSummary]:
        safe_limit = max(1, min(int(limit), 200))
        async with self._memory._connection() as conn:
            if status is None:
                rows = await conn.fetch(
                    """
                    SELECT *
                    FROM rag_memory_dream_runs
                    WHERE user_id = $1
                    ORDER BY created_at DESC
                    LIMIT $2
                    """,
                    user_id,
                    safe_limit,
                )
            else:
                rows = await conn.fetch(
                    """
                    SELECT *
                    FROM rag_memory_dream_runs
                    WHERE user_id = $1 AND status = $2
                    ORDER BY created_at DESC
                    LIMIT $3
                    """,
                    user_id,
                    status,
                    safe_limit,
                )
        return [self._run_summary_from_row(row) for row in rows]

    async def append_event(
        self,
        run_id: UUID | str,
        progress: DreamProgressEvent,
    ) -> DreamRunEventItem:
        run_uuid = self._coerce_uuid(run_id)
        async with self._memory._connection() as conn, conn.transaction():
            event = await self._append_event_with_conn(conn, run_uuid, progress)
        self._notify_subscribers(run_uuid)
        return event

    async def execute_run(
        self,
        *,
        user_id: str,
        force: bool,
        trigger: str,
        retry_of_run_id: UUID | str | None = None,
        recent_session_summary: str | None = None,
    ) -> DreamRunSummary:
        """Create or attach to a run, claim it, execute it, and record history.

        ``create_run`` provides per-user single-flight reuse. The queued-to-running
        claim below is the execution guard: concurrent callers can all attach to
        the same active run, but only the caller that flips it to ``running`` is
        allowed to invoke ``DreamRunner``.
        """
        run = await self.create_run(
            user_id=user_id,
            force=force,
            trigger=trigger,
            retry_of_run_id=retry_of_run_id,
        )
        if not await self._claim_for_execution(run.id):
            return await self.read_run(run.id) or run

        terminal = _DreamTerminalAccumulator()

        async def progress(payload: dict[str, Any]) -> None:
            event = DreamProgressEvent(
                event=str(payload.get("event") or "progress"),
                phase=payload.get("phase"),
                message=str(payload.get("message") or "Dream run progressed"),
                payload=self._json_safe_dict(payload.get("payload") or {}),
            )
            terminal.observe(event)
            if event.event in TERMINAL_DREAM_RUN_EVENTS:
                return
            await self.append_event(run.id, event)

        try:
            runner = await self.build_runner_for_user(user_id=run.user_id)
            result = await runner.run(
                user_id=run.user_id,
                force=run.force,
                recent_session_summary=recent_session_summary,
                progress=progress,
                cancel_checker=self.cancel_checker(run.id),
            )
        except asyncio.CancelledError:
            await self.mark_terminal(
                run.id,
                status="cancelled",
                progress=DreamProgressEvent(
                    event="run_cancelled",
                    phase="complete",
                    message="Dream run cancelled",
                    payload={"reason": "task_cancelled"},
                ),
                current_phase="complete",
                gate_status=terminal.gate_status,
                gate_detail=terminal.gate_detail,
                sessions_since_last=terminal.sessions_since_last,
                inventory_size=terminal.inventory_size,
                profile_candidate_count=terminal.profile_candidate_count,
                validated_ops=terminal.validated_ops,
                usage=terminal.usage,
            )
            raise
        except Exception as exc:
            return (
                await self.mark_terminal(
                    run.id,
                    status="error",
                    progress=DreamProgressEvent(
                        event="run_failed",
                        phase="complete",
                        message="Dream run failed",
                        payload={"error": str(exc)},
                    ),
                    current_phase="complete",
                    error=str(exc),
                )
            )[0]

        status = self._terminal_status_from_result(result)
        terminal_progress = self._terminal_progress_for_result(status, result)
        completed, _event = await self.mark_terminal(
            run.id,
            status=status,
            progress=terminal_progress,
            current_phase="complete",
            gate_status=terminal.gate_status,
            gate_detail=terminal.gate_detail or result.reason,
            sessions_since_last=terminal.sessions_since_last,
            inventory_size=terminal.inventory_size,
            profile_candidate_count=terminal.profile_candidate_count,
            ops_proposed=result.ops_proposed,
            ops_applied=result.ops_applied,
            deleted_ids=list(result.deleted_ids),
            superseded_ids=list(result.superseded_ids),
            rewritten_ids=list(result.rewritten_ids),
            validated_ops=terminal.validated_ops,
            usage=terminal.usage,
            error=result.error if status == "error" else None,
        )
        return completed

    async def _claim_for_execution(self, run_id: UUID | str) -> bool:
        run_uuid = self._coerce_uuid(run_id)
        async with self._memory._connection() as conn:
            row = await conn.fetchrow(
                """
                UPDATE rag_memory_dream_runs
                SET status = 'running',
                    current_phase = 'running',
                    started_at = COALESCE(started_at, NOW()),
                    updated_at = NOW()
                WHERE id = $1 AND status = 'queued'
                RETURNING id
                """,
                run_uuid,
            )
        if row is not None:
            self._notify_subscribers(run_uuid)
        return row is not None

    async def build_runner_for_user(self, *, user_id: str) -> Any:
        mode_id = await self._dream_mode_for_user(user_id)
        mode = resolve_chat_model_mode(mode_id)
        return self._build_runner(
            provider=mode.provider,
            provider_model=mode.provider_model,
        )

    async def _dream_mode_for_user(self, user_id: str) -> str:
        getter = getattr(self._memory, "get_user_dream_preferences", None)
        if not callable(getter):
            return coerce_chat_model_mode_id(None)
        try:
            maybe_payload = getter(user_id)
            payload = (
                await maybe_payload
                if inspect.isawaitable(maybe_payload)
                else maybe_payload
            )
        except Exception:
            return coerce_chat_model_mode_id(None)
        if not isinstance(payload, dict):
            return coerce_chat_model_mode_id(None)
        return coerce_chat_model_mode_id(payload.get("mode") or payload.get("model"))

    def _build_runner(
        self,
        *,
        provider: object | None = None,
        provider_model: str | None = None,
    ) -> Any:
        if self._runner_factory is not None:
            return self._runner_factory(
                memory=self._memory,
                curated=self._curated,
                provider_registry=self._provider_registry,
                settings=self._settings,
                provider=provider,
                provider_model=provider_model,
            )
        if self._provider_registry is None or self._settings is None:
            raise RuntimeError("Dream runner is not configured")
        return DreamRunner(
            memory=self._memory,
            curated=self._curated,
            provider_registry=self._provider_registry,
            settings=self._settings,
            provider=provider,
            provider_model=provider_model,
        )

    @staticmethod
    def _terminal_status_from_result(result: DreamResult) -> str:
        if result.status == "skipped" and result.reason == "cancelled":
            return "cancelled"
        if result.status in TERMINAL_DREAM_RUN_STATUSES:
            return result.status
        return "error"

    @staticmethod
    def _terminal_progress_for_result(
        status: str,
        result: DreamResult,
    ) -> DreamProgressEvent:
        if status == "cancelled":
            return DreamProgressEvent(
                event="run_cancelled",
                phase="complete",
                message="Dream run cancelled",
                payload={"reason": result.reason or "cancelled"},
            )
        if status == "error":
            return DreamProgressEvent(
                event="run_failed",
                phase="complete",
                message="Dream run failed",
                payload={"error": result.error or result.reason or "unknown"},
            )
        return DreamProgressEvent(
            event="run_completed",
            phase="complete",
            message="Dream run completed",
            payload={
                "status": status,
                "reason": result.reason,
                "ops_proposed": result.ops_proposed,
                "ops_applied": result.ops_applied,
            },
        )

    async def mark_terminal(
        self,
        run_id: UUID | str,
        *,
        status: str,
        progress: DreamProgressEvent,
        current_phase: str | None = None,
        gate_status: str | None = None,
        gate_detail: str | None = None,
        sessions_since_last: int | None = None,
        inventory_size: int | None = None,
        profile_candidate_count: int | None = None,
        ops_proposed: int | None = None,
        ops_applied: int | None = None,
        deleted_ids: list[UUID] | None = None,
        superseded_ids: list[UUID] | None = None,
        rewritten_ids: list[UUID] | None = None,
        validated_ops: list[dict[str, Any]] | None = None,
        usage: dict[str, Any] | None = None,
        error: str | None = None,
    ) -> tuple[DreamRunSummary, DreamRunEventItem | None]:
        if status not in TERMINAL_DREAM_RUN_STATUSES:
            raise ValueError(f"Dream terminal status is invalid: {status}")

        run_uuid = self._coerce_uuid(run_id)
        async with self._memory._connection() as conn, conn.transaction():
            existing = await conn.fetchrow(
                """
                SELECT *
                FROM rag_memory_dream_runs
                WHERE id = $1
                FOR UPDATE
                """,
                run_uuid,
            )
            if existing is None:
                raise ValueError(f"Dream run not found: {run_uuid}")
            if existing["status"] in TERMINAL_DREAM_RUN_STATUSES:
                return self._run_summary_from_row(existing), None

            row = await conn.fetchrow(
                """
                UPDATE rag_memory_dream_runs
                SET status = $2,
                    current_phase = COALESCE($3, current_phase),
                    gate_status = COALESCE($4, gate_status),
                    gate_detail = COALESCE($5, gate_detail),
                    sessions_since_last = COALESCE($6, sessions_since_last),
                    inventory_size = COALESCE($7, inventory_size),
                    profile_candidate_count = COALESCE($8, profile_candidate_count),
                    ops_proposed = COALESCE($9, ops_proposed),
                    ops_applied = COALESCE($10, ops_applied),
                    deleted_ids = COALESCE($11::uuid[], deleted_ids),
                    superseded_ids = COALESCE($12::uuid[], superseded_ids),
                    rewritten_ids = COALESCE($13::uuid[], rewritten_ids),
                    validated_ops = COALESCE($14::jsonb, validated_ops),
                    usage = COALESCE($15::jsonb, usage),
                    error = COALESCE($16, error),
                    completed_at = COALESCE(completed_at, NOW()),
                    updated_at = NOW()
                WHERE id = $1
                RETURNING *
                """,
                run_uuid,
                status,
                current_phase,
                gate_status,
                gate_detail,
                sessions_since_last,
                inventory_size,
                profile_candidate_count,
                ops_proposed,
                ops_applied,
                deleted_ids,
                superseded_ids,
                rewritten_ids,
                json.dumps(validated_ops) if validated_ops is not None else None,
                json.dumps(self._json_safe_dict(usage)) if usage is not None else None,
                error,
            )
            if row is None:
                raise ValueError(f"Dream run not found: {run_uuid}")
            event = await self._append_event_with_conn(conn, run_uuid, progress)

        self._notify_subscribers(run_uuid)
        return self._run_summary_from_row(row), event

    async def _append_event_with_conn(
        self,
        conn: Any,
        run_id: UUID,
        progress: DreamProgressEvent,
    ) -> DreamRunEventItem:
        safe_payload = self._json_safe_dict(progress.payload)
        await conn.execute("""
            LOCK TABLE rag_memory_dream_run_events IN SHARE ROW EXCLUSIVE MODE
        """)
        row = await conn.fetchrow(
            """
            INSERT INTO rag_memory_dream_run_events (
                run_id,
                seq,
                event,
                phase,
                message,
                payload
            )
            SELECT
                $1,
                COALESCE(MAX(seq), 0) + 1,
                $2,
                $3,
                $4,
                $5::jsonb
            FROM rag_memory_dream_run_events
            WHERE run_id = $1
            RETURNING run_id, seq, event, phase, message, payload, created_at
            """,
            run_id,
            progress.event,
            progress.phase,
            progress.message,
            json.dumps(safe_payload),
        )
        if row is None:
            raise RuntimeError("Failed to append Dream run event")
        event = self._event_item_from_row(row)
        return event

    async def list_events(
        self,
        run_id: UUID | str,
        *,
        after_seq: int = 0,
        limit: int | None = None,
    ) -> list[DreamRunEventItem]:
        run_uuid = self._coerce_uuid(run_id)
        safe_after_seq = max(0, int(after_seq))
        async with self._memory._connection() as conn:
            if limit is None:
                rows = await conn.fetch(
                    """
                    SELECT run_id, seq, event, phase, message, payload, created_at
                    FROM rag_memory_dream_run_events
                    WHERE run_id = $1 AND seq > $2
                    ORDER BY seq ASC
                    """,
                    run_uuid,
                    safe_after_seq,
                )
            else:
                rows = await conn.fetch(
                    """
                    SELECT run_id, seq, event, phase, message, payload, created_at
                    FROM rag_memory_dream_run_events
                    WHERE run_id = $1 AND seq > $2
                    ORDER BY seq ASC
                    LIMIT $3
                    """,
                    run_uuid,
                    safe_after_seq,
                    max(1, int(limit)),
                )
        return [self._event_item_from_row(row) for row in rows]

    async def stream_events(
        self,
        run_id: UUID | str,
        *,
        after_seq: int = 0,
    ) -> AsyncGenerator[DreamRunEventItem, None]:
        run_uuid = self._coerce_uuid(run_id)
        cursor = max(0, int(after_seq))
        queue: asyncio.Queue[None] = asyncio.Queue(maxsize=1)
        self._subscribers[run_uuid].add(queue)
        try:
            while True:
                events, status = await self._events_after_with_status(run_uuid, cursor)
                for event in events:
                    cursor = event.seq
                    yield event
                if status is None or status in TERMINAL_DREAM_RUN_STATUSES:
                    async for event in self._final_terminal_drain(run_uuid, cursor):
                        cursor = event.seq
                        yield event
                    return
                try:
                    await asyncio.wait_for(
                        queue.get(),
                        timeout=self._stream_poll_interval_seconds,
                    )
                except TimeoutError:
                    continue
                while not queue.empty():
                    queue.get_nowait()
        finally:
            subscribers = self._subscribers.get(run_uuid)
            if subscribers is not None:
                subscribers.discard(queue)
                if not subscribers:
                    self._subscribers.pop(run_uuid, None)

    async def _final_terminal_drain(
        self,
        run_id: UUID,
        after_seq: int,
    ) -> AsyncGenerator[DreamRunEventItem, None]:
        await asyncio.sleep(self._stream_terminal_drain_seconds)
        for event in await self.list_events(run_id, after_seq=after_seq):
            yield event

    async def request_cancel(
        self,
        run_id: UUID | str,
        *,
        reason: str | None = None,
    ) -> DreamRunSummary:
        run_uuid = self._coerce_uuid(run_id)
        async with self._memory._connection() as conn, conn.transaction():
            existing = await conn.fetchrow(
                """
                SELECT *
                FROM rag_memory_dream_runs
                WHERE id = $1
                FOR UPDATE
                """,
                run_uuid,
            )
            if existing is None:
                raise ValueError(f"Dream run not found: {run_uuid}")
            if existing["status"] in TERMINAL_DREAM_RUN_STATUSES:
                return self._run_summary_from_row(existing)

            row = await conn.fetchrow(
                """
                UPDATE rag_memory_dream_runs
                SET cancel_requested_at = COALESCE(cancel_requested_at, NOW()),
                    cancel_reason = $2,
                    updated_at = NOW()
                WHERE id = $1
                RETURNING *
                """,
                run_uuid,
                reason,
            )
            if row is None:
                raise ValueError(f"Dream run not found: {run_uuid}")

            if existing["status"] == "running":
                if existing["cancel_requested_at"] is not None:
                    return self._run_summary_from_row(row)
                await self._append_event_with_conn(
                    conn,
                    run_uuid,
                    DreamProgressEvent(
                        event="cancel_requested",
                        phase="cancel",
                        message="Dream run cancellation requested",
                        payload={"reason": reason} if reason else {},
                    ),
                )
                self._notify_subscribers(run_uuid)
                return self._run_summary_from_row(row)

        cancelled, _event = await self.mark_terminal(
            run_uuid,
            status="cancelled",
            progress=DreamProgressEvent(
                event="run_cancelled",
                phase="complete",
                message="Dream run cancelled",
                payload={"reason": reason} if reason else {},
            ),
            current_phase="complete",
        )
        return cancelled

    def cancel_checker(self, run_id: UUID | str) -> Callable[[], Awaitable[bool]]:
        run_uuid = self._coerce_uuid(run_id)

        async def _check() -> bool:
            async with self._memory._connection() as conn:
                return bool(
                    await conn.fetchval(
                        """
                        SELECT cancel_requested_at IS NOT NULL
                        FROM rag_memory_dream_runs
                        WHERE id = $1
                        """,
                        run_uuid,
                    )
                )

        return _check

    async def _events_after_with_status(
        self,
        run_id: UUID,
        after_seq: int,
    ) -> tuple[list[DreamRunEventItem], str | None]:
        async with self._memory._connection() as conn:
            rows = await conn.fetch(
                """
                SELECT run_id, seq, event, phase, message, payload, created_at
                FROM rag_memory_dream_run_events
                WHERE run_id = $1 AND seq > $2
                ORDER BY seq ASC
                """,
                run_id,
                after_seq,
            )
            status = await conn.fetchval(
                "SELECT status FROM rag_memory_dream_runs WHERE id = $1",
                run_id,
            )
        return [self._event_item_from_row(row) for row in rows], status

    def _notify_subscribers(self, run_id: UUID) -> None:
        for queue in tuple(self._subscribers.get(run_id, ())):
            if not queue.full():
                queue.put_nowait(None)

    @staticmethod
    def _run_summary_from_row(row: Any) -> DreamRunSummary:
        data = dict(row)
        return DreamRunSummary(
            id=data["id"],
            user_id=data["user_id"],
            trigger=data["trigger"],
            force=data["force"],
            retry_of_run_id=data.get("retry_of_run_id"),
            status=data["status"],
            current_phase=data.get("current_phase"),
            gate_status=data.get("gate_status"),
            gate_detail=data.get("gate_detail"),
            sessions_since_last=data.get("sessions_since_last") or 0,
            inventory_size=data.get("inventory_size") or 0,
            profile_candidate_count=data.get("profile_candidate_count") or 0,
            ops_proposed=data.get("ops_proposed") or 0,
            ops_applied=data.get("ops_applied") or 0,
            deleted_ids=data.get("deleted_ids") or [],
            superseded_ids=data.get("superseded_ids") or [],
            rewritten_ids=data.get("rewritten_ids") or [],
            validated_ops=DreamJobService._jsonb_dict_list(data.get("validated_ops")),
            usage=DreamJobService._jsonb_dict(data.get("usage")),
            error=data.get("error"),
            cancel_requested_at=data.get("cancel_requested_at"),
            cancel_reason=data.get("cancel_reason"),
            started_at=data.get("started_at"),
            completed_at=data.get("completed_at"),
            created_at=data["created_at"],
            updated_at=data["updated_at"],
        )

    @staticmethod
    def _event_item_from_row(row: Any) -> DreamRunEventItem:
        data = dict(row)
        return DreamRunEventItem(
            run_id=data["run_id"],
            seq=data["seq"],
            event=data["event"],
            phase=data.get("phase"),
            message=data["message"],
            payload=DreamJobService._jsonb_dict(data.get("payload")),
            created_at=data["created_at"],
        )

    @staticmethod
    def _jsonb_dict(value: Any) -> dict[str, Any]:
        parsed = MemoryService._parse_jsonb(value)
        return parsed if isinstance(parsed, dict) else {}

    @staticmethod
    def _jsonb_dict_list(value: Any) -> list[dict[str, Any]]:
        parsed = MemoryService._parse_jsonb(value)
        if not isinstance(parsed, list):
            return []
        return [item for item in parsed if isinstance(item, dict)]

    @staticmethod
    def _json_safe_dict(value: dict[str, Any]) -> dict[str, Any]:
        try:
            return json.loads(json.dumps(value, default=str))
        except TypeError:
            return {}

    @staticmethod
    def _coerce_uuid(value: UUID | str) -> UUID:
        return value if isinstance(value, UUID) else UUID(str(value))


@dataclass(slots=True)
class _DreamTerminalAccumulator:
    gate_status: str | None = None
    gate_detail: str | None = None
    sessions_since_last: int | None = None
    inventory_size: int | None = None
    profile_candidate_count: int | None = None
    validated_ops: list[dict[str, Any]] | None = None
    usage: dict[str, Any] | None = None

    def observe(self, event: DreamProgressEvent) -> None:
        payload = event.payload
        if event.event == "gate_checked":
            self.gate_status = self._str_or_none(payload.get("status"))
            self.gate_detail = self._str_or_none(payload.get("detail"))
            self.sessions_since_last = self._int_or_none(
                payload.get("sessions_since_last")
            )
            self.inventory_size = self._int_or_none(payload.get("inventory_size"))
            self.profile_candidate_count = self._int_or_none(
                payload.get("profile_candidate_count")
            )
        elif event.event == "inventory_loaded":
            self.inventory_size = self._int_or_none(payload.get("memory_count"))
            self.profile_candidate_count = self._int_or_none(
                payload.get("profile_candidate_count")
            )
        elif event.event == "validated_ops":
            ops = payload.get("ops")
            if isinstance(ops, list):
                self.validated_ops = [op for op in ops if isinstance(op, dict)]
        elif event.event == "llm_completed":
            usage = payload.get("usage")
            if isinstance(usage, dict):
                self.usage = usage

    @staticmethod
    def _int_or_none(value: Any) -> int | None:
        try:
            return int(value)
        except (TypeError, ValueError):
            return None

    @staticmethod
    def _str_or_none(value: Any) -> str | None:
        return str(value) if value is not None else None


__all__ = [
    "ACTIVE_DREAM_RUN_STATUSES",
    "TERMINAL_DREAM_RUN_STATUSES",
    "DreamJobService",
    "DreamProgressEvent",
]
