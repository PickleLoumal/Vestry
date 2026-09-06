"""Application service for durable Financial Missions."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any
from uuid import UUID, uuid5

from vestry.ledger.revision import LedgerRevisionNotFoundError
from vestry.mission.contracts import (
    ArchiveFinancialMissionChatTerminal,
    CreateFinancialMission,
    FinancialMission,
    FinancialMissionCommit,
    FinancialMissionEvent,
    FinancialMissionNotFoundError,
    FinancialMissionOutcomeEvaluationPlan,
    FinancialMissionProjection,
    FinancialMissionSnapshot,
    FinancialMissionStatus,
    ReplaceFinancialMissionGraph,
    UpdateFinancialMissionDefinition,
    UpdateFinancialMissionProgress,
    canonical_payload_sha256,
    financial_mission_id_for_command,
    project_financial_mission,
)
from vestry.mission.ledger_invalidation import LedgerInvalidationEvent
from vestry.mission.postgres import PostgresFinancialMissionStore

if TYPE_CHECKING:
    import asyncpg

    from vestry.ledger.revision import LedgerRevisionService


def _utc_now() -> datetime:
    return datetime.now(UTC)


_LEDGER_UNAVAILABLE_NAMESPACE = UUID("e98ea978-aedc-5bed-898b-4fbeb58b19e8")


def _ledger_event_command_payload(
    *,
    event_id: UUID,
    ledger_id: UUID,
) -> dict[str, Any]:
    # The event id alone is the command identity: revision metadata varies by
    # observer (e.g. the deletion path derives it per Mission), and folding it
    # into the hash would turn an idempotent replay into a version conflict.
    return {
        "operation": "ledger_invalidation",
        "event_id": str(event_id),
        "ledger_id": str(ledger_id),
    }


def _command_id(value: str) -> str:
    result = value.strip()
    if not result or len(result) > 192:
        raise ValueError("command_id must contain 1 to 192 characters")
    return result


def _normalized_plan(
    clauses: Sequence[Any],
    plan: FinancialMissionOutcomeEvaluationPlan,
) -> FinancialMissionOutcomeEvaluationPlan:
    clause_ids = tuple(item.clause_id for item in clauses)
    if plan.clause_ids:
        if set(plan.clause_ids) != set(clause_ids):
            raise ValueError(
                "outcome evaluation plan must reference every acceptance clause"
            )
        return plan
    return plan.model_copy(update={"clause_ids": clause_ids})


class FinancialMissionService:
    """Owner-scoped commands for the durable Mission control plane."""

    def __init__(
        self,
        store: PostgresFinancialMissionStore,
        *,
        clock: Callable[[], datetime] = _utc_now,
        revision_service: LedgerRevisionService | None = None,
    ) -> None:
        self._store = store
        self._clock = clock
        self._revision_service = revision_service

    def _now(self) -> datetime:
        value = self._clock()
        if value.tzinfo is None:
            raise ValueError("FinancialMissionService clock must be timezone-aware")
        return value.astimezone(UTC)

    async def create_mission(
        self,
        command: CreateFinancialMission,
        *,
        command_id: str,
        graph: ReplaceFinancialMissionGraph | None = None,
    ) -> FinancialMissionCommit:
        canonical_command_id = _command_id(command_id)
        mission_id = command.mission_id or financial_mission_id_for_command(
            user_id=command.user_id,
            origin_session_id=command.origin_session_id,
            command_id=canonical_command_id,
        )
        existing = await self._store.get_mission(
            user_id=command.user_id,
            mission_id=mission_id,
        )
        if existing is not None:
            if existing.mission.ledger_id != command.ledger_id:
                raise ValueError(
                    "The existing command-owned Mission belongs to another Ledger"
                )
            ledger_revision = existing.mission.active_ledger_revision
        else:
            ledger_revision = await self._pin_ledger_revision(
                user_id=command.user_id,
                ledger_id=command.ledger_id,
                fallback_revision=command.active_ledger_revision,
            )
        normalized = command.model_copy(
            update={
                "mission_id": mission_id,
                "outcome_evaluation_plan": _normalized_plan(
                    command.acceptance_clauses,
                    command.outcome_evaluation_plan,
                ),
                "active_ledger_revision": ledger_revision,
            }
        )
        command_payload = normalized.model_dump(mode="json")
        # The pinned revision is read server-side and advances with the Ledger.
        # The command id owns idempotency; a live read cannot poison it.
        command_payload.pop("active_ledger_revision", None)
        payload = {
            "operation": "create",
            "command": command_payload,
            "graph": graph.model_dump(mode="json") if graph is not None else None,
        }
        return await self._store.create_mission(
            normalized,
            command_id=canonical_command_id,
            command_hash=canonical_payload_sha256(payload),
            graph=graph,
            now=self._now(),
        )

    async def _pin_ledger_revision(
        self,
        *,
        user_id: str,
        ledger_id: UUID,
        fallback_revision: int | None,
    ) -> int | None:
        if self._revision_service is None:
            return fallback_revision
        try:
            return await self._revision_service.current(ledger_id=ledger_id)
        except LedgerRevisionNotFoundError:
            await self._mark_ledger_deleted(
                user_id=user_id,
                ledger_id=ledger_id,
                prior_revision=fallback_revision,
            )
            raise

    async def _mark_ledger_deleted(
        self,
        *,
        user_id: str,
        ledger_id: UUID,
        prior_revision: int | None,
    ) -> None:
        deletion_frontier = prior_revision + 1 if prior_revision is not None else 1
        deletion_event_id = uuid5(
            _LEDGER_UNAVAILABLE_NAMESPACE,
            f"{user_id}:{ledger_id}:deleted",
        )
        deletion_payload = _ledger_event_command_payload(
            event_id=deletion_event_id,
            ledger_id=ledger_id,
        )
        await self._store.mark_ledger_unavailable(
            user_id=user_id,
            ledger_id=ledger_id,
            event_id=deletion_event_id,
            frontier_revision=deletion_frontier,
            event_command_hash=canonical_payload_sha256(deletion_payload),
            now=self._now(),
        )

    async def list_missions(
        self,
        *,
        user_id: str,
        ledger_id: UUID | None = None,
        statuses: Sequence[FinancialMissionStatus] | None = None,
        limit: int = 100,
        cursor: str | None = None,
    ) -> list[FinancialMission]:
        before_mission_id: UUID | None = None
        if cursor is not None:
            try:
                before_mission_id = UUID(cursor)
            except (TypeError, ValueError) as exc:
                raise ValueError("Mission cursor must be a Mission UUID") from exc
        return await self._store.list_missions(
            user_id=user_id,
            ledger_id=ledger_id,
            statuses=statuses or (),
            limit=limit,
            before_mission_id=before_mission_id,
        )

    async def get_mission(
        self,
        *,
        user_id: str,
        mission_id: UUID,
        connection: asyncpg.Connection | None = None,
    ) -> FinancialMissionProjection | None:
        read_kwargs: dict[str, Any] = {
            "user_id": user_id,
            "mission_id": mission_id,
        }
        if connection is not None:
            read_kwargs["connection"] = connection
        snapshot = await self._store.get_mission(**read_kwargs)
        return project_financial_mission(snapshot) if snapshot is not None else None

    async def get_mission_snapshot(
        self,
        *,
        user_id: str,
        mission_id: UUID,
    ) -> FinancialMissionSnapshot | None:
        return await self._store.get_mission(user_id=user_id, mission_id=mission_id)

    async def get_mission_by_origin_session(
        self,
        *,
        user_id: str,
        origin_session_id: str,
    ) -> FinancialMissionProjection | None:
        snapshot = await self._store.get_mission_by_origin_session(
            user_id=user_id,
            origin_session_id=origin_session_id,
        )
        return project_financial_mission(snapshot) if snapshot is not None else None

    async def read_events(
        self,
        *,
        user_id: str,
        mission_id: UUID,
        after_seq: int = 0,
        limit: int = 200,
    ) -> tuple[FinancialMissionEvent, ...]:
        return await self._store.read_events(
            user_id=user_id,
            mission_id=mission_id,
            after_seq=after_seq,
            limit=limit,
        )

    async def update_definition(
        self,
        *,
        user_id: str,
        mission_id: UUID,
        expected_version: int,
        command_id: str,
        changes: UpdateFinancialMissionDefinition,
        graph: ReplaceFinancialMissionGraph | None = None,
    ) -> FinancialMissionCommit:
        canonical_command_id = _command_id(command_id)
        payload = {
            "operation": "update_definition",
            "changes": changes.model_dump(mode="json"),
            "graph": graph.model_dump(mode="json") if graph is not None else None,
        }
        return await self._store.update_definition(
            user_id=user_id,
            mission_id=mission_id,
            expected_version=expected_version,
            command_id=canonical_command_id,
            command_hash=canonical_payload_sha256(payload),
            changes=changes,
            graph=graph,
            now=self._now(),
        )

    async def replace_graph(
        self,
        *,
        user_id: str,
        mission_id: UUID,
        expected_version: int,
        command_id: str,
        graph: ReplaceFinancialMissionGraph,
    ) -> FinancialMissionCommit:
        canonical_command_id = _command_id(command_id)
        payload = {
            "operation": "replace_graph",
            "graph": graph.model_dump(mode="json"),
        }
        return await self._store.replace_graph(
            user_id=user_id,
            mission_id=mission_id,
            expected_version=expected_version,
            command_id=canonical_command_id,
            command_hash=canonical_payload_sha256(payload),
            graph=graph,
            now=self._now(),
        )

    async def cancel_mission(
        self,
        *,
        user_id: str,
        mission_id: UUID,
        expected_version: int,
        command_id: str,
    ) -> FinancialMissionCommit:
        return await self._status_command(
            operation="cancel",
            user_id=user_id,
            mission_id=mission_id,
            expected_version=expected_version,
            command_id=command_id,
        )

    async def resume_mission(
        self,
        *,
        user_id: str,
        mission_id: UUID,
        expected_version: int,
        command_id: str,
    ) -> FinancialMissionCommit:
        if self._revision_service is None:
            raise RuntimeError(
                "FinancialMissionService requires LedgerRevisionService to resume"
            )
        current = await self._store.get_mission(
            user_id=user_id,
            mission_id=mission_id,
        )
        if current is None:
            raise FinancialMissionNotFoundError(f"Mission {mission_id} was not found")
        ledger_revision = await self._pin_ledger_revision(
            user_id=user_id,
            ledger_id=current.mission.ledger_id,
            fallback_revision=current.mission.active_ledger_revision,
        )
        canonical_command_id = _command_id(command_id)
        return await self._store.resume_mission(
            user_id=user_id,
            mission_id=mission_id,
            expected_version=expected_version,
            command_id=canonical_command_id,
            command_hash=canonical_payload_sha256({"operation": "resume"}),
            ledger_revision=ledger_revision,
            now=self._now(),
        )

    async def _status_command(
        self,
        *,
        operation: str,
        user_id: str,
        mission_id: UUID,
        expected_version: int,
        command_id: str,
    ) -> FinancialMissionCommit:
        canonical_command_id = _command_id(command_id)
        method = (
            self._store.cancel_mission
            if operation == "cancel"
            else self._store.resume_mission
        )
        return await method(
            user_id=user_id,
            mission_id=mission_id,
            expected_version=expected_version,
            command_id=canonical_command_id,
            command_hash=canonical_payload_sha256({"operation": operation}),
            now=self._now(),
        )

    async def update_progress(
        self,
        *,
        user_id: str,
        mission_id: UUID,
        command: UpdateFinancialMissionProgress,
    ) -> FinancialMissionCommit:
        canonical_command_id = _command_id(command.command_id)
        command_payload = command.model_dump(mode="json")
        command_payload.pop("command_id", None)
        command_payload.pop("expected_version", None)
        return await self._store.update_progress(
            user_id=user_id,
            mission_id=mission_id,
            expected_version=command.expected_version,
            command_id=canonical_command_id,
            command_hash=canonical_payload_sha256(
                {"operation": "update_progress", "command": command_payload}
            ),
            updates=command.updates,
            tokens_used=command.tokens_used,
            now=self._now(),
        )

    async def archive_chat_terminal(
        self,
        *,
        user_id: str,
        mission_id: UUID,
        expected_version: int,
        command: ArchiveFinancialMissionChatTerminal,
        connection: asyncpg.Connection | None = None,
    ) -> FinancialMissionCommit:
        canonical_command_id = _command_id(command.command_id)
        command_payload = command.model_dump(mode="json")
        command_payload.pop("command_id", None)
        archive_kwargs: dict[str, Any] = {
            "user_id": user_id,
            "mission_id": mission_id,
            "expected_version": expected_version,
            "command_id": canonical_command_id,
            "command_hash": canonical_payload_sha256(
                {"operation": "archive_chat_terminal", "command": command_payload}
            ),
            "origin_session_id": command.origin_session_id,
            "chat_run_id": command.chat_run_id,
            "status": command.status,
            "document_id": command.document_id,
            "graph_id": command.graph_id,
            "artifact_ids": command.artifact_ids,
            "usage": command.usage,
            "tokens_used": command.tokens_used,
            "resources": command.resources,
            "error": command.error,
            "now": self._now(),
        }
        if connection is not None:
            archive_kwargs["connection"] = connection
        return await self._store.archive_chat_terminal(**archive_kwargs)

    async def ingest_ledger_invalidation(
        self,
        event: LedgerInvalidationEvent,
    ) -> tuple[FinancialMissionCommit, ...]:
        if self._revision_service is None:
            raise RuntimeError(
                "FinancialMissionService requires LedgerRevisionService for "
                "invalidation"
            )
        command_payload = _ledger_event_command_payload(
            event_id=event.event_id,
            ledger_id=event.ledger_id,
        )
        if event.payload.get("ledger_deleted") is True:
            return await self._store.mark_ledger_unavailable(
                user_id=event.user_id,
                ledger_id=event.ledger_id,
                event_id=event.event_id,
                frontier_revision=event.frontier_revision,
                event_command_hash=canonical_payload_sha256(command_payload),
                now=self._now(),
            )
        missions = await self._store.list_missions_for_ledger(
            user_id=event.user_id,
            ledger_id=event.ledger_id,
        )
        if not missions:
            return ()

        try:
            observed_revision = await self._revision_service.current(
                ledger_id=event.ledger_id
            )
        except LedgerRevisionNotFoundError:
            return await self._store.mark_ledger_unavailable(
                user_id=event.user_id,
                ledger_id=event.ledger_id,
                event_id=event.event_id,
                frontier_revision=event.frontier_revision,
                event_command_hash=canonical_payload_sha256(command_payload),
                now=self._now(),
            )
        if observed_revision < event.frontier_revision:
            raise RuntimeError(
                "observed Ledger revision precedes the invalidation frontier"
            )

        return await self._store.invalidate_missions_for_ledger(
            user_id=event.user_id,
            ledger_id=event.ledger_id,
            event_id=event.event_id,
            frontier_revision=event.frontier_revision,
            event_command_hash=canonical_payload_sha256(command_payload),
            ledger_revision=observed_revision,
            now=self._now(),
        )


__all__ = ["FinancialMissionService"]
