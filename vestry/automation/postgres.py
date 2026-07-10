"""PostgreSQL persistence for durable Automations using MemoryService's pool."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any
from uuid import UUID, uuid4

from vestry.automation.models import (
    Automation,
    AutomationAttemptContext,
    AutomationAttemptStatus,
    AutomationMemoryStatus,
    AutomationRun,
    AutomationRunAttempt,
    AutomationRunStatus,
    AutomationRunTrigger,
    AutomationStatus,
    ClaimedAutomationRun,
)
from vestry.automation.schedules import compute_next_run_at

if TYPE_CHECKING:
    from vestry.infrastructure.rag.memory import MemoryService


RETRY_BACKOFF_MINUTES = (1, 5, 15)


def _json_object(value: Any) -> dict[str, Any]:
    from vestry.infrastructure.rag.memory import MemoryService

    parsed = MemoryService._parse_jsonb(value)
    return dict(parsed) if isinstance(parsed, dict) else {}


def _json_array(value: Any) -> tuple[dict[str, Any], ...]:
    from vestry.infrastructure.rag.memory import MemoryService

    parsed = MemoryService._parse_jsonb(value)
    if not isinstance(parsed, list):
        return ()
    return tuple(dict(item) for item in parsed if isinstance(item, dict))


def _json_string_array(value: Any) -> tuple[str, ...]:
    from vestry.infrastructure.rag.memory import MemoryService

    parsed = MemoryService._parse_jsonb(value)
    if not isinstance(parsed, list):
        return ()
    return tuple(str(item) for item in parsed if isinstance(item, str) and item.strip())


def _automation_from_row(row: Any) -> Automation:
    return Automation(
        id=row["id"],
        user_id=str(row["user_id"]),
        name=str(row["name"]),
        instruction=str(row["instruction"]),
        status=AutomationStatus(str(row["status"])),
        schedule=_json_object(row["schedule"]),
        execution_config=_json_object(row["execution_config"]),
        grants=_json_array(row["grants"]),
        version=int(row["version"]),
        next_run_at=row["next_run_at"],
        consecutive_failures=int(row["consecutive_failures"]),
        pause_reason=row["pause_reason"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def _run_from_row(row: Any) -> AutomationRun:
    return AutomationRun(
        id=row["id"],
        automation_id=row["automation_id"],
        user_id=str(row["user_id"]),
        trigger=AutomationRunTrigger(str(row["trigger"])),
        status=AutomationRunStatus(str(row["status"])),
        occurrence_key=str(row["occurrence_key"]),
        scheduled_for=row["scheduled_for"],
        available_at=row["available_at"],
        instruction_snapshot=str(row["instruction_snapshot"]),
        config_snapshot=_json_object(row["config_snapshot"]),
        grants_snapshot=_json_array(row["grants_snapshot"]),
        definition_version=int(row["definition_version"]),
        attempt_count=int(row["attempt_count"]),
        coalesced_count=int(row["coalesced_count"]),
        reviewed_at=row["reviewed_at"],
        error=row["error"],
        lease_owner=row["lease_owner"],
        lease_expires_at=row["lease_expires_at"],
        started_at=row["started_at"],
        completed_at=row["completed_at"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def _attempt_from_row(row: Any) -> AutomationRunAttempt:
    return AutomationRunAttempt(
        id=row["id"],
        run_id=row["run_id"],
        user_id=str(row["user_id"]),
        attempt_no=int(row["attempt_no"]),
        chat_run_id=str(row["chat_run_id"]),
        session_id=str(row["session_id"]),
        status=AutomationAttemptStatus(str(row["status"])),
        lease_owner=str(row["lease_owner"]),
        lease_expires_at=row["lease_expires_at"],
        heartbeat_at=row["heartbeat_at"],
        error=row["error"],
        started_at=row["started_at"],
        completed_at=row["completed_at"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        memory_status=AutomationMemoryStatus(str(row["memory_status"])),
        memory_error=row["memory_error"],
        pending_memory_bullets=_json_string_array(row["pending_memory_bullets"]),
        memory_entry_at=row["memory_entry_at"],
    )


def _runs_with_attempts(
    run_rows: Any,
    attempt_rows: Any,
) -> list[AutomationRun]:
    grouped: dict[UUID, list[AutomationRunAttempt]] = {}
    for row in attempt_rows:
        attempt = _attempt_from_row(row)
        grouped.setdefault(attempt.run_id, []).append(attempt)
    return [
        replace(
            _run_from_row(row),
            attempts=tuple(grouped.get(row["id"], ())),
        )
        for row in run_rows
    ]


class PostgresAutomationStore:
    """Atomic persistence operations on the MemoryService PostgreSQL database."""

    def __init__(self, *, memory: MemoryService) -> None:
        self._memory = memory

    async def create_automation(self, automation: Automation) -> Automation:
        async with self._memory._connection() as conn:
            row = await conn.fetchrow(
                """
                INSERT INTO memory.automations (
                    id, user_id, name, instruction, status,
                    schedule, execution_config, grants, version, next_run_at,
                    consecutive_failures, pause_reason, created_at, updated_at
                ) VALUES (
                    $1, $2, $3, $4, $5,
                    $6::jsonb, $7::jsonb, $8::jsonb, $9, $10,
                    $11, $12, $13, $14
                )
                RETURNING *
                """,
                automation.id,
                automation.user_id,
                automation.name,
                automation.instruction,
                str(automation.status),
                json.dumps(automation.schedule),
                json.dumps(automation.execution_config),
                json.dumps(list(automation.grants)),
                automation.version,
                automation.next_run_at,
                automation.consecutive_failures,
                automation.pause_reason,
                automation.created_at,
                automation.updated_at,
            )
        return _automation_from_row(row)

    async def list_automations(self, *, user_id: str) -> list[Automation]:
        async with self._memory._connection() as conn:
            rows = await conn.fetch(
                """
                SELECT *
                FROM memory.automations
                WHERE user_id = $1
                ORDER BY created_at ASC, id ASC
                """,
                user_id,
            )
        return [_automation_from_row(row) for row in rows]

    async def get_automation(
        self,
        *,
        user_id: str,
        automation_id: UUID,
    ) -> Automation | None:
        async with self._memory._connection() as conn:
            row = await conn.fetchrow(
                """
                SELECT *
                FROM memory.automations
                WHERE id = $1 AND user_id = $2
                """,
                automation_id,
                user_id,
            )
        return _automation_from_row(row) if row is not None else None

    async def update_automation(
        self,
        automation: Automation,
        *,
        cancel_queued: bool = False,
    ) -> Automation:
        async with self._memory._connection() as conn, conn.transaction():
            row = await conn.fetchrow(
                """
                UPDATE memory.automations
                SET name = $3,
                    instruction = $4,
                    status = $5,
                    schedule = $6::jsonb,
                    execution_config = $7::jsonb,
                    grants = $8::jsonb,
                    version = $9,
                    next_run_at = $10,
                    consecutive_failures = $11,
                    pause_reason = $12,
                    updated_at = $13
                WHERE id = $1 AND user_id = $2
                RETURNING *
                """,
                automation.id,
                automation.user_id,
                automation.name,
                automation.instruction,
                str(automation.status),
                json.dumps(automation.schedule),
                json.dumps(automation.execution_config),
                json.dumps(list(automation.grants)),
                automation.version,
                automation.next_run_at,
                automation.consecutive_failures,
                automation.pause_reason,
                automation.updated_at,
            )
            if row is not None and cancel_queued:
                await conn.execute(
                    """
                    UPDATE memory.automation_runs
                    SET status = 'cancelled',
                        completed_at = $2,
                        lease_owner = NULL,
                        lease_expires_at = NULL,
                        error = 'definition updated before dispatch',
                        updated_at = $2
                    WHERE automation_id = $1 AND status = 'queued'
                    """,
                    automation.id,
                    automation.updated_at,
                )
        if row is None:
            raise LookupError(str(automation.id))
        return _automation_from_row(row)

    async def delete_automation(
        self,
        *,
        user_id: str,
        automation_id: UUID,
    ) -> bool:
        async with self._memory._connection() as conn:
            result = await conn.execute(
                """
                DELETE FROM memory.automations
                WHERE id = $1 AND user_id = $2
                """,
                automation_id,
                user_id,
            )
        return result == "DELETE 1"

    async def enqueue_run(self, run: AutomationRun) -> AutomationRun:
        async with self._memory._connection() as conn, conn.transaction():
            return await self._enqueue_run_on_connection(conn, run)

    async def _enqueue_run_on_connection(
        self,
        conn: Any,
        run: AutomationRun,
    ) -> AutomationRun:
        row = await conn.fetchrow(
                """
                INSERT INTO memory.automation_runs (
                    id, automation_id, user_id, trigger, status,
                    occurrence_key, scheduled_for, available_at,
                    instruction_snapshot, config_snapshot, grants_snapshot,
                    definition_version, attempt_count, coalesced_count,
                    created_at, updated_at
                ) VALUES (
                    $1, $2, $3, $4, $5,
                    $6, $7, $8,
                    $9, $10::jsonb, $11::jsonb,
                    $12, $13, $14, $15, $16
                )
                ON CONFLICT DO NOTHING
                RETURNING *
                """,
                run.id,
                run.automation_id,
                run.user_id,
                str(run.trigger),
                str(run.status),
                run.occurrence_key,
                run.scheduled_for,
                run.available_at,
                run.instruction_snapshot,
                json.dumps(run.config_snapshot),
                json.dumps(list(run.grants_snapshot)),
                run.definition_version,
                run.attempt_count,
                run.coalesced_count,
                run.created_at,
                run.updated_at,
        )
        if row is not None:
            return _run_from_row(row)

        # Re-materializing the same scheduled occurrence is idempotent. If the
        # definition changed before dispatch, however, refresh the still-queued
        # occurrence so a stale grant/config snapshot cannot survive the edit.
        row = await conn.fetchrow(
                """
                SELECT *
                FROM memory.automation_runs
                WHERE automation_id = $1 AND occurrence_key = $2
                FOR UPDATE
                """,
                run.automation_id,
                run.occurrence_key,
        )
        if row is not None:
            if (
                row["status"] == "queued"
                and int(row["definition_version"]) != run.definition_version
            ):
                refreshed = await conn.fetchrow(
                    """
                    UPDATE memory.automation_runs
                    SET scheduled_for = $2,
                        available_at = $3,
                        instruction_snapshot = $4,
                        config_snapshot = $5::jsonb,
                        grants_snapshot = $6::jsonb,
                        definition_version = $7,
                        updated_at = $8
                    WHERE id = $1 AND status = 'queued'
                    RETURNING *
                    """,
                    row["id"],
                    run.scheduled_for,
                    run.available_at,
                    run.instruction_snapshot,
                    json.dumps(run.config_snapshot),
                    json.dumps(list(run.grants_snapshot)),
                    run.definition_version,
                    run.updated_at,
                )
                if refreshed is not None:
                    return _run_from_row(refreshed)
            return _run_from_row(row)

        # A different manual/scheduled trigger arrived while a run was already
        # pending. Coalesce only into the same definition version. A queued run
        # from an older definition must be cancelled before inserting the new
        # snapshot, otherwise the claim-time version guard would discard both
        # the stale run and the newly coalesced trigger.
        row = await conn.fetchrow(
                """
                SELECT *
                FROM memory.automation_runs
                WHERE automation_id = $1 AND status = 'queued'
                ORDER BY created_at ASC
                LIMIT 1
                FOR UPDATE
                """,
                run.automation_id,
        )
        if row is None:
            raise RuntimeError("pending Automation run changed while coalescing")
        if int(row["definition_version"]) != run.definition_version:
            await conn.execute(
                """
                UPDATE memory.automation_runs
                SET status = 'cancelled',
                    completed_at = $2,
                    error = 'definition changed before enqueue',
                    updated_at = $2
                WHERE id = $1 AND status = 'queued'
                """,
                row["id"],
                run.updated_at,
            )
            return await self._enqueue_run_on_connection(conn, run)

        coalesced = await conn.fetchrow(
            """
            UPDATE memory.automation_runs
            SET coalesced_count = coalesced_count + 1,
                updated_at = $2
            WHERE id = $1 AND status = 'queued'
            RETURNING *
            """,
            row["id"],
            run.updated_at,
        )
        if coalesced is None:
            raise RuntimeError("pending Automation run changed while coalescing")
        return _run_from_row(coalesced)

    async def materialize_due_runs(
        self,
        *,
        now: datetime,
        user_id: str | None,
        limit: int,
    ) -> list[AutomationRun]:
        materialized: list[AutomationRun] = []
        async with self._memory._connection() as conn, conn.transaction():
            rows = await conn.fetch(
                """
                SELECT *
                FROM memory.automations
                WHERE status = 'active'
                  AND next_run_at IS NOT NULL
                  AND next_run_at <= $1
                  AND ($2::text IS NULL OR user_id = $2)
                ORDER BY next_run_at ASC, id ASC
                LIMIT $3
                FOR UPDATE SKIP LOCKED
                """,
                now,
                user_id,
                limit,
            )
            for row in rows:
                automation = _automation_from_row(row)
                scheduled_for = automation.next_run_at
                if scheduled_for is None:
                    continue
                run_id = uuid4()
                run = AutomationRun(
                    id=run_id,
                    automation_id=automation.id,
                    user_id=automation.user_id,
                    trigger=AutomationRunTrigger.SCHEDULED,
                    status=AutomationRunStatus.QUEUED,
                    occurrence_key=f"scheduled:{scheduled_for.isoformat()}",
                    scheduled_for=scheduled_for,
                    available_at=now,
                    instruction_snapshot=automation.instruction,
                    config_snapshot=dict(automation.execution_config),
                    grants_snapshot=tuple(
                        dict(grant) for grant in automation.grants
                    ),
                    definition_version=automation.version,
                    created_at=now,
                    updated_at=now,
                )
                materialized.append(
                    await self._enqueue_run_on_connection(conn, run)
                )
                # Advance from wall-clock `now`, not from the old occurrence.
                # This creates one catch-up run after downtime and skips a burst
                # of every missed interval.
                next_run_at = compute_next_run_at(automation.schedule, after=now)
                await conn.execute(
                    """
                    UPDATE memory.automations
                    SET next_run_at = $2, updated_at = $3
                    WHERE id = $1
                    """,
                    automation.id,
                    next_run_at,
                    now,
                )
        return materialized

    async def claim_next_run(
        self,
        *,
        now: datetime,
        lease_expires_at: datetime,
        worker_id: str,
        user_id: str | None,
    ) -> ClaimedAutomationRun | None:
        async with self._memory._connection() as conn, conn.transaction():
            await conn.execute(
                """
                UPDATE memory.automation_runs AS queued
                SET status = 'cancelled',
                    completed_at = $1,
                    lease_owner = NULL,
                    lease_expires_at = NULL,
                    error = 'definition changed before dispatch',
                    updated_at = $1
                FROM memory.automations AS definition
                WHERE queued.automation_id = definition.id
                  AND queued.status = 'queued'
                  AND ($2::text IS NULL OR queued.user_id = $2)
                  AND (
                      queued.definition_version <> definition.version
                      OR definition.status = 'completed'
                  )
                """,
                now,
                user_id,
            )
            candidate = await conn.fetchrow(
                """
                SELECT queued.*
                FROM memory.automation_runs AS queued
                JOIN memory.automations AS definition
                  ON definition.id = queued.automation_id
                WHERE queued.status = 'queued'
                  AND queued.available_at <= $1
                  AND ($2::text IS NULL OR queued.user_id = $2)
                  AND queued.definition_version = definition.version
                  AND definition.status <> 'completed'
                  AND (
                      queued.trigger = 'manual'
                      OR definition.status = 'active'
                  )
                  AND NOT EXISTS (
                      SELECT 1
                      FROM memory.automation_runs AS active
                      WHERE active.automation_id = queued.automation_id
                        AND active.status IN ('running', 'needs_approval')
                  )
                ORDER BY queued.available_at ASC, queued.created_at ASC
                LIMIT 1
                FOR UPDATE OF queued, definition SKIP LOCKED
                """,
                now,
                user_id,
            )
            if candidate is None:
                return None

            run_row = await conn.fetchrow(
                """
                UPDATE memory.automation_runs
                SET status = 'running',
                    attempt_count = attempt_count + 1,
                    lease_owner = $2,
                    lease_expires_at = $3,
                    started_at = COALESCE(started_at, $4),
                    error = NULL,
                    updated_at = $4
                WHERE id = $1 AND status = 'queued'
                RETURNING *
                """,
                candidate["id"],
                worker_id,
                lease_expires_at,
                now,
            )
            if run_row is None:
                return None

            attempt_id = uuid4()
            attempt_session_id = (
                f"automation:{run_row['automation_id']}:attempt:{attempt_id}"
            )
            attempt_row = await conn.fetchrow(
                """
                INSERT INTO memory.automation_run_attempts (
                    id, run_id, user_id, attempt_no, chat_run_id, session_id, status,
                    lease_owner, lease_expires_at, heartbeat_at,
                    started_at, created_at, updated_at
                ) VALUES (
                    $1, $2, $3, $4, $5, $6, 'running',
                    $7, $8, $9,
                    $9, $9, $9
                )
                RETURNING *
                """,
                attempt_id,
                run_row["id"],
                run_row["user_id"],
                run_row["attempt_count"],
                f"automation-attempt:{attempt_id}",
                attempt_session_id,
                worker_id,
                lease_expires_at,
                now,
            )
        return ClaimedAutomationRun(
            run=_run_from_row(run_row),
            attempt=_attempt_from_row(attempt_row),
        )

    async def list_runnable_user_ids(
        self,
        *,
        now: datetime,
        limit: int,
    ) -> list[str]:
        # This is the sole intentionally-unscoped scheduler query. The private
        # SECURITY DEFINER function returns owner identifiers only; every
        # subsequent table read/write occurs inside that owner's RLS scope.
        async with self._memory._connection() as conn:
            rows = await conn.fetch(
                """
                SELECT user_id
                FROM memory.list_runnable_automation_user_ids($1, $2)
                """,
                now,
                limit,
            )
        return [str(row["user_id"]) for row in rows]

    async def heartbeat_attempt(
        self,
        *,
        chat_run_id: str,
        worker_id: str,
        now: datetime,
        lease_expires_at: datetime,
    ) -> bool:
        async with self._memory._connection() as conn, conn.transaction():
            attempt = await conn.fetchrow(
                """
                UPDATE memory.automation_run_attempts
                SET heartbeat_at = $3,
                    lease_expires_at = $4,
                    updated_at = $3
                WHERE chat_run_id = $1
                  AND lease_owner = $2
                  AND status = 'running'
                RETURNING run_id
                """,
                chat_run_id,
                worker_id,
                now,
                lease_expires_at,
            )
            if attempt is None:
                return False
            await conn.execute(
                """
                UPDATE memory.automation_runs
                SET lease_expires_at = $2, updated_at = $3
                WHERE id = $1 AND status = 'running'
                """,
                attempt["run_id"],
                lease_expires_at,
                now,
            )
        return True

    async def touch_attempt(
        self,
        *,
        chat_run_id: str,
        now: datetime,
        lease_expires_at: datetime,
    ) -> bool:
        """Extend a running attempt from persisted Chat activity.

        The chat run id is globally unique and the caller is already inside the
        attempt owner's RLS scope, so the persisted event listener need not know
        which scheduler worker originally claimed the run.
        """
        async with self._memory._connection() as conn, conn.transaction():
            attempt = await conn.fetchrow(
                """
                UPDATE memory.automation_run_attempts
                SET heartbeat_at = $2,
                    lease_expires_at = $3,
                    updated_at = $2
                WHERE chat_run_id = $1
                  AND status = 'running'
                RETURNING run_id
                """,
                chat_run_id,
                now,
                lease_expires_at,
            )
            if attempt is None:
                return False
            await conn.execute(
                """
                UPDATE memory.automation_runs
                SET lease_expires_at = $2, updated_at = $3
                WHERE id = $1 AND status = 'running'
                """,
                attempt["run_id"],
                lease_expires_at,
                now,
            )
        return True

    async def get_attempt_context(
        self,
        *,
        chat_run_id: str,
    ) -> AutomationAttemptContext | None:
        async with self._memory._connection() as conn:
            attempt_row = await conn.fetchrow(
                """
                SELECT *
                FROM memory.automation_run_attempts
                WHERE chat_run_id = $1
                """,
                chat_run_id,
            )
            if attempt_row is None:
                return None
            run_row = await conn.fetchrow(
                "SELECT * FROM memory.automation_runs WHERE id = $1",
                attempt_row["run_id"],
            )
            if run_row is None:
                return None
            automation_row = await conn.fetchrow(
                "SELECT * FROM memory.automations WHERE id = $1",
                run_row["automation_id"],
            )
            if automation_row is None:
                return None
        return AutomationAttemptContext(
            automation=_automation_from_row(automation_row),
            run=_run_from_row(run_row),
            attempt=_attempt_from_row(attempt_row),
        )

    async def stage_memory_update(
        self,
        *,
        chat_run_id: str,
        bullets: tuple[str, ...],
        now: datetime,
    ) -> AutomationRunAttempt | None:
        async with self._memory._connection() as conn:
            row = await conn.fetchrow(
                """
                UPDATE memory.automation_run_attempts
                SET pending_memory_bullets = $2::jsonb,
                    memory_status = 'staged',
                    memory_error = NULL,
                    updated_at = $3
                WHERE chat_run_id = $1
                  AND status IN ('running', 'needs_approval')
                RETURNING *
                """,
                chat_run_id,
                json.dumps(list(bullets)),
                now,
            )
        return _attempt_from_row(row) if row is not None else None

    async def complete_attempt(
        self,
        *,
        chat_run_id: str,
        now: datetime,
    ) -> AutomationRun | None:
        async with self._memory._connection() as conn, conn.transaction():
            context = await conn.fetchrow(
                """
                SELECT attempt.id AS attempt_id,
                       attempt.status AS attempt_status,
                       run.id AS run_id,
                       run.automation_id
                FROM memory.automation_run_attempts AS attempt
                JOIN memory.automation_runs AS run ON run.id = attempt.run_id
                WHERE attempt.chat_run_id = $1
                FOR UPDATE OF attempt, run
                """,
                chat_run_id,
            )
            if context is None:
                return None
            if context["attempt_status"] not in {"running", "needs_approval"}:
                row = await conn.fetchrow(
                    "SELECT * FROM memory.automation_runs WHERE id = $1",
                    context["run_id"],
                )
                return _run_from_row(row) if row is not None else None

            await conn.execute(
                """
                UPDATE memory.automation_run_attempts
                SET status = 'succeeded',
                    completed_at = $2,
                    heartbeat_at = $2,
                    error = NULL,
                    memory_status = 'appended',
                    memory_error = NULL,
                    memory_entry_at = $2,
                    updated_at = $2
                WHERE id = $1
                """,
                context["attempt_id"],
                now,
            )
            run_row = await conn.fetchrow(
                """
                UPDATE memory.automation_runs
                SET status = 'succeeded',
                    completed_at = $2,
                    reviewed_at = NULL,
                    lease_owner = NULL,
                    lease_expires_at = NULL,
                    error = NULL,
                    updated_at = $2
                WHERE id = $1
                RETURNING *
                """,
                context["run_id"],
                now,
            )
            await conn.execute(
                """
                UPDATE memory.automations
                SET consecutive_failures = 0,
                    status = CASE
                        WHEN schedule->>'kind' = 'once' THEN 'completed'
                        ELSE status
                    END,
                    next_run_at = CASE
                        WHEN schedule->>'kind' = 'once' THEN NULL
                        ELSE next_run_at
                    END,
                    pause_reason = CASE
                        WHEN pause_reason = 'consecutive_failures' THEN NULL
                        ELSE pause_reason
                    END,
                    updated_at = $2
                WHERE id = $1
                """,
                context["automation_id"],
                now,
            )
        return _run_from_row(run_row)

    async def fail_attempt(
        self,
        *,
        chat_run_id: str,
        error: str,
        now: datetime,
        _only_if_expired: bool = False,
        retryable: bool = True,
        memory_status: AutomationMemoryStatus | None = None,
        memory_error: str | None = None,
    ) -> AutomationRun | None:
        async with self._memory._connection() as conn, conn.transaction():
            context = await conn.fetchrow(
                """
                SELECT attempt.id AS attempt_id,
                       attempt.status AS attempt_status,
                       attempt.lease_expires_at AS attempt_lease_expires_at,
                       run.*
                FROM memory.automation_run_attempts AS attempt
                JOIN memory.automation_runs AS run ON run.id = attempt.run_id
                WHERE attempt.chat_run_id = $1
                FOR UPDATE OF attempt, run
                """,
                chat_run_id,
            )
            if context is None:
                return None
            if (
                _only_if_expired
                and context["attempt_lease_expires_at"] > now
            ):
                return None
            if context["attempt_status"] not in {"running", "needs_approval"}:
                row = await conn.fetchrow(
                    "SELECT * FROM memory.automation_runs WHERE id = $1",
                    context["id"],
                )
                return _run_from_row(row) if row is not None else None

            await conn.execute(
                """
                UPDATE memory.automation_run_attempts
                SET status = 'failed',
                    completed_at = $2,
                    heartbeat_at = $2,
                    error = $3,
                    memory_status = COALESCE($4, memory_status),
                    memory_error = $5,
                    updated_at = $2
                WHERE id = $1
                """,
                context["attempt_id"],
                now,
                error,
                str(memory_status) if memory_status is not None else None,
                memory_error,
            )

            attempt_count = int(context["attempt_count"])
            if retryable and attempt_count <= len(RETRY_BACKOFF_MINUTES):
                pending = await conn.fetchrow(
                    """
                    UPDATE memory.automation_runs
                    SET status = 'cancelled',
                        completed_at = $3,
                        error = 'coalesced into retrying run',
                        updated_at = $3
                    WHERE automation_id = $1
                      AND id <> $2
                      AND status = 'queued'
                    RETURNING coalesced_count
                    """,
                    context["automation_id"],
                    context["id"],
                    now,
                )
                merged_count = 0
                if pending is not None:
                    merged_count = int(pending["coalesced_count"]) + 1
                available_at = now + timedelta(
                    minutes=RETRY_BACKOFF_MINUTES[attempt_count - 1]
                )
                run_row = await conn.fetchrow(
                    """
                    UPDATE memory.automation_runs
                    SET status = 'queued',
                        available_at = $2,
                        coalesced_count = coalesced_count + $3,
                        lease_owner = NULL,
                        lease_expires_at = NULL,
                        error = $4,
                        updated_at = $5
                    WHERE id = $1
                    RETURNING *
                    """,
                    context["id"],
                    available_at,
                    merged_count,
                    error,
                    now,
                )
                return _run_from_row(run_row)

            run_row = await conn.fetchrow(
                """
                UPDATE memory.automation_runs
                SET status = 'failed',
                    completed_at = $2,
                    reviewed_at = NULL,
                    lease_owner = NULL,
                    lease_expires_at = NULL,
                    error = $3,
                    updated_at = $2
                WHERE id = $1
                RETURNING *
                """,
                context["id"],
                now,
                error,
            )
            if context["trigger"] == "scheduled":
                automation_row = await conn.fetchrow(
                    """
                    UPDATE memory.automations
                    SET consecutive_failures = consecutive_failures + 1,
                        status = CASE
                            WHEN schedule->>'kind' = 'once' THEN 'paused'
                            WHEN consecutive_failures + 1 >= 3 THEN 'paused'
                            ELSE status
                        END,
                        next_run_at = CASE
                            WHEN schedule->>'kind' = 'once' THEN NULL
                            WHEN consecutive_failures + 1 >= 3 THEN NULL
                            ELSE next_run_at
                        END,
                        pause_reason = CASE
                            WHEN schedule->>'kind' = 'once'
                                THEN 'one_time_failed'
                            WHEN consecutive_failures + 1 >= 3
                                THEN 'consecutive_failures'
                            ELSE pause_reason
                        END,
                        updated_at = $2
                    WHERE id = $1
                    RETURNING status
                    """,
                    context["automation_id"],
                    now,
                )
                if (
                    automation_row is not None
                    and automation_row["status"] == "paused"
                ):
                    await conn.execute(
                        """
                        UPDATE memory.automation_runs
                        SET status = 'cancelled',
                            completed_at = $2,
                            error = 'automation paused after repeated failures',
                            updated_at = $2
                        WHERE automation_id = $1 AND status = 'queued'
                        """,
                        context["automation_id"],
                        now,
                    )
        return _run_from_row(run_row)

    async def recover_expired_leases(
        self,
        *,
        now: datetime,
        user_id: str | None,
        limit: int,
    ) -> list[AutomationRun]:
        async with self._memory._connection() as conn:
            rows = await conn.fetch(
                """
                SELECT chat_run_id
                FROM memory.automation_run_attempts
                WHERE status = 'running'
                  AND lease_expires_at <= $1
                  AND ($2::text IS NULL OR user_id = $2)
                ORDER BY lease_expires_at ASC, id ASC
                LIMIT $3
                """,
                now,
                user_id,
                limit,
            )
        recovered: list[AutomationRun] = []
        seen: set[UUID] = set()
        for row in rows:
            run = await self.fail_attempt(
                chat_run_id=str(row["chat_run_id"]),
                error="Automation lease expired",
                now=now,
                _only_if_expired=True,
            )
            if run is not None and run.id not in seen:
                recovered.append(run)
                seen.add(run.id)
        return recovered

    async def mark_needs_approval(
        self,
        *,
        chat_run_id: str,
        reason: str,
        now: datetime,
    ) -> AutomationRun | None:
        async with self._memory._connection() as conn, conn.transaction():
            context = await conn.fetchrow(
                """
                SELECT attempt.id AS attempt_id,
                       attempt.status AS attempt_status,
                       run.id AS run_id,
                       run.automation_id
                FROM memory.automation_run_attempts AS attempt
                JOIN memory.automation_runs AS run ON run.id = attempt.run_id
                WHERE attempt.chat_run_id = $1
                FOR UPDATE OF attempt, run
                """,
                chat_run_id,
            )
            if context is None:
                return None
            if context["attempt_status"] not in {"running", "needs_approval"}:
                row = await conn.fetchrow(
                    "SELECT * FROM memory.automation_runs WHERE id = $1",
                    context["run_id"],
                )
                return _run_from_row(row) if row is not None else None

            await conn.execute(
                """
                UPDATE memory.automation_run_attempts
                SET status = 'needs_approval',
                    heartbeat_at = $2,
                    error = $3,
                    updated_at = $2
                WHERE id = $1
                """,
                context["attempt_id"],
                now,
                reason,
            )
            run_row = await conn.fetchrow(
                """
                UPDATE memory.automation_runs
                SET status = 'needs_approval',
                    reviewed_at = NULL,
                    lease_owner = NULL,
                    lease_expires_at = NULL,
                    error = $2,
                    updated_at = $3
                WHERE id = $1
                RETURNING *
                """,
                context["run_id"],
                reason,
                now,
            )
            await conn.execute(
                """
                UPDATE memory.automations
                SET status = 'paused',
                    next_run_at = NULL,
                    pause_reason = 'needs_approval',
                    version = version + 1,
                    updated_at = $2
                WHERE id = $1
                """,
                context["automation_id"],
                now,
            )
        return _run_from_row(run_row)

    async def list_runs(
        self,
        *,
        user_id: str,
        automation_id: UUID,
    ) -> list[AutomationRun]:
        async with self._memory._connection() as conn:
            rows = await conn.fetch(
                """
                SELECT *
                FROM memory.automation_runs
                WHERE automation_id = $1 AND user_id = $2
                ORDER BY created_at DESC, id DESC
                """,
                automation_id,
                user_id,
            )
            attempts = await conn.fetch(
                """
                SELECT *
                FROM memory.automation_run_attempts
                WHERE user_id = $1 AND run_id = ANY($2::uuid[])
                ORDER BY attempt_no ASC
                """,
                user_id,
                [row["id"] for row in rows],
            ) if rows else []
        return _runs_with_attempts(rows, attempts)

    async def list_review_runs(
        self,
        *,
        user_id: str,
        unread_only: bool,
    ) -> list[AutomationRun]:
        async with self._memory._connection() as conn:
            rows = await conn.fetch(
                """
                SELECT *
                FROM memory.automation_runs
                WHERE user_id = $1
                  AND status IN ('needs_approval', 'succeeded', 'failed')
                  AND ($2::boolean = FALSE OR reviewed_at IS NULL)
                ORDER BY COALESCE(completed_at, updated_at) DESC, id DESC
                """,
                user_id,
                unread_only,
            )
            attempts = await conn.fetch(
                """
                SELECT *
                FROM memory.automation_run_attempts
                WHERE user_id = $1 AND run_id = ANY($2::uuid[])
                ORDER BY attempt_no ASC
                """,
                user_id,
                [row["id"] for row in rows],
            ) if rows else []
        return _runs_with_attempts(rows, attempts)

    async def mark_run_reviewed(
        self,
        *,
        user_id: str,
        run_id: UUID,
        now: datetime,
    ) -> AutomationRun | None:
        async with self._memory._connection() as conn:
            row = await conn.fetchrow(
                """
                UPDATE memory.automation_runs
                SET reviewed_at = $3, updated_at = $3
                WHERE id = $1 AND user_id = $2
                RETURNING *
                """,
                run_id,
                user_id,
                now,
            )
        return _run_from_row(row) if row is not None else None
