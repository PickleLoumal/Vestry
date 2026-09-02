"""PostgreSQL persistence for the durable Financial Mission runtime."""

from __future__ import annotations

import json
from collections import defaultdict
from collections.abc import Mapping, Sequence
from contextlib import asynccontextmanager
from datetime import datetime
from typing import TYPE_CHECKING, Any
from uuid import UUID, uuid4

from vestry.mission.contracts import (
    CreateFinancialMission,
    FinancialMission,
    FinancialMissionAcceptanceEvaluation,
    FinancialMissionChatTerminalStatus,
    FinancialMissionCommit,
    FinancialMissionConflictError,
    FinancialMissionEdge,
    FinancialMissionEvent,
    FinancialMissionEventType,
    FinancialMissionInvariantError,
    FinancialMissionNode,
    FinancialMissionNodeDefinition,
    FinancialMissionNodeEffectiveState,
    FinancialMissionNodeProgressUpdate,
    FinancialMissionNodeStatus,
    FinancialMissionNotFoundError,
    FinancialMissionResource,
    FinancialMissionResourceInput,
    FinancialMissionResourceKind,
    FinancialMissionSnapshot,
    FinancialMissionStatus,
    ReplaceFinancialMissionGraph,
    UpdateFinancialMissionDefinition,
    canonical_payload_sha256,
    derive_node_effective_states,
    mission_semantic_fingerprint,
    node_execution_is_current,
    topological_node_keys,
    validate_financial_mission_acceptance_bindings,
)

if TYPE_CHECKING:
    import asyncpg

    from vestry.infrastructure.rag.memory import MemoryService


def _json_value(value: Any) -> Any:
    if isinstance(value, str):
        return json.loads(value)
    return value


def _json_object(value: Any) -> dict[str, Any]:
    parsed = _json_value(value)
    if not isinstance(parsed, Mapping):
        raise FinancialMissionInvariantError("persisted Mission JSON must be an object")
    return dict(parsed)


def _json_array(value: Any) -> list[Any]:
    parsed = _json_value(value)
    if not isinstance(parsed, list):
        raise FinancialMissionInvariantError("persisted Mission JSON must be an array")
    return parsed


def _forward_ledger_revision(
    *, current: int | None, proposed: int | None
) -> int | None:
    """Keep the pinned Ledger revision monotonic across concurrent readers."""

    if proposed is None:
        return current
    if current is None:
        return proposed
    return max(current, proposed)


def _mission_from_row(row: Any) -> FinancialMission:
    return FinancialMission.model_validate(
        {
            "id": row["id"],
            "user_id": row["user_id"],
            "ledger_id": row["ledger_id"],
            "origin_session_id": row["origin_session_id"],
            "objective": row["objective"],
            "acceptance_clauses": _json_array(row["acceptance_clauses"]),
            "outcome_evaluation_plan": _json_object(row["outcome_evaluation_plan"]),
            "status": row["status"],
            "active_ledger_revision": row["active_ledger_revision"],
            "token_budget": row["token_budget"],
            "tokens_used": row["tokens_used"],
            "deadline_at": row["deadline_at"],
            "version": row["version"],
            "completed_at": row["completed_at"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }
    )


def _node_from_row(row: Any) -> FinancialMissionNode:
    return FinancialMissionNode.model_validate(
        {
            "id": row["id"],
            "mission_id": row["mission_id"],
            "user_id": row["user_id"],
            "node_key": row["node_key"],
            "kind": row["kind"],
            "executor": row["executor"],
            "title": row["title"],
            "instruction": row["instruction"],
            "spec": _json_object(row["spec"]),
            "status": row["status"],
            "position": row["position"],
            "input_fingerprint": row["input_fingerprint"],
            "executed_input_fingerprint": row["executed_input_fingerprint"],
            "executed_ledger_revision": row["executed_ledger_revision"],
            "output_fingerprint": row["output_fingerprint"],
            "last_error": (
                _json_object(row["last_error"])
                if row["last_error"] is not None
                else None
            ),
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }
    )


def _edge_from_row(row: Any) -> FinancialMissionEdge:
    return FinancialMissionEdge.model_validate(dict(row))


def _resource_from_row(row: Any) -> FinancialMissionResource:
    return FinancialMissionResource.model_validate(
        {
            "id": row["id"],
            "mission_id": row["mission_id"],
            "user_id": row["user_id"],
            "node_id": row["node_id"],
            "kind": row["kind"],
            "resource_key": row["resource_key"],
            "payload": _json_object(row["payload"]),
            "content_hash": row["content_hash"],
            "created_version": row["created_version"],
            "updated_version": row["updated_version"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }
    )


def _event_from_row(row: Any) -> FinancialMissionEvent:
    return FinancialMissionEvent.model_validate(
        {
            "global_seq": row["global_seq"],
            "mission_id": row["mission_id"],
            "user_id": row["user_id"],
            "seq": row["seq"],
            "event_type": row["event_type"],
            "command_id": row["command_id"],
            "command_hash": row["command_hash"],
            "payload": _json_object(row["payload"]),
            "created_at": row["created_at"],
        }
    )


class PostgresFinancialMissionStore:
    """Atomic Mission operations on the MemoryService PostgreSQL pool."""

    def __init__(self, *, memory: MemoryService) -> None:
        self._memory = memory

    async def get_mission(
        self,
        *,
        user_id: str,
        mission_id: UUID,
        connection: asyncpg.Connection | None = None,
    ) -> FinancialMissionSnapshot | None:
        if connection is not None:
            return await self._snapshot_on_connection(
                connection,
                user_id=user_id,
                mission_id=mission_id,
            )
        async with self._memory._connection() as conn:
            return await self._snapshot_on_connection(
                conn,
                user_id=user_id,
                mission_id=mission_id,
            )

    async def get_mission_by_origin_session(
        self,
        *,
        user_id: str,
        origin_session_id: str,
    ) -> FinancialMissionSnapshot | None:
        async with self._memory._connection() as conn:
            mission_id = await conn.fetchval(
                """
                SELECT id
                FROM memory.financial_missions
                WHERE user_id = $1 AND origin_session_id = $2
                ORDER BY updated_at DESC, id DESC
                LIMIT 1
                """,
                user_id,
                origin_session_id,
            )
            if mission_id is None:
                return None
            return await self._snapshot_on_connection(
                conn,
                user_id=user_id,
                mission_id=mission_id,
            )

    async def list_missions(
        self,
        *,
        user_id: str,
        ledger_id: UUID | None = None,
        statuses: Sequence[FinancialMissionStatus] = (),
        limit: int = 100,
        before_mission_id: UUID | None = None,
    ) -> list[FinancialMission]:
        bounded_limit = min(max(int(limit), 1), 500)
        status_values = [str(item) for item in statuses]
        async with self._memory._connection() as conn:
            rows = await conn.fetch(
                """
                SELECT *
                FROM memory.financial_missions
                WHERE user_id = $1
                  AND ($2::uuid IS NULL OR ledger_id = $2)
                  AND (cardinality($3::text[]) = 0 OR status = ANY($3::text[]))
                  AND (
                      $4::uuid IS NULL
                      OR (updated_at, id) < (
                          SELECT cursor.updated_at, cursor.id
                          FROM memory.financial_missions AS cursor
                          WHERE cursor.user_id = $1 AND cursor.id = $4
                      )
                  )
                ORDER BY updated_at DESC, id DESC
                LIMIT $5
                """,
                user_id,
                ledger_id,
                status_values,
                before_mission_id,
                bounded_limit,
            )
        return [_mission_from_row(row) for row in rows]

    async def list_missions_for_ledger(
        self,
        *,
        user_id: str,
        ledger_id: UUID,
    ) -> tuple[FinancialMission, ...]:
        """Return the non-terminal owner-scoped set one invalidation event touches."""

        async with self._memory._connection() as conn:
            rows = await conn.fetch(
                """
                SELECT *
                FROM memory.financial_missions
                WHERE user_id = $1 AND ledger_id = $2
                  AND status IN ('active', 'blocked')
                ORDER BY id
                """,
                user_id,
                ledger_id,
            )
        return tuple(_mission_from_row(row) for row in rows)

    async def read_events(
        self,
        *,
        user_id: str,
        mission_id: UUID,
        after_seq: int = 0,
        limit: int = 200,
    ) -> tuple[FinancialMissionEvent, ...]:
        bounded_limit = min(max(int(limit), 1), 500)
        async with self._memory._connection() as conn:
            rows = await conn.fetch(
                """
                SELECT *
                FROM memory.financial_mission_events
                WHERE user_id = $1 AND mission_id = $2 AND seq > $3
                ORDER BY seq
                LIMIT $4
                """,
                user_id,
                mission_id,
                max(int(after_seq), 0),
                bounded_limit,
            )
        return tuple(_event_from_row(row) for row in rows)

    async def create_mission(
        self,
        command: CreateFinancialMission,
        *,
        command_id: str,
        command_hash: str,
        graph: ReplaceFinancialMissionGraph | None = None,
        now: datetime,
    ) -> FinancialMissionCommit:
        mission_id = command.mission_id or uuid4()
        if graph is not None:
            validate_financial_mission_acceptance_bindings(
                command.acceptance_clauses,
                graph.nodes,
            )
        elif command.acceptance_clauses:
            raise FinancialMissionInvariantError(
                "a Mission with acceptance clauses requires a bound graph"
            )
        async with self._memory._transaction_connection() as conn:
            await conn.execute(
                """
                SELECT pg_advisory_xact_lock(hashtextextended($1, 0))
                """,
                (f"financial-mission-create:{command.user_id}:{command_id}"),
            )
            existing = await conn.fetchrow(
                """
                SELECT *
                FROM memory.financial_missions
                WHERE user_id = $1 AND create_command_id = $2
                FOR UPDATE
                """,
                command.user_id,
                command_id,
            )
            if existing is not None:
                if str(existing["create_command_hash"]) != command_hash:
                    raise FinancialMissionConflictError(
                        "create command id was reused with different content"
                    )
                event = await self._event_by_command_on_connection(
                    conn,
                    user_id=command.user_id,
                    mission_id=existing["id"],
                    command_id=command_id,
                )
                snapshot = await self._required_snapshot_on_connection(
                    conn,
                    user_id=command.user_id,
                    mission_id=existing["id"],
                )
                return FinancialMissionCommit(
                    snapshot=snapshot,
                    event=event,
                    already_applied=True,
                )

            row = await conn.fetchrow(
                """
                INSERT INTO memory.financial_missions (
                    id, user_id, ledger_id, origin_session_id,
                    create_command_id, create_command_hash, objective,
                    acceptance_clauses, outcome_evaluation_plan, status,
                    active_ledger_revision,
                    token_budget, tokens_used, deadline_at,
                    version, created_at, updated_at
                ) VALUES (
                    $1, $2, $3, $4,
                    $5, $6, $7,
                    $8::jsonb, $9::jsonb, 'active',
                    $10,
                    $11, 0, $12,
                    1, $13, $13
                )
                RETURNING *
                """,
                mission_id,
                command.user_id,
                command.ledger_id,
                command.origin_session_id,
                command_id,
                command_hash,
                command.objective,
                json.dumps(
                    [
                        item.model_dump(mode="json")
                        for item in command.acceptance_clauses
                    ],
                    ensure_ascii=False,
                ),
                command.outcome_evaluation_plan.model_dump_json(),
                command.active_ledger_revision,
                command.token_budget,
                command.deadline_at,
                now,
            )
            mission = _mission_from_row(row)
            if graph is not None:
                await self._replace_graph_on_connection(
                    conn,
                    mission=mission,
                    graph=graph,
                    now=now,
                )
                # position already carries the topological order the graph write
                # derived, so the first step is position 0 by construction.
                await conn.execute(
                    """
                    UPDATE memory.financial_mission_nodes
                    SET status = CASE
                            WHEN position = 0 THEN 'running'
                            ELSE 'pending'
                        END,
                        updated_at = $3
                    WHERE user_id = $1 AND mission_id = $2
                    """,
                    command.user_id,
                    mission_id,
                    now,
                )
            snapshot = await self._required_snapshot_on_connection(
                conn,
                user_id=command.user_id,
                mission_id=mission_id,
            )
            event = await self._append_event_on_connection(
                conn,
                mission=snapshot.mission,
                event_type=FinancialMissionEventType.CREATED,
                command_id=command_id,
                command_hash=command_hash,
                payload={
                    "changes": [
                        {
                            "kind": "mission_created",
                            "mission": snapshot.mission.model_dump(mode="json"),
                        },
                        {
                            "kind": "graph_replaced",
                            "nodes": [
                                item.model_dump(mode="json") for item in snapshot.nodes
                            ],
                            "edges": [
                                item.model_dump(mode="json") for item in snapshot.edges
                            ],
                        },
                    ]
                },
            )
            return FinancialMissionCommit(snapshot=snapshot, event=event)

    async def replace_graph(
        self,
        *,
        user_id: str,
        mission_id: UUID,
        expected_version: int,
        command_id: str,
        command_hash: str,
        graph: ReplaceFinancialMissionGraph,
        now: datetime,
    ) -> FinancialMissionCommit:
        async with self._memory._transaction_connection() as conn:
            mission = await self._lock_mission_on_connection(
                conn,
                user_id=user_id,
                mission_id=mission_id,
            )
            replay = await self._idempotent_commit_on_connection(
                conn,
                mission=mission,
                command_id=command_id,
                command_hash=command_hash,
            )
            if replay is not None:
                return replay
            self._require_expected_version(mission, expected_version)
            if mission.status in {
                FinancialMissionStatus.CANCELLED,
                FinancialMissionStatus.FAILED,
            }:
                raise FinancialMissionConflictError(
                    f"cannot replace a {mission.status} Mission graph"
                )
            validate_financial_mission_acceptance_bindings(
                mission.acceptance_clauses,
                graph.nodes,
            )
            new_version = mission.version + 1
            await self._replace_graph_on_connection(
                conn,
                mission=mission,
                graph=graph,
                now=now,
            )
            row = await conn.fetchrow(
                """
                UPDATE memory.financial_missions
                SET status = 'active', completed_at = NULL,
                    version = $3, updated_at = $4
                WHERE user_id = $1 AND id = $2 AND version = $5
                RETURNING *
                """,
                user_id,
                mission_id,
                new_version,
                now,
                expected_version,
            )
            if row is None:
                raise FinancialMissionConflictError("Mission version changed")
            snapshot = await self._required_snapshot_on_connection(
                conn,
                user_id=user_id,
                mission_id=mission_id,
            )
            event = await self._append_event_on_connection(
                conn,
                mission=snapshot.mission,
                event_type=FinancialMissionEventType.GRAPH_REPLACED,
                command_id=command_id,
                command_hash=command_hash,
                payload={
                    "changes": [
                        {
                            "kind": "graph_replaced",
                            "nodes": [
                                item.model_dump(mode="json") for item in snapshot.nodes
                            ],
                            "edges": [
                                item.model_dump(mode="json") for item in snapshot.edges
                            ],
                        }
                    ]
                },
            )
            return FinancialMissionCommit(snapshot=snapshot, event=event)

    async def update_definition(
        self,
        *,
        user_id: str,
        mission_id: UUID,
        expected_version: int,
        command_id: str,
        command_hash: str,
        changes: UpdateFinancialMissionDefinition,
        graph: ReplaceFinancialMissionGraph | None = None,
        now: datetime,
    ) -> FinancialMissionCommit:
        async with self._memory._transaction_connection() as conn:
            mission = await self._lock_mission_on_connection(
                conn,
                user_id=user_id,
                mission_id=mission_id,
            )
            replay = await self._idempotent_commit_on_connection(
                conn,
                mission=mission,
                command_id=command_id,
                command_hash=command_hash,
            )
            if replay is not None:
                return replay
            self._require_expected_version(mission, expected_version)

            acceptance = (
                changes.acceptance_clauses
                if changes.acceptance_clauses is not None
                else mission.acceptance_clauses
            )
            plan = (
                changes.outcome_evaluation_plan
                if changes.outcome_evaluation_plan is not None
                else mission.outcome_evaluation_plan
            )
            clause_ids = {item.clause_id for item in acceptance}
            if not plan.clause_ids:
                plan = plan.model_copy(
                    update={"clause_ids": tuple(item.clause_id for item in acceptance)}
                )
            if set(plan.clause_ids) != clause_ids:
                raise FinancialMissionInvariantError(
                    "outcome evaluation plan must reference every acceptance clause"
                )
            current = await self._required_snapshot_on_connection(
                conn,
                user_id=user_id,
                mission_id=mission_id,
            )
            validate_financial_mission_acceptance_bindings(
                acceptance,
                list(graph.nodes if graph is not None else current.nodes),
            )
            token_budget = (
                None
                if changes.clear_token_budget
                else (
                    changes.token_budget
                    if changes.token_budget is not None
                    else mission.token_budget
                )
            )
            deadline_at = (
                None
                if changes.clear_deadline
                else (
                    changes.deadline_at
                    if changes.deadline_at is not None
                    else mission.deadline_at
                )
            )
            new_version = mission.version + 1
            row = await conn.fetchrow(
                """
                UPDATE memory.financial_missions
                SET objective = $3,
                    acceptance_clauses = $4::jsonb,
                    outcome_evaluation_plan = $5::jsonb,
                    token_budget = $6,
                    deadline_at = $7,
                    status = 'active', completed_at = NULL,
                    version = $8, updated_at = $9
                WHERE user_id = $1 AND id = $2 AND version = $10
                RETURNING *
                """,
                user_id,
                mission_id,
                changes.objective or mission.objective,
                json.dumps(
                    [item.model_dump(mode="json") for item in acceptance],
                    ensure_ascii=False,
                ),
                plan.model_dump_json(),
                token_budget,
                deadline_at,
                new_version,
                now,
                expected_version,
            )
            if row is None:
                raise FinancialMissionConflictError("Mission version changed")
            updated = _mission_from_row(row)
            if graph is not None:
                await self._replace_graph_on_connection(
                    conn,
                    mission=updated,
                    graph=graph,
                    now=now,
                )
            await self._refresh_graph_fingerprints_on_connection(
                conn,
                mission=updated,
                now=now,
            )
            snapshot = await self._required_snapshot_on_connection(
                conn,
                user_id=user_id,
                mission_id=mission_id,
            )
            event_changes: list[dict[str, Any]] = [
                {
                    "kind": "mission_definition_updated",
                    "definition": changes.model_dump(mode="json"),
                }
            ]
            if graph is not None:
                event_changes.append(
                    {
                        "kind": "graph_replaced",
                        "nodes": [
                            item.model_dump(mode="json") for item in snapshot.nodes
                        ],
                        "edges": [
                            item.model_dump(mode="json") for item in snapshot.edges
                        ],
                    }
                )
            event = await self._append_event_on_connection(
                conn,
                mission=snapshot.mission,
                event_type=FinancialMissionEventType.DEFINITION_UPDATED,
                command_id=command_id,
                command_hash=command_hash,
                payload={"changes": event_changes},
            )
            return FinancialMissionCommit(snapshot=snapshot, event=event)

    async def cancel_mission(
        self,
        *,
        user_id: str,
        mission_id: UUID,
        expected_version: int,
        command_id: str,
        command_hash: str,
        now: datetime,
    ) -> FinancialMissionCommit:
        return await self._set_mission_status(
            user_id=user_id,
            mission_id=mission_id,
            expected_version=expected_version,
            command_id=command_id,
            command_hash=command_hash,
            target=FinancialMissionStatus.CANCELLED,
            event_type=FinancialMissionEventType.CANCELLED,
            now=now,
        )

    async def resume_mission(
        self,
        *,
        user_id: str,
        mission_id: UUID,
        expected_version: int,
        command_id: str,
        command_hash: str,
        ledger_revision: int | None = None,
        now: datetime,
    ) -> FinancialMissionCommit:
        return await self._set_mission_status(
            user_id=user_id,
            mission_id=mission_id,
            expected_version=expected_version,
            command_id=command_id,
            command_hash=command_hash,
            target=FinancialMissionStatus.ACTIVE,
            event_type=FinancialMissionEventType.RESUMED,
            ledger_revision=ledger_revision,
            now=now,
        )

    async def _set_mission_status(
        self,
        *,
        user_id: str,
        mission_id: UUID,
        expected_version: int,
        command_id: str,
        command_hash: str,
        target: FinancialMissionStatus,
        event_type: FinancialMissionEventType,
        ledger_revision: int | None = None,
        now: datetime,
    ) -> FinancialMissionCommit:
        async with self._memory._transaction_connection() as conn:
            mission = await self._lock_mission_on_connection(
                conn,
                user_id=user_id,
                mission_id=mission_id,
            )
            replay = await self._idempotent_commit_on_connection(
                conn,
                mission=mission,
                command_id=command_id,
                command_hash=command_hash,
            )
            if replay is not None:
                return replay
            self._require_expected_version(mission, expected_version)
            # The pinned revision only ever moves forward: a stale read must not
            # silently rewind a Mission onto Ledger state it already passed.
            next_revision = _forward_ledger_revision(
                current=mission.active_ledger_revision,
                proposed=ledger_revision,
            )
            new_version = mission.version + 1
            if target == FinancialMissionStatus.CANCELLED:
                await conn.execute(
                    """
                    UPDATE memory.financial_mission_nodes
                    SET status = 'pending', updated_at = $3
                    WHERE user_id = $1 AND mission_id = $2
                      AND status = 'running'
                    """,
                    user_id,
                    mission_id,
                    now,
                )
            else:
                await conn.execute(
                    """
                    UPDATE memory.financial_mission_nodes
                    SET status = 'pending', last_error = NULL, updated_at = $3
                    WHERE user_id = $1 AND mission_id = $2
                      AND status = 'failed'
                    """,
                    user_id,
                    mission_id,
                    now,
                )
            row = await conn.fetchrow(
                """
                UPDATE memory.financial_missions
                SET status = $3, completed_at = NULL,
                    active_ledger_revision = $4,
                    version = $5, updated_at = $6
                WHERE user_id = $1 AND id = $2 AND version = $7
                RETURNING *
                """,
                user_id,
                mission_id,
                str(target),
                next_revision,
                new_version,
                now,
                expected_version,
            )
            if row is None:
                raise FinancialMissionConflictError("Mission version changed")
            updated = _mission_from_row(row)
            await self._refresh_graph_fingerprints_on_connection(
                conn,
                mission=updated,
                now=now,
            )
            snapshot = await self._required_snapshot_on_connection(
                conn,
                user_id=user_id,
                mission_id=mission_id,
            )
            event = await self._append_event_on_connection(
                conn,
                mission=snapshot.mission,
                event_type=event_type,
                command_id=command_id,
                command_hash=command_hash,
                payload={
                    "changes": [
                        {"kind": "mission_status_changed", "status": str(target)}
                    ]
                },
            )
            return FinancialMissionCommit(snapshot=snapshot, event=event)

    async def update_progress(
        self,
        *,
        user_id: str,
        mission_id: UUID,
        expected_version: int,
        command_id: str,
        command_hash: str,
        updates: Sequence[FinancialMissionNodeProgressUpdate],
        tokens_used: int,
        now: datetime,
    ) -> FinancialMissionCommit:
        """Atomically advance the durable board from the original Chat turn."""

        if not updates:
            raise FinancialMissionInvariantError(
                "a Mission progress command must update at least one node"
            )
        if tokens_used < 0:
            raise FinancialMissionInvariantError("tokens_used cannot be negative")
        async with self._memory._transaction_connection() as conn:
            mission = await self._lock_mission_on_connection(
                conn,
                user_id=user_id,
                mission_id=mission_id,
            )
            replay = await self._idempotent_commit_on_connection(
                conn,
                mission=mission,
                command_id=command_id,
                command_hash=command_hash,
            )
            if replay is not None:
                return replay
            self._require_expected_version(mission, expected_version)
            if mission.status in {
                FinancialMissionStatus.CANCELLED,
                FinancialMissionStatus.COMPLETED,
            }:
                raise FinancialMissionConflictError(
                    f"cannot advance a {mission.status} Mission"
                )

            snapshot = await self._required_snapshot_on_connection(
                conn,
                user_id=user_id,
                mission_id=mission_id,
            )
            node_by_key = {node.node_key: node for node in snapshot.nodes}
            unknown_keys = [
                update.node_key
                for update in updates
                if update.node_key not in node_by_key
            ]
            if unknown_keys:
                raise FinancialMissionInvariantError(
                    "Mission progress references unknown node keys: "
                    + ", ".join(sorted(unknown_keys))
                )

            resulting_running = {
                node.node_key
                for node in snapshot.nodes
                if node.status == FinancialMissionNodeStatus.RUNNING
            }
            for update in updates:
                resulting_running.discard(update.node_key)
                if update.status == FinancialMissionNodeStatus.RUNNING:
                    resulting_running.add(update.node_key)
            if len(resulting_running) > 1:
                raise FinancialMissionInvariantError(
                    "a Financial Mission may have at most one running node"
                )

            seen_resource_keys: set[tuple[FinancialMissionResourceKind, str]] = set()
            for update in updates:
                for resource in update.resources:
                    identity = (resource.kind, resource.resource_key)
                    if identity in seen_resource_keys:
                        raise FinancialMissionInvariantError(
                            "a Mission progress command cannot publish the same "
                            "resource key more than once"
                        )
                    seen_resource_keys.add(identity)

            new_version = mission.version + 1
            change_payloads: list[dict[str, Any]] = []
            for update in updates:
                if update.status == FinancialMissionNodeStatus.RUNNING:
                    continue
                node = node_by_key[update.node_key]
                if node.status != FinancialMissionNodeStatus.RUNNING:
                    raise FinancialMissionConflictError(
                        f"Mission node {node.node_key!r} is not running"
                    )
                resource_proofs = await self._upsert_resources_on_connection(
                    conn,
                    mission=mission,
                    resources=update.resources,
                    version=new_version,
                    now=now,
                    force_node_id=node.id,
                )
                if update.status == FinancialMissionNodeStatus.SUCCEEDED:
                    executed_input_fingerprint = node.input_fingerprint
                    executed_ledger_revision = mission.active_ledger_revision
                    output_fingerprint = canonical_payload_sha256(
                        {
                            "input_fingerprint": node.input_fingerprint,
                            "resource_proofs": sorted(resource_proofs),
                            "status": "succeeded",
                        }
                    )
                    last_error = None
                else:
                    executed_input_fingerprint = node.executed_input_fingerprint
                    executed_ledger_revision = node.executed_ledger_revision
                    output_fingerprint = node.output_fingerprint
                    last_error = update.error
                await conn.execute(
                    """
                    UPDATE memory.financial_mission_nodes
                    SET status = $4, executed_input_fingerprint = $5,
                        executed_ledger_revision = $6,
                        output_fingerprint = $7, last_error = $8::jsonb,
                        updated_at = $9
                    WHERE user_id = $1 AND mission_id = $2 AND id = $3
                    """,
                    user_id,
                    mission_id,
                    node.id,
                    str(update.status),
                    executed_input_fingerprint,
                    executed_ledger_revision,
                    output_fingerprint,
                    (
                        json.dumps(dict(last_error), ensure_ascii=False)
                        if last_error is not None
                        else None
                    ),
                    now,
                )
                change_payloads.append(
                    {
                        "kind": "node_progress_updated",
                        "node_id": str(node.id),
                        "node_key": node.node_key,
                        "status": str(update.status),
                        "resource_keys": [
                            resource.resource_key for resource in update.resources
                        ],
                    }
                )

            provisional = mission.model_copy(
                update={
                    "tokens_used": mission.tokens_used + tokens_used,
                    "version": new_version,
                    "updated_at": now,
                }
            )
            await self._refresh_graph_fingerprints_on_connection(
                conn,
                mission=provisional,
                now=now,
            )

            running_updates = [
                update
                for update in updates
                if update.status == FinancialMissionNodeStatus.RUNNING
            ]
            if running_updates:
                update = running_updates[0]
                refreshed = await self._required_snapshot_on_connection(
                    conn,
                    user_id=user_id,
                    mission_id=mission_id,
                )
                refreshed_by_key = {node.node_key: node for node in refreshed.nodes}
                target = refreshed_by_key[update.node_key]
                states = derive_node_effective_states(
                    refreshed.nodes,
                    refreshed.edges,
                    ledger_revision=refreshed.mission.active_ledger_revision,
                )
                if states[target.id] not in {
                    FinancialMissionNodeEffectiveState.READY,
                    FinancialMissionNodeEffectiveState.STALE,
                    FinancialMissionNodeEffectiveState.RUNNING,
                }:
                    raise FinancialMissionConflictError(
                        f"Mission node {target.node_key!r} is not ready"
                    )
                await conn.execute(
                    """
                    UPDATE memory.financial_mission_nodes
                    SET status = 'running', last_error = NULL, updated_at = $4
                    WHERE user_id = $1 AND mission_id = $2 AND id = $3
                    """,
                    user_id,
                    mission_id,
                    target.id,
                    now,
                )
                change_payloads.append(
                    {
                        "kind": "node_progress_updated",
                        "node_id": str(target.id),
                        "node_key": target.node_key,
                        "status": "running",
                        "resource_keys": [],
                    }
                )

            (
                settled,
                evaluation,
                unresolved_decisions,
            ) = await self._settle_mission_on_connection(
                conn,
                mission=mission,
                new_version=new_version,
                tokens_used=provisional.tokens_used,
                now=now,
            )
            change_payloads.extend(
                [
                    {
                        "kind": "acceptance_evaluated",
                        "satisfied_clause_ids": list(evaluation.satisfied_clause_ids),
                        "unsatisfied_clause_ids": list(
                            evaluation.unsatisfied_clause_ids
                        ),
                        "unresolved_decisions": unresolved_decisions,
                    },
                    {
                        "kind": "mission_status_changed",
                        "status": str(settled.mission.status),
                    },
                ]
            )
            event = await self._append_event_on_connection(
                conn,
                mission=settled.mission,
                event_type=(
                    FinancialMissionEventType.COMPLETED
                    if settled.mission.status == FinancialMissionStatus.COMPLETED
                    else FinancialMissionEventType.PROGRESS_UPDATED
                ),
                command_id=command_id,
                command_hash=command_hash,
                payload={"changes": change_payloads},
            )
            return FinancialMissionCommit(snapshot=settled, event=event)

    async def archive_chat_terminal(
        self,
        *,
        user_id: str,
        mission_id: UUID,
        command_id: str,
        command_hash: str,
        origin_session_id: str,
        chat_run_id: str,
        status: FinancialMissionChatTerminalStatus,
        document_id: str | None,
        graph_id: str | None,
        artifact_ids: Sequence[str],
        usage: Mapping[str, Any],
        tokens_used: int,
        resources: Sequence[FinancialMissionResourceInput],
        error: Mapping[str, Any] | None,
        now: datetime,
        connection: asyncpg.Connection | None = None,
    ) -> FinancialMissionCommit:
        """Archive one canonical terminal from the Mission's original Chat."""

        if tokens_used < 0:
            raise FinancialMissionInvariantError("tokens_used cannot be negative")

        @asynccontextmanager
        async def _connection_scope():
            if connection is not None:
                yield connection
                return
            async with self._memory._transaction_connection() as owned_connection:
                yield owned_connection

        async with _connection_scope() as conn:
            mission = await self._lock_mission_on_connection(
                conn,
                user_id=user_id,
                mission_id=mission_id,
            )
            replay = await self._idempotent_commit_on_connection(
                conn,
                mission=mission,
                command_id=command_id,
                command_hash=command_hash,
            )
            if replay is not None:
                return replay
            if mission.origin_session_id != origin_session_id:
                raise FinancialMissionConflictError(
                    "Chat terminal does not belong to the Mission origin session"
                )
            if mission.status == FinancialMissionStatus.CANCELLED:
                raise FinancialMissionConflictError(
                    "a cancelled Financial Mission cannot archive a new Chat terminal"
                )
            if (
                mission.status == FinancialMissionStatus.COMPLETED
                and status != FinancialMissionChatTerminalStatus.COMPLETED
            ):
                raise FinancialMissionConflictError(
                    "a completed Financial Mission cannot regress to a failed or "
                    "cancelled Chat terminal"
                )

            snapshot = await self._required_snapshot_on_connection(
                conn,
                user_id=user_id,
                mission_id=mission_id,
            )
            running_nodes = [
                node
                for node in snapshot.nodes
                if node.status == FinancialMissionNodeStatus.RUNNING
            ]
            if len(running_nodes) > 1:
                raise FinancialMissionInvariantError(
                    "a Financial Mission cannot archive with multiple running nodes"
                )
            running_node = running_nodes[0] if running_nodes else None
            new_version = mission.version + 1
            terminal_marker = FinancialMissionResourceInput(
                kind=FinancialMissionResourceKind.DECISION,
                resource_key=f"chat-terminal-marker:{chat_run_id}",
                payload={
                    "scope": "mission",
                    "resolved": True,
                    "origin_session_id": origin_session_id,
                    "chat_run_id": chat_run_id,
                    "terminal_status": str(status),
                    "error": dict(error) if error is not None else None,
                },
            )
            resource_proofs = await self._upsert_resources_on_connection(
                conn,
                mission=mission,
                resources=(terminal_marker,),
                version=new_version,
                now=now,
                force_node_id=None,
            )

            if status == FinancialMissionChatTerminalStatus.COMPLETED:
                resource_proofs.extend(
                    await self._upsert_resources_on_connection(
                        conn,
                        mission=mission,
                        resources=resources,
                        version=new_version,
                        now=now,
                        force_node_id=(
                            running_node.id if running_node is not None else None
                        ),
                    )
                )
                terminal_resource = FinancialMissionResourceInput(
                    kind=FinancialMissionResourceKind.DELIVERABLE,
                    resource_key=f"chat-terminal:{chat_run_id}",
                    payload={
                        "scope": "mission",
                        "chat_run_id": chat_run_id,
                        "document_id": document_id,
                        "graph_id": graph_id,
                        "artifact_ids": list(artifact_ids),
                        "usage": dict(usage),
                    },
                )
                resource_proofs.extend(
                    await self._upsert_resources_on_connection(
                        conn,
                        mission=mission,
                        resources=(terminal_resource,),
                        version=new_version,
                        now=now,
                        force_node_id=None,
                    )
                )

            if running_node is not None:
                if status == FinancialMissionChatTerminalStatus.COMPLETED:
                    node_status = FinancialMissionNodeStatus.SUCCEEDED
                    executed_input_fingerprint = running_node.input_fingerprint
                    executed_ledger_revision = mission.active_ledger_revision
                    output_fingerprint = canonical_payload_sha256(
                        {
                            "input_fingerprint": running_node.input_fingerprint,
                            "document_id": document_id,
                            "graph_id": graph_id,
                            "artifact_ids": list(artifact_ids),
                            "resource_proofs": sorted(resource_proofs),
                        }
                    )
                    last_error = None
                else:
                    node_status = (
                        FinancialMissionNodeStatus.FAILED
                        if status == FinancialMissionChatTerminalStatus.FAILED
                        else FinancialMissionNodeStatus.PENDING
                    )
                    executed_input_fingerprint = running_node.executed_input_fingerprint
                    executed_ledger_revision = running_node.executed_ledger_revision
                    output_fingerprint = running_node.output_fingerprint
                    last_error = error
                await conn.execute(
                    """
                    UPDATE memory.financial_mission_nodes
                    SET status = $4, executed_input_fingerprint = $5,
                        executed_ledger_revision = $6,
                        output_fingerprint = $7, last_error = $8::jsonb,
                        updated_at = $9
                    WHERE user_id = $1 AND mission_id = $2 AND id = $3
                    """,
                    user_id,
                    mission_id,
                    running_node.id,
                    str(node_status),
                    executed_input_fingerprint,
                    executed_ledger_revision,
                    output_fingerprint,
                    (
                        json.dumps(dict(last_error), ensure_ascii=False)
                        if last_error is not None
                        else None
                    ),
                    now,
                )

            provisional = mission.model_copy(
                update={
                    "tokens_used": mission.tokens_used + tokens_used,
                    "version": new_version,
                    "updated_at": now,
                }
            )
            await self._refresh_graph_fingerprints_on_connection(
                conn,
                mission=provisional,
                now=now,
            )
            forced_status = (
                FinancialMissionStatus.FAILED
                if status == FinancialMissionChatTerminalStatus.FAILED
                or mission.status == FinancialMissionStatus.FAILED
                else (
                    FinancialMissionStatus.BLOCKED
                    if status == FinancialMissionChatTerminalStatus.CANCELLED
                    else None
                )
            )
            (
                settled,
                evaluation,
                unresolved_decisions,
            ) = await self._settle_mission_on_connection(
                conn,
                mission=mission,
                new_version=new_version,
                tokens_used=provisional.tokens_used,
                now=now,
                forced_status=forced_status,
                block_if_incomplete=(
                    status == FinancialMissionChatTerminalStatus.COMPLETED
                ),
            )
            event = await self._append_event_on_connection(
                conn,
                mission=settled.mission,
                event_type=(
                    FinancialMissionEventType.COMPLETED
                    if settled.mission.status == FinancialMissionStatus.COMPLETED
                    else FinancialMissionEventType.CHAT_TERMINAL_ARCHIVED
                ),
                command_id=command_id,
                command_hash=command_hash,
                payload={
                    "changes": [
                        {
                            "kind": "chat_terminal_archived",
                            "origin_session_id": origin_session_id,
                            "chat_run_id": chat_run_id,
                            "terminal_status": str(status),
                            "node_id": (
                                str(running_node.id)
                                if running_node is not None
                                else None
                            ),
                            "document_id": document_id,
                            "graph_id": graph_id,
                            "artifact_ids": list(artifact_ids),
                        },
                        {
                            "kind": "acceptance_evaluated",
                            "satisfied_clause_ids": list(
                                evaluation.satisfied_clause_ids
                            ),
                            "unsatisfied_clause_ids": list(
                                evaluation.unsatisfied_clause_ids
                            ),
                            "unresolved_decisions": unresolved_decisions,
                        },
                        {
                            "kind": "mission_status_changed",
                            "status": str(settled.mission.status),
                        },
                    ]
                },
            )
            return FinancialMissionCommit(snapshot=settled, event=event)

    @staticmethod
    def _resource_producer_is_current(
        snapshot: FinancialMissionSnapshot,
        resource: FinancialMissionResource,
    ) -> bool:
        if resource.payload.get("invalidated") is True:
            return False
        if resource.node_id is None:
            return resource.payload.get("scope") == "mission"
        nodes = {item.id: item for item in snapshot.nodes}
        node = nodes.get(resource.node_id)
        return bool(
            node is not None
            and node.status == FinancialMissionNodeStatus.SUCCEEDED
            and node.executed_input_fingerprint == node.input_fingerprint
        )

    @staticmethod
    def _evaluate_acceptance(
        snapshot: FinancialMissionSnapshot,
    ) -> FinancialMissionAcceptanceEvaluation:
        bindings = validate_financial_mission_acceptance_bindings(
            list(snapshot.mission.acceptance_clauses),
            list(snapshot.nodes),
        )
        valid_resources = [
            item
            for item in snapshot.resources
            if PostgresFinancialMissionStore._resource_producer_is_current(
                snapshot,
                item,
            )
        ]
        selected_ids = set(
            snapshot.mission.outcome_evaluation_plan.clause_ids
            or tuple(clause.clause_id for clause in snapshot.mission.acceptance_clauses)
        )
        satisfied: list[str] = []
        unsatisfied: list[str] = []
        for clause in snapshot.mission.acceptance_clauses:
            if clause.clause_id not in selected_ids:
                continue
            producer = bindings[clause.clause_id]
            producer_resources = [
                item for item in valid_resources if item.node_id == producer.id
            ]
            evidence_keys = {
                item.resource_key
                for item in producer_resources
                if item.kind == FinancialMissionResourceKind.EVIDENCE_LINK
                and item.payload.get("declared_evidence_key") is True
            }
            deliverable_keys = {
                item.resource_key
                for item in producer_resources
                if item.kind == FinancialMissionResourceKind.DELIVERABLE
            }
            metric_pairs = {
                (
                    str(item.payload.get("metric_key")),
                    (
                        str(item.payload["scenario_id"])
                        if item.payload.get("scenario_id") is not None
                        else None
                    ),
                )
                for item in producer_resources
                if item.kind == FinancialMissionResourceKind.FINDING
                and item.payload.get("metric_key") is not None
            }
            if clause.type == "required_evidence":
                clause_satisfied = clause.evidence_key in evidence_keys
            elif clause.type == "required_deliverable":
                clause_satisfied = clause.deliverable_key in deliverable_keys
            elif clause.type == "required_metric":
                clause_satisfied = (
                    clause.metric_key,
                    clause.scenario_id,
                ) in metric_pairs
            else:
                clause_satisfied = any(
                    scenario_id == clause.scenario_id
                    for _metric_key, scenario_id in metric_pairs
                ) and all(
                    (metric_key, clause.scenario_id) in metric_pairs
                    for metric_key in clause.required_metrics
                )
            target = satisfied if clause_satisfied else unsatisfied
            target.append(clause.clause_id)
        return FinancialMissionAcceptanceEvaluation(
            satisfied_clause_ids=tuple(satisfied),
            unsatisfied_clause_ids=tuple(unsatisfied),
        )

    async def _upsert_resources_on_connection(
        self,
        conn: Any,
        *,
        mission: FinancialMission,
        resources: Sequence[FinancialMissionResourceInput],
        version: int,
        now: datetime,
        force_node_id: UUID | None,
    ) -> list[tuple[str, str, str]]:
        if not resources:
            return []
        node_rows = await conn.fetch(
            """
            SELECT id FROM memory.financial_mission_nodes
            WHERE user_id = $1 AND mission_id = $2
            """,
            mission.user_id,
            mission.id,
        )
        valid_node_ids = {row["id"] for row in node_rows}
        if force_node_id is not None and force_node_id not in valid_node_ids:
            raise FinancialMissionInvariantError(
                "Mission resource producer node does not belong to the Mission"
            )
        proofs: list[tuple[str, str, str]] = []
        for resource in resources:
            if (
                force_node_id is not None
                and resource.node_id is not None
                and resource.node_id != force_node_id
            ):
                raise FinancialMissionInvariantError(
                    "Mission resource belongs to a different progress node"
                )
            node_id = force_node_id or resource.node_id
            if node_id is not None and node_id not in valid_node_ids:
                raise FinancialMissionInvariantError(
                    "Mission resource references an unknown producer node"
                )
            payload = dict(resource.payload)
            if node_id is None:
                payload["scope"] = "mission"
            canonical_hash = canonical_payload_sha256(payload)
            if (
                resource.content_hash is not None
                and resource.content_hash != canonical_hash
            ):
                raise FinancialMissionInvariantError(
                    "Mission resource content_hash does not match its payload"
                )
            content_hash = canonical_hash
            proofs.append((str(resource.kind), resource.resource_key, content_hash))
            await conn.execute(
                """
                INSERT INTO memory.financial_mission_resources (
                    id, user_id, mission_id, node_id,
                    kind, resource_key, payload, content_hash,
                    created_version, updated_version, created_at, updated_at
                ) VALUES (
                    $1, $2, $3, $4,
                    $5, $6, $7::jsonb, $8,
                    $9, $9, $10, $10
                )
                ON CONFLICT (mission_id, kind, resource_key) DO UPDATE SET
                    user_id = EXCLUDED.user_id,
                    node_id = EXCLUDED.node_id,
                    payload = EXCLUDED.payload,
                    content_hash = EXCLUDED.content_hash,
                    updated_version = EXCLUDED.updated_version,
                    updated_at = EXCLUDED.updated_at
                """,
                uuid4(),
                mission.user_id,
                mission.id,
                node_id,
                str(resource.kind),
                resource.resource_key,
                json.dumps(payload, ensure_ascii=False),
                content_hash,
                version,
                now,
            )
        return proofs

    async def _settle_mission_on_connection(
        self,
        conn: Any,
        *,
        mission: FinancialMission,
        new_version: int,
        tokens_used: int,
        now: datetime,
        forced_status: FinancialMissionStatus | None = None,
        block_if_incomplete: bool = False,
    ) -> tuple[FinancialMissionSnapshot, FinancialMissionAcceptanceEvaluation, bool]:
        current = await self._required_snapshot_on_connection(
            conn,
            user_id=mission.user_id,
            mission_id=mission.id,
        )
        evaluation = self._evaluate_acceptance(current)
        bindings = validate_financial_mission_acceptance_bindings(
            list(current.mission.acceptance_clauses),
            list(current.nodes),
        )
        unsatisfied_by_node: dict[UUID, list[str]] = defaultdict(list)
        for clause_id in evaluation.unsatisfied_clause_ids:
            producer = bindings[clause_id]
            if producer.status == FinancialMissionNodeStatus.SUCCEEDED:
                unsatisfied_by_node[producer.id].append(clause_id)
        if unsatisfied_by_node:
            if not (block_if_incomplete or forced_status is not None):
                node_keys = {node.id: node.node_key for node in current.nodes}
                details = ", ".join(
                    f"{node_keys[node_id]}=[{', '.join(clause_ids)}]"
                    for node_id, clause_ids in unsatisfied_by_node.items()
                )
                raise FinancialMissionInvariantError(
                    "Mission nodes cannot succeed before their bound acceptance "
                    f"clauses are satisfied: {details}"
                )
            for node_id, clause_ids in unsatisfied_by_node.items():
                await conn.execute(
                    """
                    UPDATE memory.financial_mission_nodes
                    SET status = 'failed', last_error = $4::jsonb, updated_at = $5
                    WHERE user_id = $1 AND mission_id = $2 AND id = $3
                    """,
                    mission.user_id,
                    mission.id,
                    node_id,
                    json.dumps(
                        {
                            "code": "mission_acceptance_unmet",
                            "message": (
                                "The node's verified resources did not satisfy its "
                                "bound acceptance clauses."
                            ),
                            "unsatisfied_clause_ids": clause_ids,
                        },
                        ensure_ascii=False,
                    ),
                    now,
                )
            current = await self._required_snapshot_on_connection(
                conn,
                user_id=mission.user_id,
                mission_id=mission.id,
            )
            evaluation = self._evaluate_acceptance(current)
        active_nodes = [
            node
            for node in current.nodes
            if node.status != FinancialMissionNodeStatus.CANCELLED
        ]
        all_nodes_fresh = bool(active_nodes) and all(
            node.status == FinancialMissionNodeStatus.SUCCEEDED
            and node_execution_is_current(
                node,
                ledger_revision=current.mission.active_ledger_revision,
            )
            for node in active_nodes
        )
        unresolved_decisions = any(
            resource.kind == FinancialMissionResourceKind.DECISION
            and resource.payload.get("resolved") is False
            and self._resource_producer_is_current(current, resource)
            for resource in current.resources
        )
        has_failed_node = any(
            node.status == FinancialMissionNodeStatus.FAILED for node in active_nodes
        )
        completed = (
            evaluation.satisfied
            and all_nodes_fresh
            and not unresolved_decisions
            and not has_failed_node
        )
        effective_states = derive_node_effective_states(
            current.nodes,
            current.edges,
            ledger_revision=current.mission.active_ledger_revision,
        )
        no_progress = not any(
            state
            in {
                FinancialMissionNodeEffectiveState.READY,
                FinancialMissionNodeEffectiveState.STALE,
                FinancialMissionNodeEffectiveState.RUNNING,
            }
            for state in effective_states.values()
        )
        exhausted = (
            mission.token_budget is not None and tokens_used >= mission.token_budget
        ) or (mission.deadline_at is not None and mission.deadline_at <= now)

        if forced_status is not None:
            mission_status = forced_status
            completed_at = None
        elif completed:
            mission_status = FinancialMissionStatus.COMPLETED
            completed_at = now
        elif block_if_incomplete or exhausted or unresolved_decisions:
            mission_status = FinancialMissionStatus.BLOCKED
            completed_at = None
        elif no_progress and has_failed_node:
            mission_status = FinancialMissionStatus.FAILED
            completed_at = None
        elif no_progress:
            mission_status = FinancialMissionStatus.BLOCKED
            completed_at = None
        else:
            mission_status = FinancialMissionStatus.ACTIVE
            completed_at = None

        row = await conn.fetchrow(
            """
            UPDATE memory.financial_missions
            SET status = $3, tokens_used = $4, completed_at = $5,
                version = $6, updated_at = $7
            WHERE user_id = $1 AND id = $2 AND version = $8
            RETURNING *
            """,
            mission.user_id,
            mission.id,
            str(mission_status),
            tokens_used,
            completed_at,
            new_version,
            now,
            mission.version,
        )
        if row is None:
            raise FinancialMissionConflictError("Mission version changed")
        settled = await self._required_snapshot_on_connection(
            conn,
            user_id=mission.user_id,
            mission_id=mission.id,
        )
        return settled, evaluation, unresolved_decisions

    @staticmethod
    async def _invalidate_resources_on_ledger(
        conn: Any,
        *,
        mission: FinancialMission,
        event_id: UUID,
        version: int,
        now: datetime,
    ) -> tuple[str, ...]:
        """Stamp published Mission evidence as retired by one Ledger event."""

        rows = await conn.fetch(
            """
            SELECT resource.*
            FROM memory.financial_mission_resources AS resource
            JOIN memory.financial_mission_nodes AS node
              ON node.id = resource.node_id
            WHERE resource.user_id = $1 AND resource.mission_id = $2
              AND node.status <> 'cancelled'
            ORDER BY resource.resource_key
            FOR UPDATE OF resource
            """,
            mission.user_id,
            mission.id,
        )
        invalidated: list[str] = []
        for row in rows:
            resource = _resource_from_row(row)
            payload = dict(resource.payload)
            payload["invalidated"] = True
            payload["invalidated_by_ledger_event_id"] = str(event_id)
            payload["invalidated_at"] = now.isoformat()
            await conn.execute(
                """
                UPDATE memory.financial_mission_resources
                SET payload = $4::jsonb, content_hash = $5,
                    updated_version = $6, updated_at = $7
                WHERE user_id = $1 AND mission_id = $2 AND id = $3
                """,
                mission.user_id,
                mission.id,
                resource.id,
                json.dumps(payload, ensure_ascii=False),
                canonical_payload_sha256(payload),
                version,
                now,
            )
            invalidated.append(resource.resource_key)
        return tuple(invalidated)

    async def invalidate_missions_for_ledger(
        self,
        *,
        user_id: str,
        ledger_id: UUID,
        event_id: UUID,
        frontier_revision: int,
        event_command_hash: str,
        ledger_revision: int,
        now: datetime,
    ) -> tuple[FinancialMissionCommit, ...]:
        if frontier_revision <= 0:
            raise FinancialMissionInvariantError("frontier revision must be positive")
        if ledger_revision < frontier_revision:
            raise FinancialMissionInvariantError(
                "observed Ledger revision precedes the invalidation frontier"
            )
        commits: list[FinancialMissionCommit] = []
        async with self._memory._transaction_connection() as conn:
            # A terminal Mission is a record of what was concluded against its
            # pinned revision; a later Ledger write must not reopen it, grow its
            # event log, or restamp its evidence. Whether a conclusion predates
            # newer data is a read-time comparison against the live frontier.
            rows = await conn.fetch(
                """
                SELECT * FROM memory.financial_missions
                WHERE user_id = $1 AND ledger_id = $2
                  AND status IN ('active', 'blocked')
                ORDER BY id
                FOR UPDATE
                """,
                user_id,
                ledger_id,
            )
            for row in rows:
                mission = _mission_from_row(row)
                command_id = f"ledger-invalidation:{event_id}"
                payload_seed = {
                    "operation": "ledger_invalidation",
                    "event_id": str(event_id),
                    "ledger_id": str(ledger_id),
                }
                command_hash = event_command_hash
                if command_hash != canonical_payload_sha256(payload_seed):
                    raise FinancialMissionInvariantError(
                        "ledger event command hash is not canonical"
                    )
                replay = await self._idempotent_commit_on_connection(
                    conn,
                    mission=mission,
                    command_id=command_id,
                    command_hash=command_hash,
                )
                if replay is not None:
                    commits.append(replay)
                    continue
                new_version = mission.version + 1
                next_revision = _forward_ledger_revision(
                    current=mission.active_ledger_revision,
                    proposed=ledger_revision,
                )
                if next_revision == mission.active_ledger_revision:
                    row = await conn.fetchrow(
                        """
                        UPDATE memory.financial_missions
                        SET version = $3, updated_at = $4
                        WHERE user_id = $1 AND id = $2 AND version = $5
                        RETURNING *
                        """,
                        user_id,
                        mission.id,
                        new_version,
                        now,
                        mission.version,
                    )
                    if row is None:
                        raise FinancialMissionConflictError("Mission version changed")
                    current = _mission_from_row(row)
                    event = await self._append_event_on_connection(
                        conn,
                        mission=current,
                        event_type=FinancialMissionEventType.INVALIDATED,
                        command_id=command_id,
                        command_hash=command_hash,
                        payload={
                            "changes": [
                                {
                                    "kind": "ledger_invalidation_ignored",
                                    "event_id": str(event_id),
                                    "frontier_revision": frontier_revision,
                                    "ledger_revision": ledger_revision,
                                    "current_ledger_revision": (
                                        mission.active_ledger_revision
                                    ),
                                }
                            ]
                        },
                    )
                    snapshot = await self._required_snapshot_on_connection(
                        conn,
                        user_id=user_id,
                        mission_id=mission.id,
                    )
                    commits.append(
                        FinancialMissionCommit(snapshot=snapshot, event=event)
                    )
                    continue
                # Node staleness is derived from the Mission's pinned revision,
                # so advancing it is enough; the recorded execution facts stay
                # intact. Only published evidence needs an explicit stamp,
                # because downstream readers hold it by resource key.
                invalidated_resource_keys = await self._invalidate_resources_on_ledger(
                    conn,
                    mission=mission,
                    event_id=event_id,
                    version=new_version,
                    now=now,
                )
                mission_row = await conn.fetchrow(
                    """
                    UPDATE memory.financial_missions
                    SET active_ledger_revision = $3,
                        status = 'active',
                        version = $4, updated_at = $5
                    WHERE user_id = $1 AND id = $2 AND version = $6
                    RETURNING *
                    """,
                    user_id,
                    mission.id,
                    next_revision,
                    new_version,
                    now,
                    mission.version,
                )
                if mission_row is None:
                    raise FinancialMissionConflictError("Mission version changed")
                snapshot = await self._required_snapshot_on_connection(
                    conn,
                    user_id=user_id,
                    mission_id=mission.id,
                )
                event = await self._append_event_on_connection(
                    conn,
                    mission=snapshot.mission,
                    event_type=FinancialMissionEventType.INVALIDATED,
                    command_id=command_id,
                    command_hash=command_hash,
                    payload={
                        "changes": [
                            {
                                "kind": "ledger_revision_advanced",
                                "event_id": str(event_id),
                                "frontier_revision": frontier_revision,
                                "ledger_revision": ledger_revision,
                                "invalidated_resource_keys": list(
                                    invalidated_resource_keys
                                ),
                            }
                        ]
                    },
                )
                commits.append(FinancialMissionCommit(snapshot=snapshot, event=event))
        return tuple(commits)

    async def mark_ledger_unavailable(
        self,
        *,
        user_id: str,
        ledger_id: UUID,
        event_id: UUID,
        frontier_revision: int,
        event_command_hash: str,
        now: datetime,
    ) -> tuple[FinancialMissionCommit, ...]:
        if frontier_revision <= 0:
            raise FinancialMissionInvariantError("frontier revision must be positive")
        payload_seed = {
            "operation": "ledger_invalidation",
            "event_id": str(event_id),
            "ledger_id": str(ledger_id),
        }
        if event_command_hash != canonical_payload_sha256(payload_seed):
            raise FinancialMissionInvariantError(
                "ledger event command hash is not canonical"
            )
        commits: list[FinancialMissionCommit] = []
        async with self._memory._transaction_connection() as conn:
            rows = await conn.fetch(
                """
                SELECT * FROM memory.financial_missions
                WHERE user_id = $1 AND ledger_id = $2
                  AND status IN ('active', 'blocked')
                ORDER BY id
                FOR UPDATE
                """,
                user_id,
                ledger_id,
            )
            for row in rows:
                mission = _mission_from_row(row)
                command_id = f"ledger-invalidation:{event_id}"
                replay = await self._idempotent_commit_on_connection(
                    conn,
                    mission=mission,
                    command_id=command_id,
                    command_hash=event_command_hash,
                )
                if replay is not None:
                    commits.append(replay)
                    continue
                new_version = mission.version + 1
                # A deleted Ledger makes recorded executions unverifiable, but
                # it does not unmake them: succeeded steps keep their status and
                # semantic proof and lose only the Ledger position, which the
                # derived state reads as stale. Only an in-flight step is
                # interrupted, because it cannot finish against absent data.
                await conn.execute(
                    """
                    UPDATE memory.financial_mission_nodes
                    SET executed_ledger_revision = NULL, updated_at = $3
                    WHERE user_id = $1 AND mission_id = $2
                      AND status = 'succeeded'
                    """,
                    user_id,
                    mission.id,
                    now,
                )
                await conn.execute(
                    """
                    UPDATE memory.financial_mission_nodes
                    SET status = 'pending', last_error = $3::jsonb, updated_at = $4
                    WHERE user_id = $1 AND mission_id = $2
                      AND status = 'running'
                    """,
                    user_id,
                    mission.id,
                    json.dumps(
                        {
                            "code": "LEDGER_UNAVAILABLE",
                            "message": "source Ledger was deleted",
                        }
                    ),
                    now,
                )
                invalidated_resource_keys = await self._invalidate_resources_on_ledger(
                    conn,
                    mission=mission,
                    event_id=event_id,
                    version=new_version,
                    now=now,
                )
                mission_row = await conn.fetchrow(
                    """
                    UPDATE memory.financial_missions
                    SET status = 'blocked',
                        version = $3, updated_at = $4
                    WHERE user_id = $1 AND id = $2 AND version = $5
                    RETURNING *
                    """,
                    user_id,
                    mission.id,
                    new_version,
                    now,
                    mission.version,
                )
                if mission_row is None:
                    raise FinancialMissionConflictError("Mission version changed")
                snapshot = await self._required_snapshot_on_connection(
                    conn,
                    user_id=user_id,
                    mission_id=mission.id,
                )
                event = await self._append_event_on_connection(
                    conn,
                    mission=snapshot.mission,
                    event_type=FinancialMissionEventType.INVALIDATED,
                    command_id=command_id,
                    command_hash=event_command_hash,
                    payload={
                        "changes": [
                            {
                                "kind": "ledger_unavailable",
                                "event_id": str(event_id),
                                "frontier_revision": frontier_revision,
                                "invalidated_resource_keys": list(
                                    invalidated_resource_keys
                                ),
                            }
                        ]
                    },
                )
                commits.append(FinancialMissionCommit(snapshot=snapshot, event=event))
        return tuple(commits)

    async def _replace_graph_on_connection(
        self,
        conn: Any,
        *,
        mission: FinancialMission,
        graph: ReplaceFinancialMissionGraph,
        now: datetime,
    ) -> None:
        existing_rows = await conn.fetch(
            """
            SELECT * FROM memory.financial_mission_nodes
            WHERE user_id = $1 AND mission_id = $2
            FOR UPDATE
            """,
            mission.user_id,
            mission.id,
        )
        existing_nodes = [_node_from_row(row) for row in existing_rows]
        existing = {node.node_key: node for node in existing_nodes}
        incoming = {item.node_key: item for item in graph.nodes}
        edge_pairs = {
            (edge.prerequisite_node_key, edge.dependent_node_key)
            for edge in graph.edges
        }
        fingerprints = self._derive_graph_fingerprints(
            mission=mission,
            definitions=incoming,
            edge_pairs=edge_pairs,
            existing=existing,
        )
        # Display order is derived from the edges, never declared by the caller,
        # so the graph has exactly one representation of step ordering.
        positions = {
            node_key: index
            for index, node_key in enumerate(
                topological_node_keys(
                    [item.node_key for item in graph.nodes], edge_pairs
                )
            )
        }
        node_ids: dict[str, UUID] = {}
        for definition in graph.nodes:
            prior = existing.get(definition.node_key)
            node_id = prior.id if prior is not None else uuid4()
            node_ids[definition.node_key] = node_id
            fingerprint = fingerprints[definition.node_key]
            if prior is None:
                status = FinancialMissionNodeStatus.PENDING
                executed_input_fingerprint = None
                executed_ledger_revision = None
                output_fingerprint = None
                created_at = now
            else:
                status = prior.status
                if status == FinancialMissionNodeStatus.CANCELLED:
                    status = FinancialMissionNodeStatus.PENDING
                if (
                    status
                    in {
                        FinancialMissionNodeStatus.RUNNING,
                        FinancialMissionNodeStatus.FAILED,
                    }
                    and prior.input_fingerprint != fingerprint
                ):
                    status = FinancialMissionNodeStatus.PENDING
                executed_input_fingerprint = prior.executed_input_fingerprint
                executed_ledger_revision = prior.executed_ledger_revision
                output_fingerprint = prior.output_fingerprint
                created_at = prior.created_at
            await conn.execute(
                """
                INSERT INTO memory.financial_mission_nodes (
                    id, user_id, mission_id, node_key, kind, executor,
                    title, instruction, spec, status, position,
                    input_fingerprint, executed_input_fingerprint,
                    executed_ledger_revision,
                    output_fingerprint, last_error, created_at, updated_at
                ) VALUES (
                    $1, $2, $3, $4, $5, $6,
                    $7, $8, $9::jsonb, $10, $11,
                    $12, $13, $14, $15, NULL, $16, $17
                )
                ON CONFLICT (mission_id, node_key) DO UPDATE SET
                    kind = EXCLUDED.kind,
                    executor = EXCLUDED.executor,
                    title = EXCLUDED.title,
                    instruction = EXCLUDED.instruction,
                    spec = EXCLUDED.spec,
                    status = EXCLUDED.status,
                    position = EXCLUDED.position,
                    input_fingerprint = EXCLUDED.input_fingerprint,
                    executed_input_fingerprint = EXCLUDED.executed_input_fingerprint,
                    executed_ledger_revision = EXCLUDED.executed_ledger_revision,
                    output_fingerprint = EXCLUDED.output_fingerprint,
                    last_error = NULL,
                    updated_at = EXCLUDED.updated_at
                """,
                node_id,
                mission.user_id,
                mission.id,
                definition.node_key,
                str(definition.kind),
                definition.executor,
                definition.title,
                definition.instruction,
                json.dumps(definition.spec, ensure_ascii=False),
                str(status),
                positions[definition.node_key],
                fingerprint,
                executed_input_fingerprint,
                executed_ledger_revision,
                output_fingerprint,
                created_at,
                now,
            )

        removed_ids = [node.id for key, node in existing.items() if key not in incoming]
        if removed_ids:
            await conn.execute(
                """
                UPDATE memory.financial_mission_nodes
                SET status = 'cancelled', updated_at = $4
                WHERE user_id = $1 AND mission_id = $2
                  AND id = ANY($3::uuid[])
                """,
                mission.user_id,
                mission.id,
                removed_ids,
                now,
            )

        await conn.execute(
            """
            DELETE FROM memory.financial_mission_edges
            WHERE user_id = $1 AND mission_id = $2
            """,
            mission.user_id,
            mission.id,
        )
        if graph.edges:
            await conn.executemany(
                """
                INSERT INTO memory.financial_mission_edges (
                    user_id, mission_id, prerequisite_node_id,
                    dependent_node_id, created_at
                ) VALUES ($1, $2, $3, $4, $5)
                """,
                [
                    (
                        mission.user_id,
                        mission.id,
                        node_ids[edge.prerequisite_node_key],
                        node_ids[edge.dependent_node_key],
                        now,
                    )
                    for edge in graph.edges
                ],
            )

    @staticmethod
    def _derive_graph_fingerprints(
        *,
        mission: FinancialMission,
        definitions: Mapping[str, FinancialMissionNodeDefinition],
        edge_pairs: set[tuple[str, str]],
        existing: Mapping[str, FinancialMissionNode],
    ) -> dict[str, str]:
        order = topological_node_keys(list(definitions), edge_pairs)
        prerequisites: dict[str, list[str]] = defaultdict(list)
        for prerequisite, dependent in edge_pairs:
            prerequisites[dependent].append(prerequisite)
        semantic_fingerprint = mission_semantic_fingerprint(mission)
        result: dict[str, str] = {}
        for node_key in order:
            definition = definitions[node_key]
            dependency_proofs: list[dict[str, Any]] = []
            for dependency_key in sorted(prerequisites[node_key]):
                dependency = existing.get(dependency_key)
                dependency_current = result[dependency_key]
                dependency_fresh = bool(
                    dependency is not None
                    and dependency.status == FinancialMissionNodeStatus.SUCCEEDED
                    and dependency.executed_input_fingerprint == dependency_current
                    and dependency.output_fingerprint is not None
                )
                dependency_proofs.append(
                    {
                        "node_key": dependency_key,
                        "input_fingerprint": dependency_current,
                        "output_fingerprint": (
                            dependency.output_fingerprint if dependency_fresh else None
                        ),
                    }
                )
            result[node_key] = canonical_payload_sha256(
                {
                    "mission": semantic_fingerprint,
                    "node": definition.model_dump(mode="json"),
                    "dependencies": dependency_proofs,
                }
            )
        return result

    async def _snapshot_on_connection(
        self,
        conn: Any,
        *,
        user_id: str,
        mission_id: UUID,
    ) -> FinancialMissionSnapshot | None:
        mission_row = await conn.fetchrow(
            """
            SELECT * FROM memory.financial_missions
            WHERE user_id = $1 AND id = $2
            """,
            user_id,
            mission_id,
        )
        if mission_row is None:
            return None
        node_rows = await conn.fetch(
            """
            SELECT * FROM memory.financial_mission_nodes
            WHERE user_id = $1 AND mission_id = $2
            ORDER BY position, node_key, id
            """,
            user_id,
            mission_id,
        )
        edge_rows = await conn.fetch(
            """
            SELECT * FROM memory.financial_mission_edges
            WHERE user_id = $1 AND mission_id = $2
            ORDER BY prerequisite_node_id, dependent_node_id
            """,
            user_id,
            mission_id,
        )
        resource_rows = await conn.fetch(
            """
            SELECT * FROM memory.financial_mission_resources
            WHERE user_id = $1 AND mission_id = $2
            ORDER BY kind, resource_key, id
            """,
            user_id,
            mission_id,
        )
        return FinancialMissionSnapshot(
            mission=_mission_from_row(mission_row),
            nodes=tuple(_node_from_row(row) for row in node_rows),
            edges=tuple(_edge_from_row(row) for row in edge_rows),
            resources=tuple(_resource_from_row(row) for row in resource_rows),
        )

    async def _required_snapshot_on_connection(
        self,
        conn: Any,
        *,
        user_id: str,
        mission_id: UUID,
    ) -> FinancialMissionSnapshot:
        snapshot = await self._snapshot_on_connection(
            conn,
            user_id=user_id,
            mission_id=mission_id,
        )
        if snapshot is None:
            raise FinancialMissionNotFoundError(f"Mission {mission_id} was not found")
        return snapshot

    async def _lock_mission_on_connection(
        self,
        conn: Any,
        *,
        user_id: str,
        mission_id: UUID,
    ) -> FinancialMission:
        row = await conn.fetchrow(
            """
            SELECT * FROM memory.financial_missions
            WHERE user_id = $1 AND id = $2
            FOR UPDATE
            """,
            user_id,
            mission_id,
        )
        if row is None:
            raise FinancialMissionNotFoundError(f"Mission {mission_id} was not found")
        return _mission_from_row(row)

    @staticmethod
    def _require_expected_version(
        mission: FinancialMission,
        expected_version: int,
    ) -> None:
        if mission.version != expected_version:
            raise FinancialMissionConflictError(
                f"Mission version is {mission.version}, expected {expected_version}"
            )

    async def _event_by_command_on_connection(
        self,
        conn: Any,
        *,
        user_id: str,
        mission_id: UUID,
        command_id: str,
    ) -> FinancialMissionEvent:
        row = await conn.fetchrow(
            """
            SELECT * FROM memory.financial_mission_events
            WHERE user_id = $1 AND mission_id = $2 AND command_id = $3
            """,
            user_id,
            mission_id,
            command_id,
        )
        if row is None:
            raise FinancialMissionInvariantError(
                "Mission command identity exists without its event"
            )
        return _event_from_row(row)

    async def _idempotent_commit_on_connection(
        self,
        conn: Any,
        *,
        mission: FinancialMission,
        command_id: str,
        command_hash: str,
    ) -> FinancialMissionCommit | None:
        row = await conn.fetchrow(
            """
            SELECT * FROM memory.financial_mission_events
            WHERE user_id = $1 AND mission_id = $2 AND command_id = $3
            """,
            mission.user_id,
            mission.id,
            command_id,
        )
        if row is None:
            return None
        event = _event_from_row(row)
        if event.command_hash != command_hash:
            raise FinancialMissionConflictError(
                "command id was reused with different content"
            )
        snapshot = await self._required_snapshot_on_connection(
            conn,
            user_id=mission.user_id,
            mission_id=mission.id,
        )
        return FinancialMissionCommit(
            snapshot=snapshot,
            event=event,
            already_applied=True,
        )

    async def _append_event_on_connection(
        self,
        conn: Any,
        *,
        mission: FinancialMission,
        event_type: FinancialMissionEventType,
        command_id: str,
        command_hash: str,
        payload: Mapping[str, Any],
    ) -> FinancialMissionEvent:
        row = await conn.fetchrow(
            """
            INSERT INTO memory.financial_mission_events (
                user_id, mission_id, seq, event_type,
                command_id, command_hash, payload, created_at
            ) VALUES ($1, $2, $3, $4, $5, $6, $7::jsonb, $8)
            RETURNING *
            """,
            mission.user_id,
            mission.id,
            mission.version,
            str(event_type),
            command_id,
            command_hash,
            json.dumps(payload, ensure_ascii=False),
            mission.updated_at,
        )
        return _event_from_row(row)

    async def _refresh_graph_fingerprints_on_connection(
        self,
        conn: Any,
        *,
        mission: FinancialMission,
        now: datetime,
    ) -> None:
        node_rows = await conn.fetch(
            """
            SELECT * FROM memory.financial_mission_nodes
            WHERE user_id = $1 AND mission_id = $2 AND status <> 'cancelled'
            FOR UPDATE
            """,
            mission.user_id,
            mission.id,
        )
        if not node_rows:
            return
        nodes = [_node_from_row(row) for row in node_rows]
        existing = {node.node_key: node for node in nodes}
        node_key_by_id = {node.id: node.node_key for node in nodes}
        edge_rows = await conn.fetch(
            """
            SELECT * FROM memory.financial_mission_edges
            WHERE user_id = $1 AND mission_id = $2
            """,
            mission.user_id,
            mission.id,
        )
        edge_pairs = {
            (
                node_key_by_id[row["prerequisite_node_id"]],
                node_key_by_id[row["dependent_node_id"]],
            )
            for row in edge_rows
        }
        definitions = {
            node.node_key: FinancialMissionNodeDefinition(
                node_key=node.node_key,
                kind=node.kind,
                executor=node.executor,
                title=node.title,
                instruction=node.instruction,
                spec=node.spec,
            )
            for node in nodes
        }
        fingerprints = self._derive_graph_fingerprints(
            mission=mission,
            definitions=definitions,
            edge_pairs=edge_pairs,
            existing=existing,
        )
        stale_running_ids = [
            node.id
            for node in nodes
            if node.status == FinancialMissionNodeStatus.RUNNING
            and node.input_fingerprint != fingerprints[node.node_key]
        ]
        await conn.executemany(
            """
            UPDATE memory.financial_mission_nodes
            SET input_fingerprint = $4,
                status = CASE WHEN id = ANY($5::uuid[]) THEN 'pending' ELSE status END,
                updated_at = $6
            WHERE user_id = $1 AND mission_id = $2 AND id = $3
            """,
            [
                (
                    mission.user_id,
                    mission.id,
                    node.id,
                    fingerprints[node.node_key],
                    stale_running_ids,
                    now,
                )
                for node in nodes
            ],
        )
