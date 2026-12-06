from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest

from vestry.runtime.chat_protocol import ChatProtocolProjector
from vestry.runtime.chat_run_events import ChatRunEventRecord
from vestry.runtime.chat_turn_control import (
    ChatTurn,
    ChatTurnControlError,
    ChatTurnStatus,
)


class _TurnControl:
    def __init__(self) -> None:
        self.writes: tuple[Any, ...] = ()

    async def protocol_records(self, **_kwargs: Any) -> tuple[Any, ...]:
        return ()

    async def append_protocol_records(
        self, *, records: tuple[Any, ...], **_kwargs: Any
    ) -> tuple[Any, ...]:
        self.writes = records
        return ()

    async def get_turn(self, **_kwargs: Any) -> ChatTurn:
        return ChatTurn(
            id="turn-1",
            thread_id="thread-1",
            status=ChatTurnStatus.INTERRUPTED,
            kind="regular",
            client_user_message_id=None,
        )


@pytest.mark.asyncio
@pytest.mark.parametrize("event_name", ["context_compaction", "work_activity"])
async def test_context_compaction_projects_one_canonical_item_lifecycle(
    event_name,
) -> None:
    turn_control = _TurnControl()
    projector = ChatProtocolProjector(turn_control)  # type: ignore[arg-type]
    item_id = "context-compaction:turn-1:cw_1"

    for global_seq, status in ((2, "started"), (3, "completed")):
        record = ChatRunEventRecord(
            global_seq=global_seq,
            run_id="turn-1",
            session_id="thread-1",
            user_id="user-1",
            seq=global_seq - 1,
            item_kind="emitted_event",
            event={
                "event": event_name,
                **(
                    {"activity_key": "context_compaction"}
                    if event_name == "work_activity"
                    else {}
                ),
                "run_id": "turn-1",
                "sequence": global_seq - 1,
                "node": "agent",
                "item_id": item_id,
                "status": status,
                "source": "automatic",
                "duration_ms": 42 if status == "completed" else None,
            },
            created_at=datetime(2026, 8, 15, tzinfo=UTC),
        )
        await projector.project(record, user_id="user-1", thread_id="thread-1")
        write = turn_control.writes[0]
        assert write.record_kind == (
            "item_started" if status == "started" else "item_completed"
        )
        assert write.payload["item"]["id"] == item_id
        assert write.payload["item"]["type"] == "contextCompaction"
        assert write.payload["item"]["status"] == (
            "inProgress" if status == "started" else "completed"
        )


@pytest.mark.asyncio
async def test_retracted_assistant_preview_projects_same_item_completion() -> None:
    turn_control = _TurnControl()
    projector = ChatProtocolProjector(turn_control)  # type: ignore[arg-type]
    record = ChatRunEventRecord(
        global_seq=2,
        run_id="turn-1",
        session_id="thread-1",
        user_id="user-1",
        seq=1,
        item_kind="emitted_event",
        event={
            "event": "assistant_message",
            "run_id": "turn-1",
            "sequence": 1,
            "item_id": "assistant-attempt-1",
            "phase": "commentary",
            "status": "retracted",
            "text": "Partial answer",
            "output_index": 0,
        },
        created_at=datetime(2026, 8, 15, tzinfo=UTC),
    )

    await projector.project(record, user_id="user-1", thread_id="thread-1")

    assert [write.record_kind for write in turn_control.writes] == ["item_completed"]
    assert turn_control.writes[0].payload["item"] == {
        "type": "agentMessage",
        "id": "assistant-attempt-1",
        "text": "Partial answer",
        "phase": "commentary",
        "status": "retracted",
        "memoryCitation": None,
    }


@pytest.mark.asyncio
async def test_projector_rejects_persisted_assistant_event_without_phase() -> None:
    projector = ChatProtocolProjector(_TurnControl())  # type: ignore[arg-type]
    record = ChatRunEventRecord(
        global_seq=2,
        run_id="turn-1",
        session_id="thread-1",
        user_id="user-1",
        seq=1,
        item_kind="emitted_event",
        event={
            "event": "assistant_message_started",
            "run_id": "turn-1",
            "sequence": 1,
            "item_id": "assistant-attempt-1",
            "output_index": 0,
        },
        created_at=datetime(2026, 8, 15, tzinfo=UTC),
    )

    with pytest.raises(ChatTurnControlError, match="phase") as exc_info:
        await projector.project(record, user_id="user-1", thread_id="thread-1")

    assert exc_info.value.code == "INVALID_ASSISTANT_MESSAGE_PHASE"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "event_name",
    ["assistant_message_started", "assistant_message_delta", "assistant_message"],
)
async def test_projector_preserves_explicit_provisional_phase(event_name) -> None:
    control = _TurnControl()
    projector = ChatProtocolProjector(control)  # type: ignore[arg-type]
    event = {
        "event": event_name,
        "run_id": "turn-1",
        "sequence": 1,
        "item_id": "preview",
        "phase": None,
        "output_index": 0,
        "delta": "Visible prose",
        "text": "Visible prose",
        "status": "retracted",
    }
    record = ChatRunEventRecord(
        global_seq=2,
        run_id="turn-1",
        session_id="thread-1",
        user_id="user-1",
        seq=1,
        item_kind="emitted_event",
        event=event,
        created_at=datetime(2026, 10, 13, tzinfo=UTC),
    )
    await projector.project(record, user_id="user-1", thread_id="thread-1")
    assert len(control.writes) == 1
    payload = control.writes[0].payload
    if event_name == "assistant_message_delta":
        assert payload["delta"] == "Visible prose" and payload["itemId"] == "preview"
    else:
        assert payload["item"]["phase"] is None


def test_runtime_provisional_items_cannot_claim_completion() -> None:
    from pydantic import ValidationError

    from vestry.runtime.contracts import AssistantMessageEvent

    fields = {
        "run_id": "run-1",
        "sequence": 1,
        "node": "agent",
        "item_id": "item-1",
        "text": "Draft",
        "phase": None,
    }
    with pytest.raises(ValidationError, match="resolved phase"):
        AssistantMessageEvent(**fields)
    assert AssistantMessageEvent(**fields, status="retracted").phase is None


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "memory_citation",
    [
        None,
        {
            "entries": [
                {
                    "path": "MEMORY.md",
                    "line_start": 1,
                    "line_end": 3,
                    "note": "prior decision",
                }
            ],
            "rollout_ids": ["1064d103-652f-4340-b38a-0b390b10a71e"],
        },
    ],
)
@pytest.mark.parametrize("text", ["Verified answer", ""])
async def test_answer_document_always_projects_a_final_answer_item(
    memory_citation, text
) -> None:
    turn_control = _TurnControl()
    projector = ChatProtocolProjector(turn_control)  # type: ignore[arg-type]
    final_identity = {
        "response_id": "response-1",
        "item_id": "assistant-final",
        "output_index": 0,
        "provider_turn": 1,
        "phase": "final_answer",
        **({"memory_citation": memory_citation} if memory_citation else {}),
    }
    record = ChatRunEventRecord(
        global_seq=3,
        run_id="turn-1",
        session_id="thread-1",
        user_id="user-1",
        seq=2,
        item_kind="emitted_event",
        event={
            "event": "answer_document",
            "run_id": "turn-1",
            "sequence": 2,
            "document": {"plain_text": text},
            "attribution": {"run_id": "turn-1", "session_id": "thread-1"},
            "final_response_identity": final_identity,
        },
        created_at=datetime(2026, 8, 15, tzinfo=UTC),
    )

    await projector.project(record, user_id="user-1", thread_id="thread-1")

    message_items = [
        write.payload["item"]
        for write in turn_control.writes
        if write.record_kind in {"item_started", "item_completed"}
    ]
    assert len(message_items) == 2
    assert message_items[-1]["text"] == text
    assert [w.record_kind for w in turn_control.writes] == [
        "item_started",
        "item_completed",
        "sidecar",
    ]
    assert {item["phase"] for item in message_items} == {"final_answer"}
    assert message_items[-1]["memoryCitation"] == memory_citation
    answer_sidecar = next(
        write
        for write in turn_control.writes
        if write.record_kind == "sidecar"
        and write.payload["method"] == "vestry/answer/document"
    )
    assert answer_sidecar.payload["params"]["final_response_identity"] == final_identity


@pytest.mark.asyncio
async def test_answer_document_rejects_an_incomplete_final_identity() -> None:
    turn_control = _TurnControl()
    projector = ChatProtocolProjector(turn_control)  # type: ignore[arg-type]
    record = ChatRunEventRecord(
        global_seq=3,
        run_id="turn-1",
        session_id="thread-1",
        user_id="user-1",
        seq=2,
        item_kind="emitted_event",
        event={
            "event": "answer_document",
            "run_id": "turn-1",
            "sequence": 2,
            "document": {"plain_text": "Verified answer"},
            "attribution": {},
            "final_response_identity": {
                "item_id": "assistant-final",
                "phase": "final_answer",
            },
        },
        created_at=datetime(2026, 8, 15, tzinfo=UTC),
    )

    with pytest.raises(ChatTurnControlError) as exc_info:
        await projector.project(record, user_id="user-1", thread_id="thread-1")

    assert exc_info.value.code == "INVALID_FINAL_RESPONSE_IDENTITY"


@pytest.mark.asyncio
@pytest.mark.parametrize("mismatch", ["user", "session", "origin", "run", "event_run"])
async def test_answer_projection_cannot_mint_scope_for_a_foreign_origin(
    mismatch,
) -> None:
    control = _TurnControl()
    record = ChatRunEventRecord(
        global_seq=3,
        run_id="turn-1",
        seq=2,
        item_kind="emitted_event",
        session_id="other" if mismatch == "session" else "thread-1",
        user_id="other" if mismatch == "user" else "user-1",
        event={
            "event": "answer_document",
            "run_id": "other" if mismatch == "event_run" else "turn-1",
            "sequence": 2,
            "document": {"plain_text": "answer"},
            "attribution": {
                "run_id": "other" if mismatch == "run" else "turn-1",
                "session_id": "other" if mismatch == "origin" else "thread-1",
            },
            "final_response_identity": {
                "item_id": "answer",
                "response_id": None,
                "output_index": 0,
                "provider_turn": 0,
                "phase": "final_answer",
            },
        },
        created_at=datetime.now(UTC),
    )
    with pytest.raises(ChatTurnControlError, match="authoring session and turn"):
        await ChatProtocolProjector(control).project(
            record, user_id="user-1", thread_id="thread-1"
        )
    assert control.writes == ()


@pytest.mark.asyncio
async def test_generic_tool_result_projects_one_complete_canonical_item() -> None:
    turn_control = _TurnControl()
    projector = ChatProtocolProjector(turn_control)  # type: ignore[arg-type]
    record = ChatRunEventRecord(
        global_seq=3,
        run_id="turn-1",
        session_id="thread-1",
        user_id="user-1",
        seq=2,
        item_kind="emitted_event",
        event={
            "event": "tool_result",
            "run_id": "turn-1",
            "sequence": 2,
            "call_id": "call-ledger-1",
            "item_id": "provider-item-1",
            "tool_name": "ledger_recent_spending_read",
            "status": "success",
            "summary": "Loaded recent spending",
            "output": {"total": 420, "currency": "HKD"},
            "artifacts": [],
            "duration_ms": 18,
        },
        created_at=datetime(2026, 8, 15, tzinfo=UTC),
    )

    await projector.project(record, user_id="user-1", thread_id="thread-1")

    assert [write.record_kind for write in turn_control.writes] == [
        "item_completed",
    ]
    assert turn_control.writes[0].payload["item"] == {
        "type": "dynamicToolCall",
        "id": "provider-item-1",
        "callId": "call-ledger-1",
        "namespace": None,
        "tool": "ledger_recent_spending_read",
        "arguments": {},
        "status": "completed",
        "contentItems": [{"type": "inputText", "text": "Loaded recent spending"}],
        "success": True,
        "durationMs": 18,
        "display": None,
        "executionGroup": None,
        "output": {"total": 420, "currency": "HKD"},
        "artifacts": [],
        "outcome": None,
        "summary": "Loaded recent spending",
    }


@pytest.mark.asyncio
async def test_evidence_frontier_projects_one_replay_idempotent_sidecar() -> None:
    turn_control = _TurnControl()
    projector = ChatProtocolProjector(turn_control)  # type: ignore[arg-type]
    record = ChatRunEventRecord(
        global_seq=4,
        run_id="turn-1",
        session_id="thread-1",
        user_id="user-1",
        seq=3,
        item_kind="emitted_event",
        event={
            "event": "evidence_frontier_updated",
            "run_id": "turn-1",
            "sequence": 3,
            "frontier_version": 3,
            "frontier_size": 1,
            "cause_call_id": "call-ledger-1",
            "added": [],
            "proof_status": "available",
            "proof_attempts": 1,
        },
        created_at=datetime(2026, 8, 15, tzinfo=UTC),
    )

    await projector.project(record, user_id="user-1", thread_id="thread-1")

    assert len(turn_control.writes) == 1
    write = turn_control.writes[0]
    assert write.source_key == "rollout:turn-1:emitted_event:0"
    assert write.source_sequence == 4
    assert write.record_kind == "sidecar"
    assert write.payload["method"] == "vestry/evidence/frontierUpdated"
    assert write.payload["params"]["frontier_version"] == 3
    assert write.payload["params"]["proof_status"] == "available"


@pytest.mark.asyncio
async def test_financial_mission_update_projects_one_sequenced_sidecar() -> None:
    turn_control = _TurnControl()
    projector = ChatProtocolProjector(turn_control)  # type: ignore[arg-type]
    record = ChatRunEventRecord(
        global_seq=5,
        run_id="turn-1",
        session_id="thread-1",
        user_id="user-1",
        seq=4,
        item_kind="emitted_event",
        event={
            "event": "financial_mission_updated",
            "run_id": "turn-1",
            "sequence": 4,
            "cause_call_id": "call-mission-1",
            "mission": {
                "mission": {"id": "mission-1"},
                "nodes": [],
                "edges": [],
                "resources": [],
            },
        },
        created_at=datetime(2026, 8, 15, tzinfo=UTC),
    )

    await projector.project(record, user_id="user-1", thread_id="thread-1")

    assert len(turn_control.writes) == 1
    write = turn_control.writes[0]
    assert write.source_sequence == 5
    assert write.record_kind == "sidecar"
    assert write.payload == {
        "method": "vestry/financialMission/updated",
        "params": {
            "run_id": "turn-1",
            "sequence": 4,
            "cause_call_id": "call-mission-1",
            "mission": {
                "mission": {"id": "mission-1"},
                "nodes": [],
                "edges": [],
                "resources": [],
            },
        },
    }


@pytest.mark.asyncio
async def test_terminal_projects_committed_mission_as_same_run_sidecar() -> None:
    turn_control = _TurnControl()
    projector = ChatProtocolProjector(turn_control)  # type: ignore[arg-type]
    projection = {
        "mission": {"id": "mission-1"},
        "nodes": [],
        "edges": [],
        "resources": [],
    }
    record = ChatRunEventRecord(
        global_seq=7,
        run_id="turn-1",
        session_id="thread-1",
        user_id="user-1",
        seq=6,
        item_kind="emitted_event",
        event={
            "event": "run_interrupted",
            "run_id": "turn-1",
            "sequence": 6,
            "reason": "interrupted",
            "financial_mission": projection,
            "analysis_outcomes": {"exec_1": {"status": "failed", "exit_code": 1}},
        },
        created_at=datetime(2026, 8, 15, tzinfo=UTC),
    )

    await projector.project(record, user_id="user-1", thread_id="thread-1")

    assert [write.record_kind for write in turn_control.writes] == [
        "turn_completed",
        "context_marker",
        "sidecar",
    ]
    assert (
        turn_control.writes[0].payload["turn"]["analysisOutcomes"]
        == record.event["analysis_outcomes"]
    )
    assert turn_control.writes[1].context_only is True
    assert "analysis_outcomes" not in turn_control.writes[1].payload["item"]
    assert turn_control.writes[1].payload["item"]["event"] == "run_interrupted"
    mission_write = turn_control.writes[2]
    assert mission_write.payload == {
        "method": "vestry/financialMission/updated",
        "params": {
            "run_id": "turn-1",
            "sequence": 6,
            "node": "mission",
            "mission": projection,
            "cause_call_id": None,
        },
    }


@pytest.mark.asyncio
@pytest.mark.parametrize("markdown", ["Hello.", "---"])
async def test_final_answer_seals_existing_item_even_with_empty_plain_text(
    markdown,
):
    from vestry.attribution.compiler import AnswerAttributor
    from vestry.attribution.contracts import AttributionRunSnapshot
    from vestry.runtime.chat_protocol import protocol_record_notification
    from vestry.runtime.chat_turn_control import (
        ChatProtocolRecordWrite,
        InMemoryChatTurnControl,
    )
    from vestry.runtime.contracts import AnswerDocumentEvent

    answer = AnswerAttributor.compile(
        raw_markdown=markdown,
        evidence=AttributionRunSnapshot(run_id="turn-1", session_id="thread-1"),
    )
    identity = {
        "item_id": "answer",
        "response_id": None,
        "output_index": 0,
        "provider_turn": 0,
        "phase": "final_answer",
    }
    control = InMemoryChatTurnControl(intent_store=None, event_store=None)
    control._turns[("user-1", "thread-1", "turn-1")] = ChatTurn(
        id="turn-1",
        thread_id="thread-1",
        status=ChatTurnStatus.IN_PROGRESS,
        kind="regular",
        client_user_message_id=None,
    )
    await control.append_protocol_records(
        user_id="user-1",
        thread_id="thread-1",
        turn_id="turn-1",
        records=[
            ChatProtocolRecordWrite(
                "preview",
                0,
                "item_started",
                {
                    "item": {
                        "id": "answer",
                        "type": "agentMessage",
                        "phase": None,
                        "text": "",
                    }
                },
            )
        ],
    )
    projector = ChatProtocolProjector(control)

    def source(event, sequence):
        return ChatRunEventRecord(
            global_seq=sequence,
            run_id="turn-1",
            session_id="thread-1",
            user_id="user-1",
            seq=sequence,
            item_kind="emitted_event",
            event=event.model_dump(mode="json"),
            created_at=datetime.now(UTC),
        )

    sealed = source(
        AnswerDocumentEvent(
            run_id="turn-1",
            sequence=2,
            node="agent",
            document=answer.document,
            attribution=answer.attribution,
            final_response_identity=identity,
        ),
        2,
    )
    final = await projector.project(sealed, user_id="user-1", thread_id="thread-1")
    assert [r.record_kind for r in final] == ["item_completed", "sidecar"]
    assert final[0].payload["item"]["phase"] == "final_answer"
    assert final[0].payload["item"]["text"] == answer.document.plain_text
    wire = protocol_record_notification(final[-1])
    assert wire["method"] == "vestry/answer/document"
    assert wire["params"]["document"] == answer.document.model_dump(mode="json")
    assert wire["params"]["attribution"] == answer.attribution.model_dump(mode="json")
    for after in (0, 1):
        replay = await projector.replay(
            user_id="user-1", thread_id="thread-1", after_sequence=after
        )
        replay_document = next(
            r for r in replay if r.payload.get("method") == "vestry/answer/document"
        )
        assert protocol_record_notification(replay_document) == wire


@pytest.mark.asyncio
async def test_tool_start_preserves_scheduler_group_and_visibility() -> None:
    turn_control = _TurnControl()
    projector = ChatProtocolProjector(turn_control)  # type: ignore[arg-type]
    group = {"id": "parallel-1", "mode": "parallel", "index": 0, "size": 2}
    display = {"hidden": False, "state": "running"}
    record = ChatRunEventRecord(
        global_seq=2,
        run_id="turn-1",
        session_id="thread-1",
        user_id="user-1",
        seq=1,
        item_kind="emitted_event",
        event={
            "event": "tool_call",
            "call_id": "exec-1",
            "tool_name": "analysis_exec",
            "arguments": {"values": [{"key": "total", "expression": "1 + 2"}]},
            "execution_group": group,
            "display": display,
        },
        created_at=datetime(2026, 8, 15, tzinfo=UTC),
    )
    await projector.project(record, user_id="user-1", thread_id="thread-1")
    assert len(turn_control.writes) == 1
    item = turn_control.writes[0].payload["item"]
    assert item["startedAtMs"] == int(record.created_at.timestamp() * 1000)
    assert item["executionGroup"] == group
    assert item["display"] == display
    assert item["arguments"] == record.event["arguments"]


async def test_archived_yielded_command_uses_turn_owned_execution_receipt():
    from datetime import UTC, datetime
    from vestry.runtime.chat_turn_control import ChatProtocolRecord

    calls = []

    async def read_outcomes(*, user_id, thread_id, turn_ids):
        calls.append((user_id, thread_id, turn_ids))
        return {
            "turn-a": {
                "exec_a": {"status": "failed", "duration_ms": 51986, "exit_code": 1}
            }
        }

    item = ChatProtocolRecord(
        user_id="actor",
        thread_id="thread",
        turn_id="turn-a",
        sequence=12,
        source_key="terminal",
        source_sequence=31,
        record_kind="turn_completed",
        payload={"turn": {"id": "turn-a", "status": "interrupted"}},
        context_only=False,
        created_at=datetime.now(UTC),
    )

    class History:
        async def history_record_pages(self, **kwargs):
            yield (item,)

    projector = ChatProtocolProjector(History(), analysis_outcomes=read_outcomes)
    pages = [
        p async for p in projector.replay_pages(user_id="actor", thread_id="thread")
    ]
    assert calls == [("actor", "thread", ("turn-a",))]
    assert (
        pages[0][0].payload["turn"]["analysisOutcomes"]["exec_a"]["duration_ms"]
        == 51986
    )
    assert "analysisOutcomes" not in item.payload["turn"]


@pytest.mark.parametrize("status,state", [("started","running"), ("completed","success"), ("failed","error")])
def test_native_search_restores_registered_tool_surface_on_replay(status, state):
    from vestry.orchestrator.tools_web import WEB_SEARCH_TOOL, native_web_work_display
    from vestry.runtime.chat_protocol import protocol_record_notification
    from vestry.runtime.chat_turn_control import ChatProtocolRecord

    details = {"action": "find_in_page", "pattern": "revenue", "url": "https://example.org"}
    registered = native_web_work_display(status)
    older = {key: value for key, value in registered.items() if key != "group_title"}
    for metadata in ({}, {"display": older}, {"display": registered}):
        notification = protocol_record_notification(ChatProtocolRecord(
            user_id="u", thread_id="t", turn_id="r", sequence=3, source_key="k", source_sequence=12,
            record_kind="sidecar", context_only=False, created_at=datetime.now(UTC),
            payload={"method": "vestry/work/activity", "params": {
                "activity_key": "web_search", "item_id": "r:web:1", "status": status,
                "metadata": metadata, "details": details,
            }},
        ))
        display = notification["params"]["metadata"]["display"]
        assert display["group_title"] == {
            "running": "Reviewing web sources", "completed": "Reviewed web sources",
        }
        assert display["activity_surface"] == WEB_SEARCH_TOOL.display.activity_surface == "work"
        assert display["result_surface"] == WEB_SEARCH_TOOL.display.result_surface
        assert display["interaction_kind"] == "none"
        assert display["state"] == state
        assert notification["params"]["details"] == details
        assert notification["seq"] == 3
