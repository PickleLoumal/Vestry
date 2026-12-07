"""PostgreSQL persistence for durable Automations using RuntimeStore's pool."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import datetime, timedelta
from decimal import Decimal
from typing import TYPE_CHECKING, Any
from uuid import UUID, uuid4

from vestry.attribution.tool_evidence import EvidenceObservation
from vestry.automation.events import (
    AutomationDomainEvent,
    EventTriggerMatch,
    match_schedule_trigger_expression,
    match_trigger_expression,
)
from vestry.automation.models import (
    Automation,
    AutomationAttemptContext,
    AutomationAttemptStatus,
    AutomationInsightResult,
    AutomationMemoryStatus,
    AutomationRun,
    AutomationRunAttempt,
    AutomationRunResult,
    AutomationRunStatus,
    AutomationRunTrigger,
    AutomationStatus,
    ClaimedAutomationRun,
)
from vestry.automation.session_identity import (
    automation_attempt_run_id,
    automation_attempt_session_id,
)
from vestry.automation.triggers import (
    DEFAULT_COALESCE_SECONDS,
    compute_next_schedule_match,
    iter_event_nodes,
    trigger_history_requirements,
)

if TYPE_CHECKING:
    from vestry.infrastructure.runtime_store.store import RuntimeStore


RETRY_BACKOFF_MINUTES = (1, 5, 15)


def _json_object(value: Any) -> dict[str, Any]:
    from vestry.infrastructure.runtime_store.store import RuntimeStore

    parsed = RuntimeStore._parse_jsonb(value)
    return dict(parsed) if isinstance(parsed, dict) else {}


def _json_array(value: Any) -> tuple[dict[str, Any], ...]:
    from vestry.infrastructure.runtime_store.store import RuntimeStore

    parsed = RuntimeStore._parse_jsonb(value)
    if not isinstance(parsed, list):
        return ()
    return tuple(dict(item) for item in parsed if isinstance(item, dict))


def _json_string_array(value: Any) -> tuple[str, ...]:
    from vestry.infrastructure.runtime_store.store import RuntimeStore

    parsed = RuntimeStore._parse_jsonb(value)
    if not isinstance(parsed, list):
        return ()
    return tuple(str(item) for item in parsed if isinstance(item, str) and item.strip())


def _automation_run_result(
    value: Any,
) -> AutomationRunResult | AutomationInsightResult | None:
    from vestry.infrastructure.runtime_store.store import RuntimeStore

    parsed = RuntimeStore._parse_jsonb(value)
    if parsed is None:
        return None
    if parsed.get("schema_version") == 3:
        return AutomationInsightResult.model_validate(parsed)
    return AutomationRunResult.model_validate(parsed)


def _evidence_observation_array(value: Any) -> tuple[EvidenceObservation, ...]:
    from vestry.infrastructure.runtime_store.store import RuntimeStore

    parsed = RuntimeStore._parse_jsonb(value)
    if not isinstance(parsed, list):
        raise ValueError("trigger_evidence_snapshot must be a JSON array")
    return tuple(
        EvidenceObservation.model_validate_json(
            json.dumps(item, ensure_ascii=False, separators=(",", ":"))
        )
        for item in parsed
    )


def _serialize_evidence_observations(
    observations: tuple[EvidenceObservation, ...],
) -> str:
    return json.dumps(
        [item.model_dump(mode="json") for item in observations],
        ensure_ascii=False,
        separators=(",", ":"),
    )


def _event_from_row(row: Any) -> AutomationDomainEvent:
    return AutomationDomainEvent(
        id=row["id"],
        user_id=str(row["user_id"]),
        event_type=str(row["event_type"]),
        source_ref=str(row["source_ref"]),
        occurred_at=row["occurred_at"],
        payload=_json_object(row["payload"]),
    )


def _automation_from_row(row: Any) -> Automation:
    return Automation(
        id=row["id"],
        user_id=str(row["user_id"]),
        name=str(row["name"]),
        kind=str(row.get("kind", "user")),
        instruction=str(row["instruction"]),
        status=AutomationStatus(str(row["status"])),
        triggers=_json_object(row["triggers"]),
        meta=_json_object(row["meta"]),
        execution_config=_json_object(row["execution_config"]),
        grants=_json_array(row["grants"]),
        version=int(row["version"]),
        next_run_at=row["next_run_at"],
        consecutive_failures=int(row["consecutive_failures"]),
        pause_reason=row["pause_reason"],
        event_cursor_at=row["event_cursor_at"],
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
        trigger_evidence_snapshot=_evidence_observation_array(
            row["trigger_evidence_snapshot"]
        ),
        contributing_event_ids=_json_string_array(row["contributing_event_ids"]),
        definition_version=int(row["definition_version"]),
        attempt_count=int(row["attempt_count"]),
        coalesced_count=int(row["coalesced_count"]),
        error=row["error"],
        lease_owner=row["lease_owner"],
        lease_expires_at=row["lease_expires_at"],
        started_at=row["started_at"],
        completed_at=row["completed_at"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        result=_automation_run_result(row["result"]),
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


async def _read_page(conn, *, table, predicate, descending, scope, after, limit):
    # SQL fragments are fixed by the two callers. All request values are bound.
    direction, comparison = ("DESC", "<") if descending else ("ASC", ">")
    boundary = (
        f"($3::timestamptz IS NULL OR (created_at, id) {comparison} ($3, $4::uuid))"
    )
    source = f"FROM {table} WHERE {predicate}"
    params = (*scope, *(after or (None, None)))
    counts = await conn.fetchrow(
        f"SELECT count(*) AS total, count(*) FILTER (WHERE {boundary}) AS remaining {source}",
        *params,
    )
    rows = await conn.fetch(
        f"SELECT * {source} AND {boundary} ORDER BY created_at {direction}, id {direction} LIMIT $5",
        *params,
        limit,
    )
    return rows, counts["total"], counts["remaining"] > len(rows)


class PostgresAutomationStore:
    """Atomic persistence operations on the RuntimeStore PostgreSQL database."""

    def __init__(self, *, memory: RuntimeStore) -> None:
        self._memory = memory

    async def create_automation(self, automation: Automation) -> Automation:
        async with self._memory._connection() as conn:
            row = await conn.fetchrow(
                """
                INSERT INTO memory.automations (
                    id, user_id, name, instruction, status,
                    triggers, meta, execution_config, grants, version,
                    next_run_at, consecutive_failures, pause_reason,
                    event_cursor_at, created_at, updated_at, kind
                ) VALUES (
                    $1, $2, $3, $4, $5,
                    $6::jsonb, $7::jsonb, $8::jsonb, $9::jsonb, $10,
                    $11, $12, $13, $14, $15, $16, $17
                )
                RETURNING *
                """,
                automation.id,
                automation.user_id,
                automation.name,
                automation.instruction,
                str(automation.status),
                json.dumps(automation.triggers),
                json.dumps(automation.meta),
                json.dumps(automation.execution_config),
                json.dumps(list(automation.grants)),
                automation.version,
                automation.next_run_at,
                automation.consecutive_failures,
                automation.pause_reason,
                automation.event_cursor_at,
                automation.created_at,
                automation.updated_at,
                automation.kind,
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

    async def automation_page(self, *, user_id, query, after, limit):
        async with self._memory._transaction_connection(
            isolation="repeatable_read"
        ) as conn:
            rows, total, more = await _read_page(
                conn,
                table="memory.automations",
                predicate="""user_id = $1 AND kind = 'user'
                    AND (strpos(lower(name), lower($2)) > 0
                         OR strpos(lower(instruction), lower($2)) > 0)""",
                descending=False,
                scope=(user_id, query),
                after=after,
                limit=limit,
            )
            return [_automation_from_row(row) for row in rows], total, more

    async def run_page(self, *, user_id, automation_id, after, limit):
        async with self._memory._transaction_connection(
            isolation="repeatable_read"
        ) as conn:
            rows, total, more = await _read_page(
                conn,
                table="memory.automation_runs",
                predicate="user_id = $1 AND automation_id = $2",
                descending=True,
                scope=(user_id, automation_id),
                after=after,
                limit=limit,
            )
            return await self._runs_with_page_attempts(conn, rows, user_id), total, more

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
        expected_version: int,
        cancel_queued: bool = False,
    ) -> Automation:
        async with self._memory._connection() as conn, conn.transaction():
            row = await conn.fetchrow(
                """
                UPDATE memory.automations
                SET name = $3,
                    instruction = $4,
                    status = $5,
                    triggers = $6::jsonb,
                    meta = $7::jsonb,
                    execution_config = $8::jsonb,
                    grants = $9::jsonb,
                    version = $10,
                    next_run_at = $11,
                    consecutive_failures = $12,
                    pause_reason = $13,
                    event_cursor_at = $14,
                    updated_at = $15,
                    kind = $17
                WHERE id = $1 AND user_id = $2 AND version = $16
                RETURNING *
                """,
                automation.id,
                automation.user_id,
                automation.name,
                automation.instruction,
                str(automation.status),
                json.dumps(automation.triggers),
                json.dumps(automation.meta),
                json.dumps(automation.execution_config),
                json.dumps(list(automation.grants)),
                automation.version,
                automation.next_run_at,
                automation.consecutive_failures,
                automation.pause_reason,
                automation.event_cursor_at,
                automation.updated_at,
                expected_version,
                automation.kind,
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

    async def touch_projection(
        self,
        *,
        user_id: str,
        automation_id: UUID,
        updated_at: datetime,
    ) -> bool:
        """Checkpoint an external projection change in canonical state."""

        async with self._memory._connection() as conn:
            automation = await conn.fetchval(
                """
                UPDATE memory.automations
                SET updated_at = $3
                WHERE id = $1 AND user_id = $2
                RETURNING id
                """,
                automation_id,
                user_id,
                updated_at,
            )
        return automation is not None

    async def enqueue_run(self, run: AutomationRun) -> AutomationRun:
        async with self._memory._connection() as conn, conn.transaction():
            return await self._enqueue_run_on_connection(conn, run)

    async def ingest_event(self, event: AutomationDomainEvent) -> list[AutomationRun]:
        materialized: list[AutomationRun] = []
        async with self._memory._connection() as conn, conn.transaction():
            inserted = await conn.fetchval(
                """
                INSERT INTO memory.automation_events (
                    id, user_id, event_type, source_ref, occurred_at, payload
                ) VALUES ($1, $2, $3, $4, $5, $6::jsonb)
                ON CONFLICT (id) DO NOTHING
                RETURNING id
                """,
                event.id,
                event.user_id,
                event.event_type,
                event.source_ref,
                event.occurred_at,
                json.dumps(event.payload),
            )
            if inserted is None:
                return []
            rows = await conn.fetch(
                """
                SELECT *
                FROM memory.automations
                WHERE user_id = $1
                  AND status = 'active'
                  AND jsonb_path_exists(
                      triggers,
                      '$.** ? (@.kind == "event" && @.event_type == $event_type)',
                      jsonb_build_object('event_type', to_jsonb($2::text))
                  )
                ORDER BY id ASC
                -- Event receipt and matching commit together. Skipping a busy
                -- definition would acknowledge the event without admitting its
                -- run; an idempotent retry then cannot recover the lost match.
                FOR UPDATE
                """,
                event.user_id,
                event.event_type,
            )
            automations = [_automation_from_row(row) for row in rows]
            requirements_by_id = {
                automation.id: trigger_history_requirements(automation.triggers)
                for automation in automations
            }
            lookback_seconds = max(
                (item.lookback_seconds for item in requirements_by_id.values()),
                default=0,
            )
            if lookback_seconds > 0:
                event_types = sorted(
                    {
                        event_type
                        for item in requirements_by_id.values()
                        for event_type in item.event_types
                    }
                )
                history_rows = await conn.fetch(
                    """
                    SELECT id, user_id, event_type, source_ref, occurred_at, payload
                    FROM memory.automation_events
                    WHERE user_id = $1
                      AND event_type = ANY($2::text[])
                      AND occurred_at >= $3::timestamptz
                          - make_interval(secs => $4)
                      AND occurred_at <= $3::timestamptz
                    ORDER BY occurred_at ASC, id ASC
                    """,
                    event.user_id,
                    event_types,
                    event.occurred_at,
                    lookback_seconds,
                )
                history = [_event_from_row(row) for row in history_rows]
            else:
                history = [event]

            for automation in automations:
                requirements = requirements_by_id[automation.id]
                history_floor = max(
                    event.occurred_at
                    - timedelta(seconds=requirements.lookback_seconds),
                    automation.event_cursor_at
                    or automation.created_at
                    or event.occurred_at,
                )
                # Definition updates (including pause/resume) establish a new
                # event cursor. Events observed while paused stay in the
                # generic log but cannot satisfy this Automation after resume.
                eligible_history = [
                    candidate
                    for candidate in history
                    if candidate.event_type in requirements.event_types
                    and candidate.occurred_at >= history_floor
                ]
                matched = match_trigger_expression(
                    automation.triggers,
                    current=event,
                    history=eligible_history,
                )
                if matched is None:
                    continue
                delivery = await conn.fetchval(
                    """
                    INSERT INTO memory.automation_event_deliveries (
                        automation_id, event_id, matched_at
                    ) VALUES ($1, $2, $3)
                    ON CONFLICT DO NOTHING
                    RETURNING event_id
                    """,
                    automation.id,
                    event.id,
                    event.occurred_at,
                )
                if delivery is None:
                    continue
                coalesce_seconds = max(
                    (
                        int(node.get("coalesce_seconds", DEFAULT_COALESCE_SECONDS))
                        for node in iter_event_nodes(automation.triggers)
                        if node.get("event_type") == event.event_type
                    ),
                    default=DEFAULT_COALESCE_SECONDS,
                )
                run_id = uuid4()
                from vestry.automation.insights import insight_definition

                definition = insight_definition(automation.user_id, automation.id)
                config = dict(automation.execution_config)
                if definition is not None and definition.key == "daily_transactions":
                    config["insight_scope"] = {"date": event.payload["date"]}
                run = await self._enqueue_run_on_connection(
                    conn,
                    AutomationRun(
                        id=run_id,
                        automation_id=automation.id,
                        user_id=automation.user_id,
                        trigger=AutomationRunTrigger.EVENT,
                        status=AutomationRunStatus.QUEUED,
                        occurrence_key=f"event:{event.id}",
                        scheduled_for=None,
                        available_at=event.occurred_at
                        + timedelta(seconds=coalesce_seconds),
                        instruction_snapshot=automation.instruction,
                        config_snapshot=config,
                        grants_snapshot=automation.grants,
                        trigger_evidence_snapshot=matched.evidence_observations,
                        contributing_event_ids=matched.event_ids,
                        definition_version=automation.version,
                        created_at=event.occurred_at,
                        updated_at=event.occurred_at,
                    ),
                )
                await conn.execute(
                    """
                    UPDATE memory.automation_event_deliveries
                    SET run_id = $3
                    WHERE automation_id = $1 AND event_id = $2
                    """,
                    automation.id,
                    event.id,
                    run.id,
                )
                materialized.append(run)
        return materialized

    async def _enqueue_run_on_connection(
        self,
        conn: Any,
        run: AutomationRun,
    ) -> AutomationRun:
        from vestry.automation.insights import bind_insight_scope, insight_definition
        from vestry.automation.triggers import iter_schedule_nodes

        if insight_definition(run.user_id, run.automation_id) is not None:
            triggers = await conn.fetchval(
                "SELECT triggers FROM memory.automations WHERE id=$1 AND user_id=$2",
                run.automation_id,
                run.user_id,
            )
            schedules = iter_schedule_nodes(_json_object(triggers))
            run = bind_insight_scope(run, timezone=schedules[0]["schedule"]["timezone"])
        pending = await conn.fetchrow(
            """
            SELECT *
            FROM memory.automation_runs
            WHERE automation_id = $1 AND status = 'queued' AND trigger = $2
                AND config_snapshot->'insight_scope' IS NOT DISTINCT FROM $3::jsonb
            ORDER BY created_at DESC
            LIMIT 1
            FOR UPDATE
            """,
            run.automation_id,
            str(run.trigger),
            json.dumps(run.config_snapshot["insight_scope"])
            if run.config_snapshot.get("insight_scope")
            else None,
        )
        if pending is not None and pending["occurrence_key"] != run.occurrence_key:
            if int(pending["definition_version"]) != run.definition_version:
                await conn.execute(
                    """
                    UPDATE memory.automation_runs
                    SET status = 'cancelled', completed_at = $2,
                        error = 'definition changed before enqueue', updated_at = $2
                    WHERE id = $1 AND status = 'queued'
                    """,
                    pending["id"],
                    run.updated_at,
                )
            else:
                within_event_window = (
                    run.trigger == AutomationRunTrigger.EVENT
                    and pending["trigger"] == AutomationRunTrigger.EVENT.value
                    and run.created_at <= pending["available_at"]
                )
                same_scope = _json_object(pending["config_snapshot"]).get(
                    "insight_scope"
                ) == run.config_snapshot.get("insight_scope")
                same_trigger = pending["trigger"] == run.trigger.value and same_scope
                if same_trigger and (
                    run.trigger != AutomationRunTrigger.EVENT or within_event_window
                ):
                    coalesced = await self._coalesce_run(
                        conn,
                        run_id=pending["id"],
                        incoming=run,
                    )
                    if coalesced is not None:
                        return coalesced

        row = await conn.fetchrow(
            """
                INSERT INTO memory.automation_runs (
                    id, automation_id, user_id, trigger, status,
                    occurrence_key, scheduled_for, available_at,
                    instruction_snapshot, config_snapshot, grants_snapshot,
                    trigger_evidence_snapshot, contributing_event_ids,
                    definition_version, attempt_count, coalesced_count,
                    created_at, updated_at
                ) VALUES (
                    $1, $2, $3, $4, $5,
                    $6, $7, $8,
                    $9, $10::jsonb, $11::jsonb,
                    $12::jsonb, $13::jsonb,
                    $14, $15, $16, $17, $18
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
            _serialize_evidence_observations(run.trigger_evidence_snapshot),
            json.dumps(list(run.contributing_event_ids)),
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
            recover_bootstrap = (
                row["status"] == "cancelled"
                and row["error"] == "coalesced into retrying run"
                and run.occurrence_key.startswith("insight-bootstrap:")
                and run.config_snapshot.get("executor") == "insight-v1"
                and insight_definition(run.user_id, run.automation_id) is not None
            )
            if (
                row["status"] == "queued"
                and int(row["definition_version"]) != run.definition_version
            ) or recover_bootstrap:
                refreshed = await conn.fetchrow(
                    """
                    UPDATE memory.automation_runs
                    SET status = 'queued', error = NULL, completed_at = NULL,
                        scheduled_for = $2,
                        available_at = $3,
                        instruction_snapshot = $4,
                        config_snapshot = $5::jsonb,
                        grants_snapshot = $6::jsonb,
                        trigger_evidence_snapshot = $7::jsonb,
                        contributing_event_ids = $8::jsonb,
                        definition_version = $9,
                        updated_at = $10
                    WHERE id = $1 AND status IN ('queued', 'cancelled')
                    RETURNING *
                    """,
                    row["id"],
                    run.scheduled_for,
                    run.available_at,
                    run.instruction_snapshot,
                    json.dumps(run.config_snapshot),
                    json.dumps(list(run.grants_snapshot)),
                    _serialize_evidence_observations(run.trigger_evidence_snapshot),
                    json.dumps(list(run.contributing_event_ids)),
                    run.definition_version,
                    run.updated_at,
                )
                if refreshed is not None:
                    return _run_from_row(refreshed)
            return _run_from_row(row)

        # The only uniqueness constraint at this point is
        # (automation_id, occurrence_key). ON CONFLICT waits for concurrent
        # writers, so the matching row must be visible to this statement.
        raise RuntimeError("Automation occurrence conflicted without a stored run")

    @staticmethod
    async def _coalesce_run(
        conn: Any,
        *,
        run_id: UUID,
        incoming: AutomationRun,
    ) -> AutomationRun | None:
        row = await conn.fetchrow(
            """
            UPDATE memory.automation_runs
            SET coalesced_count = coalesced_count + 1,
                available_at = CASE
                    WHEN $5::text = 'manual'
                    THEN LEAST(available_at, $6)
                    ELSE available_at
                END,
                trigger_evidence_snapshot = (
                    SELECT COALESCE(
                        jsonb_agg(value ORDER BY first_position),
                        '[]'::jsonb
                    )
                    FROM (
                        SELECT value, MIN(position) AS first_position
                        FROM jsonb_array_elements(
                            trigger_evidence_snapshot || $3::jsonb
                        ) WITH ORDINALITY AS observation(value, position)
                        GROUP BY value
                    ) AS deduplicated_observations
                ),
                contributing_event_ids = (
                    SELECT COALESCE(
                        jsonb_agg(value ORDER BY first_position),
                        '[]'::jsonb
                    )
                    FROM (
                        SELECT value, MIN(position) AS first_position
                        FROM jsonb_array_elements(
                            contributing_event_ids || $4::jsonb
                        ) WITH ORDINALITY AS event_id(value, position)
                        GROUP BY value
                    ) AS deduplicated_event_ids
                ),
                updated_at = $2
            WHERE id = $1 AND status = 'queued'
            RETURNING *
            """,
            run_id,
            incoming.updated_at,
            _serialize_evidence_observations(incoming.trigger_evidence_snapshot),
            json.dumps(list(incoming.contributing_event_ids)),
            str(incoming.trigger),
            incoming.available_at,
        )
        return _run_from_row(row) if row is not None else None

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
            automations = [_automation_from_row(row) for row in rows]
            requirements_by_id = {
                automation.id: trigger_history_requirements(automation.triggers)
                for automation in automations
            }
            history_by_user: dict[str, list[AutomationDomainEvent]] = {}
            for owner in dict.fromkeys(
                automation.user_id
                for automation in automations
                if iter_event_nodes(automation.triggers)
            ):
                owner_automations = [
                    automation
                    for automation in automations
                    if automation.user_id == owner
                    and automation.next_run_at is not None
                    and iter_event_nodes(automation.triggers)
                ]
                event_types = sorted(
                    {
                        event_type
                        for automation in owner_automations
                        for event_type in requirements_by_id[automation.id].event_types
                    }
                )
                floors = [
                    max(
                        automation.next_run_at
                        - timedelta(
                            seconds=requirements_by_id[automation.id].lookback_seconds
                        ),
                        automation.event_cursor_at
                        or automation.created_at
                        or automation.next_run_at,
                    )
                    for automation in owner_automations
                ]
                ceilings = [automation.next_run_at for automation in owner_automations]
                if not event_types or not floors or not ceilings:
                    history_by_user[owner] = []
                    continue
                event_rows = await conn.fetch(
                    """
                    SELECT id, user_id, event_type, source_ref, occurred_at, payload
                    FROM memory.automation_events
                    WHERE user_id = $1
                      AND event_type = ANY($2::text[])
                      AND occurred_at >= $3::timestamptz
                      AND occurred_at <= $4::timestamptz
                    ORDER BY occurred_at ASC, id ASC
                    """,
                    owner,
                    event_types,
                    min(floors),
                    max(ceilings),
                )
                history_by_user[owner] = [
                    _event_from_row(event_row) for event_row in event_rows
                ]

            for automation in automations:
                scheduled_for = automation.next_run_at
                if scheduled_for is None:
                    continue
                matched = EventTriggerMatch(
                    event_ids=(),
                    evidence_observations=(),
                    reporting_total=Decimal(),
                )
                if iter_event_nodes(automation.triggers):
                    requirements = requirements_by_id[automation.id]
                    floor = max(
                        scheduled_for
                        - timedelta(seconds=requirements.lookback_seconds),
                        automation.event_cursor_at
                        or automation.created_at
                        or scheduled_for,
                    )
                    history = [
                        candidate
                        for candidate in history_by_user.get(automation.user_id, ())
                        if candidate.event_type in requirements.event_types
                        and floor <= candidate.occurred_at <= scheduled_for
                    ]
                    schedule_match = match_schedule_trigger_expression(
                        automation.triggers,
                        scheduled_at=scheduled_for,
                        history=history,
                    )
                    if schedule_match is None:
                        await self._advance_schedule(
                            conn,
                            automation=automation,
                            after=now,
                            updated_at=now,
                        )
                        continue
                    matched = schedule_match
                    claimed_events = True
                    for event_id in matched.event_ids:
                        inserted = await conn.fetchval(
                            """
                            INSERT INTO memory.automation_event_deliveries (
                                automation_id, event_id, matched_at
                            ) VALUES ($1, $2, $3)
                            ON CONFLICT DO NOTHING
                            RETURNING event_id
                            """,
                            automation.id,
                            UUID(event_id),
                            scheduled_for,
                        )
                        if inserted is None:
                            claimed_events = False
                            break
                    if not claimed_events:
                        await self._advance_schedule(
                            conn,
                            automation=automation,
                            after=now,
                            updated_at=now,
                        )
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
                    grants_snapshot=tuple(dict(grant) for grant in automation.grants),
                    trigger_evidence_snapshot=matched.evidence_observations,
                    contributing_event_ids=matched.event_ids,
                    definition_version=automation.version,
                    created_at=now,
                    updated_at=now,
                )
                persisted = await self._enqueue_run_on_connection(conn, run)
                materialized.append(persisted)
                if matched.event_ids:
                    await conn.execute(
                        """
                        UPDATE memory.automation_event_deliveries
                        SET run_id = $3
                        WHERE automation_id = $1
                          AND event_id = ANY($2::uuid[])
                        """,
                        automation.id,
                        [UUID(event_id) for event_id in matched.event_ids],
                        persisted.id,
                    )
                # Advance from wall-clock `now`, not from the old occurrence.
                # This creates one catch-up run after downtime and skips a burst
                # of every missed interval.
                await self._advance_schedule(
                    conn,
                    automation=automation,
                    after=now,
                    updated_at=now,
                )
        return materialized

    @staticmethod
    async def _advance_schedule(
        conn: Any,
        *,
        automation: Automation,
        after: datetime,
        updated_at: datetime,
    ) -> None:
        next_run_at = compute_next_schedule_match(automation.triggers, after=after)
        await conn.execute(
            """
            UPDATE memory.automations
            SET next_run_at = $2, updated_at = $3
            WHERE id = $1
            """,
            automation.id,
            next_run_at,
            updated_at,
        )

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
                SELECT queued.*, definition.name AS automation_name,
                    definition.kind AS automation_kind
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
                        -- Read-only insights for independent calendar days do not
                        -- share Chat memory. Keep same-day refreshes serialized.
                        AND NOT COALESCE(
                            definition.kind = 'system'
                            AND active.config_snapshot->>'executor' = 'insight-v1'
                            AND queued.config_snapshot->>'executor' = 'insight-v1'
                            AND active.config_snapshot->'insight_scope'->>'date'
                                <> queued.config_snapshot->'insight_scope'->>'date',
                            FALSE
                        )
                  )
                ORDER BY queued.available_at ASC, queued.created_at ASC,
                    CASE WHEN definition.kind = 'system'
                        THEN queued.config_snapshot->'insight_scope'->>'date'
                    END DESC NULLS LAST,
                    queued.id ASC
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
            attempt_session_id = automation_attempt_session_id(
                automation_id=run_row["automation_id"],
                run_id=run_row["id"],
                attempt_no=run_row["attempt_count"],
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
                automation_attempt_run_id(attempt_id),
                attempt_session_id,
                worker_id,
                lease_expires_at,
                now,
            )
        return ClaimedAutomationRun(
            run=_run_from_row(run_row),
            attempt=_attempt_from_row(attempt_row),
            automation_name=str(candidate["automation_name"]),
            automation_kind=candidate["automation_kind"],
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
                    lease_expires_at = $4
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
                SET lease_expires_at = $2
                WHERE id = $1 AND status = 'running'
                """,
                attempt["run_id"],
                lease_expires_at,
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
                    lease_expires_at = $3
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
                SET lease_expires_at = $2
                WHERE id = $1 AND status = 'running'
                """,
                attempt["run_id"],
                lease_expires_at,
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
        result: AutomationRunResult | AutomationInsightResult | None = None,
        memory_status: AutomationMemoryStatus = AutomationMemoryStatus.APPENDED,
        memory_error: str | None = None,
    ) -> AutomationRun | None:
        serialized_result = (
            json.dumps(result.model_dump(mode="json")) if result is not None else None
        )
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
                    """
                    UPDATE memory.automation_runs
                    SET result = COALESCE(result, $2::jsonb)
                    WHERE id = $1
                    RETURNING *
                    """,
                    context["run_id"],
                    serialized_result,
                )
                return _run_from_row(row) if row is not None else None

            await conn.execute(
                """
                UPDATE memory.automation_run_attempts
                SET status = 'succeeded',
                    completed_at = $2,
                    heartbeat_at = $2,
                    error = NULL,
                    memory_status = $3::text,
                    memory_error = $4,
                    memory_entry_at = CASE
                        WHEN $3::text = 'appended' THEN $2::timestamptz
                        ELSE NULL::timestamptz
                    END,
                    updated_at = $2
                WHERE id = $1
                """,
                context["attempt_id"],
                now,
                memory_status.value,
                memory_error,
            )
            run_row = await conn.fetchrow(
                """
                UPDATE memory.automation_runs
                SET status = 'succeeded',
                    completed_at = $2,
                    result = $3::jsonb,
                    lease_owner = NULL,
                    lease_expires_at = NULL,
                    error = NULL,
                    updated_at = $2
                WHERE id = $1
                RETURNING *
                """,
                context["run_id"],
                now,
                serialized_result,
            )
            await conn.execute(
                """
                UPDATE memory.automations
                SET consecutive_failures = 0,
                    status = CASE
                        WHEN triggers#>>'{root,schedule,kind}' = 'once' THEN 'completed'
                        ELSE status
                    END,
                    next_run_at = CASE
                        WHEN triggers#>>'{root,schedule,kind}' = 'once' THEN NULL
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
            if _only_if_expired and context["attempt_lease_expires_at"] > now:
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
                pending = await conn.fetch(
                    """
                    UPDATE memory.automation_runs
                    SET status = 'cancelled',
                        completed_at = $3,
                        error = 'coalesced into retrying run',
                        updated_at = $3
                    WHERE automation_id = $1
                      AND id <> $2
                      AND status = 'queued'
                      AND config_snapshot->'insight_scope'
                          IS NOT DISTINCT FROM $4::jsonb
                    RETURNING coalesced_count
                    """,
                    context["automation_id"],
                    context["id"],
                    now,
                    json.dumps(_json_object(context["config_snapshot"])["insight_scope"])
                    if _json_object(context["config_snapshot"]).get("insight_scope")
                    else None,
                )
                merged_count = sum(int(row["coalesced_count"]) + 1 for row in pending)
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
                            WHEN triggers#>>'{root,schedule,kind}' = 'once'
                                THEN 'paused'
                            WHEN consecutive_failures + 1 >= 3 THEN 'paused'
                            ELSE status
                        END,
                        next_run_at = CASE
                            WHEN triggers#>>'{root,schedule,kind}' = 'once' THEN NULL
                            WHEN consecutive_failures + 1 >= 3 THEN NULL
                            ELSE next_run_at
                        END,
                        pause_reason = CASE
                            WHEN triggers#>>'{root,schedule,kind}' = 'once'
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
                if automation_row is not None and automation_row["status"] == "paused":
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
                SELECT attempt.chat_run_id
                FROM memory.automation_run_attempts attempt
                WHERE attempt.status = 'running'
                  AND attempt.lease_expires_at <= $1
                  AND ($2::text IS NULL OR attempt.user_id = $2)
                  AND NOT EXISTS (
                    SELECT 1 FROM rag_intent_checkpoints intent
                    WHERE intent.user_id = attempt.user_id
                      AND intent.run_id = attempt.chat_run_id
                      AND intent.status IN ('active', 'claimed')
                  )
                ORDER BY attempt.lease_expires_at ASC, attempt.id ASC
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
        run_id: UUID | None = None,
    ) -> list[AutomationRun]:
        async with self._memory._connection() as conn:
            rows = await conn.fetch(
                """
                SELECT *
                FROM memory.automation_runs
                WHERE automation_id = $1 AND user_id = $2
                    AND ($3::uuid IS NULL OR id = $3)
                ORDER BY created_at DESC, id DESC
                """,
                automation_id,
                user_id,
                run_id,
            )
            return await self._runs_with_page_attempts(conn, rows, user_id)

    @staticmethod
    async def _runs_with_page_attempts(conn, rows, user_id):
        attempts = (
            await conn.fetch(
                """
            SELECT *
            FROM memory.automation_run_attempts
            WHERE user_id = $1 AND run_id = ANY($2::uuid[])
            ORDER BY attempt_no ASC
            """,
                user_id,
                [row["id"] for row in rows],
            )
            if rows
            else []
        )
        return _runs_with_attempts(rows, attempts)

    async def retire_system_chat_runs(
        self, *, user_id: str, automation_id: UUID, version: int
    ) -> None:
        """Retire the superseded Chat executor when an internal definition migrates."""
        async with self._memory._connection() as conn, conn.transaction():
            await conn.execute(
                """UPDATE memory.automation_runs SET status='cancelled',
                completed_at=NOW(), updated_at=NOW(),
                lease_owner=NULL, lease_expires_at=NULL,
                error='system insight executor replaced'
                WHERE user_id=$1 AND automation_id=$2 AND definition_version < $3
                  AND status IN ('queued','running','needs_approval')""",
                user_id,
                automation_id,
                version,
            )
            await conn.execute(
                """UPDATE memory.automation_run_attempts a SET status='cancelled',
                completed_at=NOW(), updated_at=NOW()
                FROM memory.automation_runs r
                WHERE a.run_id=r.id AND a.user_id=$1 AND r.automation_id=$2
                  AND r.error='system insight executor replaced'
                  AND a.status IN ('running','needs_approval')""",
                user_id,
                automation_id,
            )
            await conn.execute(
                """UPDATE rag_intent_checkpoints i SET status='abandoned',
                lease_id=NULL, lease_expires_at=NULL, updated_at=NOW()
                FROM memory.automation_run_attempts a
                JOIN memory.automation_runs r ON r.id=a.run_id
                WHERE i.user_id=$1 AND a.user_id=$1 AND r.automation_id=$2
                  AND i.run_id=a.chat_run_id
                    AND r.error='system insight executor replaced'
                  AND i.status IN ('active','claimed')""",
                user_id,
                automation_id,
            )

    async def list_recent_runs(
        self, *, user_id: str, automation_ids: list[UUID], since: datetime
    ) -> list[AutomationRun]:
        async with self._memory._connection() as conn:
            rows = await conn.fetch(
                """SELECT * FROM memory.automation_runs
                WHERE user_id=$1 AND automation_id=ANY($2::uuid[]) AND created_at >= $3
                ORDER BY created_at DESC, id DESC""",
                user_id,
                automation_ids,
                since,
            )
        return [_run_from_row(row) for row in rows]

    async def list_overview_runs(
        self, *, user_id: str, automation_ids: list[UUID]
    ) -> list[AutomationRun]:
        """Select a completed report and an independent active run per expert."""
        if not automation_ids:
            return []
        async with self._memory._connection() as conn:
            rows = await conn.fetch(
                """
                SELECT DISTINCT ON (automation_id, (status = 'succeeded')) *
                FROM memory.automation_runs
                WHERE user_id = $1 AND automation_id = ANY($2::uuid[])
                  AND (status IN ('needs_approval', 'running', 'queued')
                       OR (status = 'succeeded' AND result ? 'document_id'))
                ORDER BY automation_id, (status = 'succeeded'),
                    (status = 'needs_approval') DESC,
                    CASE WHEN status = 'succeeded' THEN COALESCE(completed_at, updated_at)
                         ELSE updated_at END DESC,
                    created_at DESC, id DESC
                """,
                user_id,
                automation_ids,
            )
            attempts = (
                await conn.fetch(
                    """
                    SELECT * FROM memory.automation_run_attempts
                    WHERE user_id = $1 AND run_id = ANY($2::uuid[])
                    ORDER BY attempt_no ASC
                    """,
                    user_id,
                    [row["id"] for row in rows],
                )
                if rows
                else []
            )
        return _runs_with_attempts(rows, attempts)

    async def list_run_sessions(self, *, user_id: str) -> list[tuple[UUID, str]]:
        """Read latest-attempt identities only; never hydrate result documents."""
        async with self._memory._connection() as conn:
            rows = await conn.fetch(
                """
                SELECT run.automation_id, latest.session_id
                FROM memory.automation_runs AS run
                JOIN LATERAL (
                    SELECT attempt.session_id
                    FROM memory.automation_run_attempts AS attempt
                    WHERE attempt.run_id = run.id AND attempt.user_id = $1
                    ORDER BY attempt.attempt_no DESC LIMIT 1
                ) AS latest ON TRUE
                WHERE run.user_id = $1 AND EXISTS (
                    SELECT 1 FROM memory.automations a
                    WHERE a.id=run.automation_id AND a.user_id=$1 AND a.kind='user')
                """,
                user_id,
            )
        return [(row["automation_id"], row["session_id"]) for row in rows]
