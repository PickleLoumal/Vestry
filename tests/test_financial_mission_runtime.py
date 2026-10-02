from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime
from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import asyncpg
import pytest

from vestry.config import get_settings
from vestry.infrastructure.runtime_store.store import RuntimeStore
from vestry.ledger.tenancy import ledger_owner_scope
from vestry.mission.contracts import (
    ArchiveFinancialMissionChatTerminal,
    CreateFinancialMission,
    FinancialMission,
    FinancialMissionChatTerminalStatus,
    FinancialMissionConflictError,
    FinancialMissionEdgeDefinition,
    FinancialMissionInvariantError,
    FinancialMissionNodeDefinition,
    FinancialMissionNodeProgressUpdate,
    FinancialMissionNodeStatus,
    FinancialMissionResourceInput,
    FinancialMissionResourceKind,
    FinancialMissionStatus,
    ReplaceFinancialMissionGraph,
    RequiredEvidenceClause,
    UpdateFinancialMissionProgress,
    canonical_payload_sha256,
)
from vestry.mission.postgres import PostgresFinancialMissionStore


@pytest.fixture
async def mission_store() -> AsyncIterator[
    tuple[RuntimeStore, PostgresFinancialMissionStore, str]
]:
    dsn = get_settings().runtime_dsn
    try:
        connection = await asyncpg.connect(dsn, timeout=3.0)
        await connection.close()
    except Exception:
        pytest.skip("RAG PostgreSQL not available")
    memory = RuntimeStore(
        dsn=dsn,
    )
    user_id = f"mission-test-{uuid4().hex[:12]}"
    try:
        try:
            await memory._ready_pool()
        except Exception:
            await memory.close()
            pytest.skip("Financial Mission schema cannot be installed")
        yield memory, PostgresFinancialMissionStore(memory=memory), user_id
    finally:
        with ledger_owner_scope(user_id):
            async with memory._connection() as connection:
                await connection.execute(
                    "DELETE FROM memory.financial_missions WHERE user_id = $1",
                    user_id,
                )
        await memory.close()


async def _create_ready_mission(
    store: PostgresFinancialMissionStore,
    *,
    user_id: str,
    now: datetime,
    node_count: int,
    origin_session_id: str = "chat-session",
    active_ledger_revision: int = 0,
) -> UUID:
    mission_id = uuid4()
    command = CreateFinancialMission(
        mission_id=mission_id,
        user_id=user_id,
        ledger_id=uuid4(),
        origin_session_id=origin_session_id,
        objective="Compare the current financial choices.",
        active_ledger_revision=active_ledger_revision,
    )
    graph = ReplaceFinancialMissionGraph(
        nodes=tuple(
            FinancialMissionNodeDefinition(
                node_key=f"node-{index}",
                kind="compute",
                executor="vestry",
                title=f"Node {index}",
                instruction=f"Compute node {index}.",
            )
            for index in range(node_count)
        ),
        edges=tuple(
            FinancialMissionEdgeDefinition(
                prerequisite_node_key=f"node-{index}",
                dependent_node_key=f"node-{index + 1}",
            )
            for index in range(node_count - 1)
        ),
    )
    await store.create_mission(
        command,
        command_id=f"create:{mission_id}",
        command_hash=canonical_payload_sha256({"create": str(mission_id)}),
        graph=graph,
        now=now,
    )
    return mission_id


@pytest.mark.asyncio
async def test_chat_terminal_rejects_a_stale_accepted_mission_version() -> None:
    """A delayed Chat result must not settle a newer Mission graph."""

    now = datetime(2026, 9, 5, 0, 0, tzinfo=UTC)
    mission_id = uuid4()
    mission = FinancialMission.model_validate(
        {
            "id": mission_id,
            "user_id": "user-1",
            "ledger_id": uuid4(),
            "origin_session_id": "chat-session",
            "objective": "Compare the current financial choices.",
            "acceptance_clauses": [],
            "outcome_evaluation_plan": {},
            "status": "active",
            "active_ledger_revision": 1,
            "token_budget": None,
            "tokens_used": 0,
            "deadline_at": None,
            "version": 2,
            "completed_at": None,
            "created_at": now,
            "updated_at": now,
        }
    )
    store = PostgresFinancialMissionStore(memory=object())  # type: ignore[arg-type]
    store._lock_mission_on_connection = AsyncMock(return_value=mission)  # type: ignore[method-assign]
    store._idempotent_commit_on_connection = AsyncMock(return_value=None)  # type: ignore[method-assign]

    with pytest.raises(FinancialMissionConflictError, match="version is 2"):
        await store.archive_chat_terminal(
            user_id=mission.user_id,
            mission_id=mission.id,
            expected_version=1,
            command_id="archive:stale-run",
            command_hash=canonical_payload_sha256({"run": "stale-run"}),
            origin_session_id="chat-session",
            chat_run_id="stale-run",
            status=FinancialMissionChatTerminalStatus.CANCELLED,
            document_id=None,
            graph_id=None,
            artifact_ids=(),
            usage={},
            tokens_used=0,
            resources=(),
            error={"code": "RUN_INTERRUPTED"},
            now=now,
            connection=object(),  # type: ignore[arg-type]
        )


@pytest.mark.asyncio
async def test_redundant_ledger_invalidation_does_not_advance_mission_version(
    mission_store,
) -> None:
    _memory, store, user_id = mission_store
    now = datetime(2026, 8, 28, 0, 0, tzinfo=UTC)
    event_id = uuid4()
    with ledger_owner_scope(user_id):
        mission_id = await _create_ready_mission(
            store,
            user_id=user_id,
            now=now,
            node_count=1,
            active_ledger_revision=5,
        )
        initial = await store.get_mission(
            user_id=user_id,
            mission_id=mission_id,
        )
        assert initial is not None
        command_payload = {
            "operation": "ledger_invalidation",
            "event_id": str(event_id),
            "ledger_id": str(initial.mission.ledger_id),
        }

        commits = await store.invalidate_missions_for_ledger(
            user_id=user_id,
            ledger_id=initial.mission.ledger_id,
            event_id=event_id,
            frontier_revision=4,
            event_command_hash=canonical_payload_sha256(command_payload),
            ledger_revision=5,
            now=now,
        )
        current = await store.get_mission(
            user_id=user_id,
            mission_id=mission_id,
        )
        events = await store.read_events(
            user_id=user_id,
            mission_id=mission_id,
        )

    assert commits == ()
    assert current is not None
    assert current.mission.version == initial.mission.version
    assert current.mission.updated_at == initial.mission.updated_at
    assert [event.event_type for event in events] == ["mission_created"]


@pytest.mark.asyncio
async def test_same_chat_progress_advances_one_running_node_atomically(
    mission_store,
) -> None:
    _memory, store, user_id = mission_store
    now = datetime(2026, 8, 28, 0, 0, tzinfo=UTC)
    with ledger_owner_scope(user_id):
        mission_id = await _create_ready_mission(
            store,
            user_id=user_id,
            now=now,
            node_count=2,
        )
        initial = await store.get_mission(
            user_id=user_id,
            mission_id=mission_id,
        )
        assert initial is not None
        assert [node.node_key for node in initial.nodes] == ["node-0", "node-1"]
        assert [node.status for node in initial.nodes] == [
            FinancialMissionNodeStatus.RUNNING,
            FinancialMissionNodeStatus.PENDING,
        ]

        resource_payload = {
            "metric_key": "cash-safety",
            "value": "safe",
        }
        command = UpdateFinancialMissionProgress(
            expected_version=initial.mission.version,
            command_id=f"progress:{mission_id}:node-0",
            updates=(
                FinancialMissionNodeProgressUpdate(
                    node_key="node-0",
                    status=FinancialMissionNodeStatus.SUCCEEDED,
                    resources=(
                        FinancialMissionResourceInput(
                            kind=FinancialMissionResourceKind.FINDING,
                            resource_key="cash-safety",
                            payload=resource_payload,
                        ),
                    ),
                ),
                FinancialMissionNodeProgressUpdate(
                    node_key="node-1",
                    status=FinancialMissionNodeStatus.RUNNING,
                ),
            ),
            tokens_used=25,
        )
        command_payload = command.model_dump(mode="json")
        command_payload.pop("command_id")
        command_payload.pop("expected_version")
        commit = await store.update_progress(
            user_id=user_id,
            mission_id=mission_id,
            expected_version=command.expected_version,
            command_id=command.command_id,
            command_hash=canonical_payload_sha256(
                {"operation": "update_progress", "command": command_payload}
            ),
            updates=command.updates,
            tokens_used=command.tokens_used,
            now=now,
        )

    snapshot = commit.snapshot
    node_by_key = {node.node_key: node for node in snapshot.nodes}
    first = node_by_key["node-0"]
    second = node_by_key["node-1"]
    assert first.status == FinancialMissionNodeStatus.SUCCEEDED
    assert first.executed_input_fingerprint == first.input_fingerprint
    assert first.output_fingerprint is not None
    assert second.status == FinancialMissionNodeStatus.RUNNING
    assert [
        node.node_key
        for node in snapshot.nodes
        if node.status == FinancialMissionNodeStatus.RUNNING
    ] == ["node-1"]
    assert snapshot.mission.status == FinancialMissionStatus.ACTIVE
    assert snapshot.mission.tokens_used == 25
    assert len(snapshot.resources) == 1
    resource = snapshot.resources[0]
    assert resource.node_id == first.id
    assert resource.kind == FinancialMissionResourceKind.FINDING
    assert resource.resource_key == "cash-safety"
    assert resource.payload == resource_payload
    assert resource.content_hash == canonical_payload_sha256(resource_payload)


@pytest.mark.asyncio
async def test_original_chat_terminal_archives_resources_and_replays_safely(
    mission_store,
) -> None:
    _memory, store, user_id = mission_store
    now = datetime(2026, 8, 28, 1, 0, tzinfo=UTC)
    with ledger_owner_scope(user_id):
        mission_id = await _create_ready_mission(
            store,
            user_id=user_id,
            now=now,
            node_count=1,
            origin_session_id="chat-session-1",
        )
        initial = await store.get_mission(
            user_id=user_id,
            mission_id=mission_id,
        )
        assert initial is not None
        assert initial.nodes[0].status == FinancialMissionNodeStatus.RUNNING

        command = ArchiveFinancialMissionChatTerminal(
            command_id=f"archive:{mission_id}:chat-run-1",
            origin_session_id="chat-session-1",
            chat_run_id="chat-run-1",
            status=FinancialMissionChatTerminalStatus.COMPLETED,
            document_id="document-1",
            graph_id="graph-1",
            artifact_ids=("artifact-1",),
            usage={"total_tokens": 80},
            tokens_used=80,
            resources=(
                FinancialMissionResourceInput(
                    kind=FinancialMissionResourceKind.EVIDENCE_LINK,
                    resource_key="cash-ledger-evidence",
                    payload={"declared_evidence_key": True},
                ),
            ),
        )
        command_payload = command.model_dump(mode="json")
        command_payload.pop("command_id")
        command_hash = canonical_payload_sha256(
            {"operation": "archive_chat_terminal", "command": command_payload}
        )
        commit = await store.archive_chat_terminal(
            user_id=user_id,
            mission_id=mission_id,
            expected_version=initial.mission.version,
            command_id=command.command_id,
            command_hash=command_hash,
            origin_session_id=command.origin_session_id,
            chat_run_id=command.chat_run_id,
            status=command.status,
            document_id=command.document_id,
            graph_id=command.graph_id,
            artifact_ids=command.artifact_ids,
            usage=command.usage,
            tokens_used=command.tokens_used,
            resources=command.resources,
            error=command.error,
            now=now,
        )
        replay = await store.archive_chat_terminal(
            user_id=user_id,
            mission_id=mission_id,
            expected_version=initial.mission.version,
            command_id=command.command_id,
            command_hash=command_hash,
            origin_session_id=command.origin_session_id,
            chat_run_id=command.chat_run_id,
            status=command.status,
            document_id=command.document_id,
            graph_id=command.graph_id,
            artifact_ids=command.artifact_ids,
            usage=command.usage,
            tokens_used=command.tokens_used,
            resources=command.resources,
            error=command.error,
            now=now,
        )

    snapshot = commit.snapshot
    assert snapshot.mission.status == FinancialMissionStatus.COMPLETED
    assert snapshot.mission.tokens_used == 80
    assert snapshot.mission.completed_at == now
    assert snapshot.nodes[0].status == FinancialMissionNodeStatus.SUCCEEDED
    assert (
        snapshot.nodes[0].executed_input_fingerprint
        == snapshot.nodes[0].input_fingerprint
    )
    assert snapshot.nodes[0].output_fingerprint is not None
    resources = {item.resource_key: item for item in snapshot.resources}
    assert set(resources) == {
        "cash-ledger-evidence",
        "chat-terminal-marker:chat-run-1",
        "chat-terminal:chat-run-1",
    }
    assert resources["cash-ledger-evidence"].node_id == snapshot.nodes[0].id
    assert resources["chat-terminal-marker:chat-run-1"].node_id is None
    assert resources["chat-terminal-marker:chat-run-1"].payload["resolved"] is True
    assert resources["chat-terminal:chat-run-1"].node_id is None
    assert resources["chat-terminal:chat-run-1"].payload["artifact_ids"] == [
        "artifact-1"
    ]
    assert replay.already_applied is True
    assert replay.event.global_seq == commit.event.global_seq
    assert replay.snapshot.mission.version == snapshot.mission.version
    assert len(replay.snapshot.resources) == len(snapshot.resources)


@pytest.mark.asyncio
async def test_acceptance_bound_node_cannot_remain_succeeded_without_its_resource(
    mission_store,
) -> None:
    _memory, store, user_id = mission_store
    now = datetime(2026, 8, 28, 1, 30, tzinfo=UTC)
    mission_id = uuid4()
    clause = RequiredEvidenceClause(
        clause_id="category-comparison-evidence",
        evidence_key="category-comparison",
    )
    command = CreateFinancialMission(
        mission_id=mission_id,
        user_id=user_id,
        ledger_id=uuid4(),
        origin_session_id="chat-session-acceptance",
        objective="Compare rising spending categories.",
        acceptance_clauses=(clause,),
        active_ledger_revision=0,
    )
    graph = ReplaceFinancialMissionGraph(
        nodes=(
            FinancialMissionNodeDefinition(
                node_key="compute",
                kind="compute",
                executor="vestry",
                title="Compute category changes",
                instruction="Compare category periods.",
                spec={
                    "produces_evidence_keys": [clause.evidence_key],
                },
            ),
        )
    )
    with ledger_owner_scope(user_id):
        created = await store.create_mission(
            command,
            command_id=f"create:{mission_id}",
            command_hash=canonical_payload_sha256({"create": str(mission_id)}),
            graph=graph,
            now=now,
        )
        progress = UpdateFinancialMissionProgress(
            expected_version=created.snapshot.mission.version,
            command_id=f"progress:{mission_id}",
            updates=(
                FinancialMissionNodeProgressUpdate(
                    node_key="compute",
                    status=FinancialMissionNodeStatus.SUCCEEDED,
                ),
            ),
        )
        progress_payload = progress.model_dump(mode="json")
        progress_payload.pop("command_id")
        progress_payload.pop("expected_version")
        with pytest.raises(FinancialMissionInvariantError, match="cannot succeed"):
            await store.update_progress(
                user_id=user_id,
                mission_id=mission_id,
                expected_version=progress.expected_version,
                command_id=progress.command_id,
                command_hash=canonical_payload_sha256(
                    {"operation": "update_progress", "command": progress_payload}
                ),
                updates=progress.updates,
                tokens_used=0,
                now=now,
            )

        after_rejected_progress = await store.get_mission(
            user_id=user_id,
            mission_id=mission_id,
        )
        assert after_rejected_progress is not None
        assert (
            after_rejected_progress.nodes[0].status
            == FinancialMissionNodeStatus.RUNNING
        )

        terminal = ArchiveFinancialMissionChatTerminal(
            command_id=f"archive:{mission_id}",
            origin_session_id="chat-session-acceptance",
            chat_run_id="chat-run-acceptance",
            status=FinancialMissionChatTerminalStatus.COMPLETED,
            document_id="document-acceptance",
            graph_id="graph-acceptance",
        )
        terminal_payload = terminal.model_dump(mode="json")
        terminal_payload.pop("command_id")
        archived = await store.archive_chat_terminal(
            user_id=user_id,
            mission_id=mission_id,
            expected_version=after_rejected_progress.mission.version,
            command_id=terminal.command_id,
            command_hash=canonical_payload_sha256(
                {"operation": "archive_chat_terminal", "command": terminal_payload}
            ),
            origin_session_id=terminal.origin_session_id,
            chat_run_id=terminal.chat_run_id,
            status=terminal.status,
            document_id=terminal.document_id,
            graph_id=terminal.graph_id,
            artifact_ids=terminal.artifact_ids,
            usage=terminal.usage,
            tokens_used=terminal.tokens_used,
            resources=terminal.resources,
            error=terminal.error,
            now=now,
        )

    assert archived.snapshot.mission.status == FinancialMissionStatus.BLOCKED
    node = archived.snapshot.nodes[0]
    assert node.status == FinancialMissionNodeStatus.FAILED
    assert node.last_error == {
        "code": "mission_acceptance_unmet",
        "message": (
            "The node's verified resources did not satisfy its bound acceptance "
            "clauses."
        ),
        "unsatisfied_clause_ids": [clause.clause_id],
    }


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("terminal_status", "expected_status"),
    [
        (
            FinancialMissionChatTerminalStatus.COMPLETED,
            FinancialMissionStatus.COMPLETED,
        ),
        (FinancialMissionChatTerminalStatus.FAILED, FinancialMissionStatus.FAILED),
        (FinancialMissionChatTerminalStatus.CANCELLED, FinancialMissionStatus.BLOCKED),
    ],
)
async def test_last_step_waits_for_chat_terminal_in_postgres(
    mission_store,
    terminal_status,
    expected_status,
) -> None:
    _memory, store, user_id = mission_store
    now = datetime(2026, 9, 28, tzinfo=UTC)
    mission_id = uuid4()
    with ledger_owner_scope(user_id):
        created = await store.create_mission(
            CreateFinancialMission(
                mission_id=mission_id,
                user_id=user_id,
                ledger_id=uuid4(),
                origin_session_id="chat-terminal-test",
                objective="Assess cash safety",
            ),
            command_id="create",
            command_hash=canonical_payload_sha256({"create": str(mission_id)}),
            graph=ReplaceFinancialMissionGraph(
                nodes=(
                    FinancialMissionNodeDefinition(
                        node_key="cash", title="Assess cash safety"
                    ),
                )
            ),
            now=now,
        )
        assert created.snapshot.nodes[0].instruction == "Assess cash safety"
        # Use the returned version directly: no get/query before progress.
        progress = await store.update_progress(
            user_id=user_id,
            mission_id=mission_id,
            expected_version=created.snapshot.mission.version,
            command_id="finish-step",
            command_hash=canonical_payload_sha256({"finish-step": str(mission_id)}),
            updates=(
                FinancialMissionNodeProgressUpdate(node_key="cash", status="succeeded"),
            ),
            tokens_used=0,
            now=now,
        )
        assert progress.snapshot.mission.status == FinancialMissionStatus.ACTIVE
        assert progress.snapshot.mission.completed_at is None
        assert progress.snapshot.nodes[0].status == FinancialMissionNodeStatus.SUCCEEDED
        terminal_args = {
            "user_id": user_id,
            "mission_id": mission_id,
            "expected_version": progress.snapshot.mission.version,
            "command_id": "archive",
            "command_hash": canonical_payload_sha256(
                {"terminal": str(terminal_status)}
            ),
            "origin_session_id": "chat-terminal-test",
            "chat_run_id": "run-terminal-test",
            "status": terminal_status,
            "document_id": "document" if terminal_status == "completed" else None,
            "graph_id": "graph" if terminal_status == "completed" else None,
            "artifact_ids": (),
            "usage": {"total_tokens": 25},
            "tokens_used": 25,
            "resources": (),
            "error": {"code": "test_failure"} if terminal_status == "failed" else None,
            "now": now,
        }
        archived = await store.archive_chat_terminal(**terminal_args)
        replay = await store.archive_chat_terminal(**terminal_args)
        assert archived.snapshot.mission.status == expected_status
        assert archived.snapshot.mission.tokens_used == 25
        assert replay.already_applied
        assert replay.snapshot.mission.version == archived.snapshot.mission.version
        assert replay.snapshot.mission.tokens_used == 25
