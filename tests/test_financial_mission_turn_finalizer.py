from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import pytest

from vestry.attribution.contracts import AnswerDocument, AttributionGraphSnapshot
from vestry.mission.contracts import (
    FinancialMission,
    FinancialMissionChatTerminalStatus,
    FinancialMissionCommit,
    FinancialMissionEvent,
    FinancialMissionEventType,
    FinancialMissionOutcomeEvaluationPlan,
    FinancialMissionSnapshot,
    FinancialMissionStatus,
    canonical_payload_sha256,
    project_financial_mission,
)
from vestry.mission.service import FinancialMissionService
from vestry.mission.turn_finalizer import (
    build_financial_mission_terminal_participant,
    finalize_financial_mission_turn,
    financial_mission_turn_command_id,
)
from vestry.runtime.chat_run_events import ChatRunEventRecord
from vestry.runtime.chat_turn_control import PostgresChatTurnControl
from vestry.runtime.contracts import RunCompletedEvent, RunError, RunOutput, TokenUsage


def _snapshot(
    *,
    mission_id: UUID,
    status: FinancialMissionStatus,
    version: int,
) -> FinancialMissionSnapshot:
    now = datetime(2026, 8, 28, 2, 0, tzinfo=UTC)
    return FinancialMissionSnapshot(
        mission=FinancialMission(
            id=mission_id,
            user_id="user-1",
            ledger_id=uuid4(),
            origin_session_id="session-1",
            objective="Assess cash safety.",
            acceptance_clauses=(),
            outcome_evaluation_plan=FinancialMissionOutcomeEvaluationPlan(),
            status=status,
            active_ledger_revision=1,
            token_budget=None,
            tokens_used=0,
            deadline_at=None,
            version=version,
            completed_at=(now if status == FinancialMissionStatus.COMPLETED else None),
            created_at=now,
            updated_at=now,
        )
    )


def _commit(snapshot: FinancialMissionSnapshot) -> FinancialMissionCommit:
    return FinancialMissionCommit(
        snapshot=snapshot,
        event=FinancialMissionEvent(
            global_seq=1,
            mission_id=snapshot.mission.id,
            user_id=snapshot.mission.user_id,
            seq=1,
            event_type=FinancialMissionEventType.CHAT_TERMINAL_ARCHIVED,
            command_id="archive",
            command_hash=canonical_payload_sha256({"archive": 1}),
            payload={},
            created_at=snapshot.mission.updated_at,
        ),
    )


def _run_output() -> RunOutput:
    document = AnswerDocument.create(
        document_id="document-1",
        revision=1,
        visibility="user",
        blocks=(),
        plain_text="Cash safety is adequate.",
    )
    attribution = AttributionGraphSnapshot.create(
        graph_id="graph-1",
        run_id="run-1",
        session_id="session-1",
        document_id=document.document_id,
        revision=document.revision,
        sources=(),
        evidence=(),
        evidence_spans=(),
        claims=(),
        answer_spans=(),
        edges=(),
        assessments=(),
        formulas=(),
        issues=(),
        metrics=(),
    )
    return RunOutput(
        document=document,
        attribution=attribution,
        usage=TokenUsage(input_tokens=12, output_tokens=8),
        duration_ms=25,
        provider_model="provider/model",
    )


def _completed_terminal() -> RunCompletedEvent:
    return RunCompletedEvent(
        run_id="run-1",
        sequence=9,
        output=_run_output(),
        final_response_identity={
            "response_id": None,
            "item_id": "run-1:assistant",
            "output_index": 0,
            "provider_turn": 0,
            "phase": "final_answer",
        },
    )


class _Transaction:
    async def __aenter__(self) -> None:
        return None

    async def __aexit__(self, *_args: object) -> None:
        return None


class _Connection:
    def transaction(self) -> _Transaction:
        return _Transaction()


class _ConnectionScope:
    def __init__(self, connection: _Connection) -> None:
        self.connection = connection

    async def __aenter__(self) -> _Connection:
        return self.connection

    async def __aexit__(self, *_args: object) -> None:
        return None


class _Memory:
    def __init__(self) -> None:
        self.connection = _Connection()

    def _connection(self) -> _ConnectionScope:
        return _ConnectionScope(self.connection)


@pytest.mark.asyncio
async def test_completed_turn_is_archived_synchronously_by_run_identity() -> None:
    mission_id = uuid4()
    initial = _snapshot(
        mission_id=mission_id,
        status=FinancialMissionStatus.ACTIVE,
        version=1,
    )
    completed = _snapshot(
        mission_id=mission_id,
        status=FinancialMissionStatus.COMPLETED,
        version=2,
    )
    store = SimpleNamespace(
        get_mission=AsyncMock(return_value=initial),
        archive_chat_terminal=AsyncMock(return_value=_commit(completed)),
    )
    service = FinancialMissionService(store)  # type: ignore[arg-type]
    connection = object()

    projection = await finalize_financial_mission_turn(
        service,
        owner_user_id="user-1",
        mission_id=mission_id,
        expected_version=initial.mission.version,
        origin_session_id="session-1",
        chat_run_id="run-1",
        status=FinancialMissionChatTerminalStatus.COMPLETED,
        output=_run_output(),
        connection=connection,  # type: ignore[arg-type]
    )

    archive_kwargs = store.archive_chat_terminal.await_args.kwargs
    store.get_mission.assert_awaited_once_with(
        user_id="user-1",
        mission_id=mission_id,
        connection=connection,
    )
    assert projection.mission.status == FinancialMissionStatus.COMPLETED
    assert archive_kwargs["connection"] is connection
    assert archive_kwargs["expected_version"] == initial.mission.version
    assert archive_kwargs["command_id"] == financial_mission_turn_command_id("run-1")
    assert archive_kwargs["chat_run_id"] == "run-1"
    assert archive_kwargs["document_id"] == "document-1"
    assert archive_kwargs["graph_id"] == "graph-1"
    assert archive_kwargs["tokens_used"] == 20


@pytest.mark.asyncio
async def test_terminal_participant_uses_the_persisted_accepted_mission() -> None:
    mission_id = uuid4()
    initial = _snapshot(
        mission_id=mission_id,
        status=FinancialMissionStatus.ACTIVE,
        version=1,
    )
    completed = _snapshot(
        mission_id=mission_id,
        status=FinancialMissionStatus.COMPLETED,
        version=2,
    )
    mission_store = SimpleNamespace(
        get_mission=AsyncMock(return_value=initial),
        archive_chat_terminal=AsyncMock(return_value=_commit(completed)),
    )
    event_store = SimpleNamespace(
        latest_financial_mission_update_on_connection=AsyncMock(
            return_value=ChatRunEventRecord(
                global_seq=4,
                run_id="run-1",
                session_id="session-1",
                user_id="user-1",
                seq=3,
                item_kind="emitted_event",
                event={
                    "event": "financial_mission_updated",
                    "run_id": "run-1",
                    "sequence": 3,
                    "mission": project_financial_mission(initial).model_dump(
                        mode="json"
                    ),
                },
            )
        )
    )
    participant = build_financial_mission_terminal_participant(
        service=FinancialMissionService(mission_store),  # type: ignore[arg-type]
        event_store=event_store,  # type: ignore[arg-type]
    )
    connection = object()

    projection = await participant(
        connection,
        user_id="user-1",
        thread_id="session-1",
        turn_id="run-1",
        terminal=_completed_terminal(),
    )

    assert projection is not None
    assert projection["mission"]["status"] == "completed"
    event_store.latest_financial_mission_update_on_connection.assert_awaited_once_with(
        connection,
        run_id="run-1",
        session_id="session-1",
        user_id="user-1",
    )
    assert mission_store.archive_chat_terminal.await_args.kwargs["connection"] is (
        connection
    )
    assert (
        mission_store.archive_chat_terminal.await_args.kwargs["expected_version"]
        == initial.mission.version
    )


@pytest.mark.asyncio
async def test_postgres_terminal_retry_reuses_stored_mission_without_refinalizing() -> (
    None
):
    completed = _snapshot(
        mission_id=uuid4(),
        status=FinancialMissionStatus.COMPLETED,
        version=2,
    )
    projection = project_financial_mission(completed).model_dump(mode="json")
    participant = AsyncMock(return_value=projection)
    bare_terminal = _completed_terminal()
    stored_terminal = bare_terminal.model_copy(update={"financial_mission": projection})
    terminal_record = ChatRunEventRecord(
        global_seq=10,
        run_id="run-1",
        session_id="session-1",
        user_id="user-1",
        seq=9,
        item_kind="emitted_event",
        event=stored_terminal.model_dump(mode="json", exclude_none=True),
    )
    event_store = SimpleNamespace(
        terminal_record_on_connection=AsyncMock(side_effect=(None, terminal_record)),
        commit_terminal_on_connection=AsyncMock(side_effect=([terminal_record], [])),
    )
    memory = _Memory()
    control = PostgresChatTurnControl(
        memory=memory,
        event_store=event_store,  # type: ignore[arg-type]
        terminal_commit_participant=participant,
    )
    control._finish_on_connection = AsyncMock()  # type: ignore[method-assign]

    first = await control.commit_terminal(
        user_id="user-1",
        thread_id="session-1",
        turn_id="run-1",
        items=(),
        terminal=bare_terminal,
    )
    retried = await control.commit_terminal(
        user_id="user-1",
        thread_id="session-1",
        turn_id="run-1",
        items=(),
        terminal=bare_terminal,
    )

    assert first == [terminal_record]
    assert retried == []
    participant.assert_awaited_once()
    assert participant.await_args.args == (memory.connection,)
    committed = event_store.commit_terminal_on_connection.await_args_list
    assert committed[0].kwargs["terminal"].financial_mission is not None
    assert (
        committed[1]
        .kwargs["terminal"]
        .model_dump(
            mode="json",
            exclude_none=True,
        )
        == terminal_record.event
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("terminal_status", "mission_status"),
    (
        (
            FinancialMissionChatTerminalStatus.FAILED,
            FinancialMissionStatus.FAILED,
        ),
        (
            FinancialMissionChatTerminalStatus.CANCELLED,
            FinancialMissionStatus.BLOCKED,
        ),
    ),
)
async def test_noncompleted_turn_archives_usage_and_error_without_output(
    terminal_status: FinancialMissionChatTerminalStatus,
    mission_status: FinancialMissionStatus,
) -> None:
    mission_id = uuid4()
    initial = _snapshot(
        mission_id=mission_id,
        status=FinancialMissionStatus.ACTIVE,
        version=1,
    )
    terminal = _snapshot(
        mission_id=mission_id,
        status=mission_status,
        version=2,
    )
    service = SimpleNamespace(
        get_mission=AsyncMock(return_value=project_financial_mission(initial)),
        archive_chat_terminal=AsyncMock(return_value=_commit(terminal)),
    )

    projection = await finalize_financial_mission_turn(
        service,  # type: ignore[arg-type]
        owner_user_id="user-1",
        mission_id=mission_id,
        expected_version=initial.mission.version,
        origin_session_id="session-1",
        chat_run_id="run-1",
        status=terminal_status,
        usage=TokenUsage(input_tokens=7, output_tokens=3),
        provider_model="provider/model",
        error=RunError(code="TERMINAL", message="turn ended"),
    )

    command = service.archive_chat_terminal.await_args.kwargs["command"]
    assert projection.mission.status == mission_status
    assert command.status == terminal_status
    assert command.tokens_used == 10
    assert command.error == {
        "code": "TERMINAL",
        "message": "turn ended",
        "retryable": False,
        "details": {},
    }
    assert command.document_id is None
