"""Wire-level checks for failed record and transcript reads."""

import json
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
import sentry_sdk

from tests.test_sentry_failure_contracts import envelopes, events
from vestry.attribution.history import (
    read_persisted_attribution,
    read_persisted_run_snapshot,
)
from vestry.infrastructure.runtime_store.attribution_records import (
    RECORD_KINDS,
    load_snapshots,
)
from vestry.infrastructure.runtime_store.store import RuntimeStore
from vestry.runtime.chat_turn_control import ChatReplaySnapshot


def failure_metadata(sent):
    assert all(item.type != "attachment" for env in sent for item in env.items)
    (event,) = events(sent)
    assert event["exception"]["values"][-1]["stacktrace"]["frames"]
    assert "inputs" not in event["contexts"]["failure"]
    assert "END_CANARY" not in json.dumps(event)
    return event["contexts"]["failure"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "reader", [read_persisted_attribution, read_persisted_run_snapshot]
)
async def test_invalid_json_shape_does_not_break_failure_annotation(
    monkeypatch, reader
):
    with envelopes(monkeypatch) as sent:
        try:
            reader(["unexpected array"])
        except Exception as exc:
            sentry_sdk.capture_exception(exc)
    assert failure_metadata(sent)["operation"].startswith("attribution.")
    assert "unexpected array" not in json.dumps(events(sent))


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "operation", ["graph", "snapshot", "answer", "record", "frontier"]
)
async def test_original_failure_preserves_location_without_record_contents(
    monkeypatch, operation
):
    payload = {
        "schema_version": 999,
        "run_id": "run-1",
        "session_id": "session-1",
        "evidence": [],
        "raw_input": "完整失败输入" * 20000 + "END_CANARY",
    }
    frontier = {
        "storage_version": 1,
        "schema_version": 4,
        "run_id": "run-1",
        "session_id": "session-1",
        "counts": {kind: int(kind == "sources") for kind in RECORD_KINDS},
    }
    rows = (
        [
            {
                "snapshot_index": 0,
                "kind": "sources",
                "ordinal": 17,
                "payload": json.dumps(payload, ensure_ascii=False),
            }
        ]
        if operation == "record"
        else []
    )
    with envelopes(monkeypatch) as sent:
        try:
            if operation == "graph":
                read_persisted_attribution(payload)
            elif operation == "snapshot":
                read_persisted_run_snapshot(payload)
            elif operation == "answer":
                RuntimeStore.__new__(
                    RuntimeStore
                )._interaction_from_rag_conversation_row(
                    {
                        "id": "row-17",
                        "session_id": "session-1",
                        "user_id": "user-1",
                        "thinking_steps": None,
                        "document": payload,
                        "attribution": {},
                    }
                )
            else:
                await load_snapshots(
                    SimpleNamespace(fetch=AsyncMock(return_value=rows)),
                    [frontier],
                    user_id="user-1",
                )
        except Exception as exc:
            original = exc
            sentry_sdk.capture_exception(exc)
        else:
            pytest.fail("Expected corrupt stored input to fail")
    assert len(events(sent)) == 1
    meta = failure_metadata(sent)
    assert meta["operation"] == events(sent)[0]["tags"]["failure_operation"]
    assert events(sent)[0]["exception"]["values"][-1]["type"] == type(original).__name__
    if operation == "answer":
        assert meta["record_id"] == "row-17"
    if operation == "record":
        assert meta["record_ordinal"] == 17


@pytest.mark.asyncio
async def test_graph_failure_keeps_original_exception_and_adds_row_identity(
    monkeypatch,
):
    from tests.attribution.test_history_upcast import legacy_answer

    answer, graph = legacy_answer()
    graph["schema_version"] = 999
    graph["session_id"] = "wrong-session-in-payload"
    with envelopes(monkeypatch) as sent:
        try:
            RuntimeStore.__new__(RuntimeStore)._interaction_from_rag_conversation_row(
                {
                    "id": "row-42",
                    "session_id": "old-session",
                    "user_id": "user-1",
                    "thinking_steps": None,
                    "document": answer.document.model_dump(mode="json"),
                    "attribution": graph,
                }
            )
        except Exception as exc:
            sentry_sdk.capture_exception(exc)
    meta = failure_metadata(sent)
    assert meta["operation"] == "attribution.graph.read"
    assert meta["record_id"] == "row-42"
    assert meta["session_id"] == "old-session"
    assert "wrong-session-in-payload" not in json.dumps(events(sent))


@pytest.mark.asyncio
async def test_bootstrap_reports_protocol_record_position(monkeypatch):
    import asyncio

    from vestry.presentation.routers.agents import _bootstrap_ws_send_loop
    from vestry.runtime.chat_turn_control import ChatProtocolRecord

    record = ChatProtocolRecord(
        user_id="user-1",
        thread_id="session-1",
        turn_id="run-1",
        sequence=42,
        source_key="rollout:run-1:item:0",
        source_sequence=9,
        record_kind="item_started",
        payload={"atMs": 1},
        context_only=False,
        created_at=datetime.now(UTC),
    )

    async def pages(**_kwargs):
        yield [record]

    actor = SimpleNamespace(
        replay_snapshot=AsyncMock(
            return_value=ChatReplaySnapshot(
                through_sequence=42, visible_turn_ids=("run-1",), active_turn_id=None
            )
        ),
        fetch_replay_pages=pages,
    )
    with envelopes(monkeypatch, "vestry.presentation.routers.agents") as sent:
        await _bootstrap_ws_send_loop(
            SimpleNamespace(send_json=AsyncMock(), close=AsyncMock()),
            actor,
            None,
            session_id="session-1",
            analysis_service=None,
            actor="user-1",
            after_seq=0,
            subscribe_request_id="subscribe-1",
            ready=asyncio.Event(),
        )
    assert len(events(sent)) == 1
    event = events(sent)[0]
    assert event["tags"]["stage"] == "project_record"
    assert event["tags"]["request_id"] == "subscribe-1"
    assert failure_metadata(sent)["record_seq"] == 42


@pytest.mark.asyncio
async def test_stored_json_never_enters_the_report(monkeypatch):
    frontier = {
        "storage_version": 1,
        "schema_version": 4,
        "run_id": "run-1",
        "session_id": "session-1",
        "counts": {kind: int(kind == "sources") for kind in RECORD_KINDS},
    }
    rows = [
        {
            "snapshot_index": 0,
            "kind": "sources",
            "ordinal": 0,
            "payload": json.dumps({"Authorization": "Bearer SECRET_CANARY"}),
        }
    ]
    with envelopes(monkeypatch) as sent:
        try:
            await load_snapshots(
                SimpleNamespace(fetch=AsyncMock(return_value=rows)),
                [frontier],
                user_id="user-1",
            )
        except Exception as exc:
            sentry_sdk.capture_exception(exc)
    assert failure_metadata(sent)["record_ordinal"] == 0
    assert "SECRET_CANARY" not in json.dumps(events(sent))
