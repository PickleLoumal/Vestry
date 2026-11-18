"""Roundtrip real failure inputs through SDK attachments and offline replay."""

import json
import subprocess
import sys
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
import sentry_sdk

from scripts.replay_sentry_failure import replay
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


def reproduction(sent):
    attachments = [
        item
        for envelope in sent
        for item in envelope.items
        if item.headers.get("filename") == "vestry-reproduction.json"
    ]
    assert len(attachments) == 1
    return json.loads(attachments[0].get_bytes())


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
            original = exc
            sentry_sdk.capture_exception(exc)
    failure = reproduction(sent)
    assert failure["inputs"]["payload"] == ["unexpected array"]
    with pytest.raises(type(original)) as reproduced:
        await replay(failure)
    assert str(reproduced.value) == str(original)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "operation", ["graph", "snapshot", "answer", "record", "frontier"]
)
async def test_original_failure_roundtrips_without_database(
    monkeypatch, tmp_path, operation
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
    attachment = reproduction(sent)
    assert attachment["expected_exception"] == {
        "type": type(original).__name__,
        "message": str(original),
    }
    with pytest.raises(type(original)) as reproduced:
        await replay(attachment)
    assert str(reproduced.value) == str(original)
    if operation in {"graph", "snapshot", "answer", "record"}:
        assert "END_CANARY" in json.dumps(attachment)
    if operation == "answer":
        assert attachment["identity"]["record_id"] == "row-17"
    if operation == "record":
        assert attachment["identity"]["record_ordinal"] == 17
    assert events(sent)[0]["tags"]["failure_operation"] == attachment["operation"]
    if operation == "frontier":
        path = tmp_path / "vestry-reproduction.json"
        path.write_text(json.dumps(attachment))
        command = [sys.executable, "-m", "scripts.replay_sentry_failure", str(path)]
        result = subprocess.run(command, capture_output=True, text=True)
        assert result.returncode == 0, result.stderr
        assert json.loads(result.stdout)["matched"] is True
        attachment["inputs"]["frontier"]["counts"]["sources"] = 0
        path.write_text(json.dumps(attachment))
        result = subprocess.run(command, capture_output=True, text=True)
        assert result.returncode == 1
        assert "now succeeds" in result.stderr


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
            original = exc
            sentry_sdk.capture_exception(exc)
    failure = reproduction(sent)
    assert failure["operation"] == "attribution.graph.read"
    assert failure["identity"]["record_id"] == "row-42"
    assert failure["identity"]["user_id"] == "user-1"
    assert failure["identity"]["session_id"] == "old-session"
    assert failure["inputs"]["payload"]["session_id"] == "wrong-session-in-payload"
    assert len(events(sent)) == 1
    with pytest.raises(type(original)) as reproduced:
        await replay(failure)
    assert str(reproduced.value) == str(original)


@pytest.mark.asyncio
async def test_bootstrap_attachment_replays_exact_protocol_record(monkeypatch):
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
    failure = reproduction(sent)
    assert failure["identity"]["record_seq"] == 42
    with pytest.raises(KeyError) as reproduced:
        await replay(failure)
    assert str(reproduced.value) == failure["expected_exception"]["message"]


@pytest.mark.asyncio
async def test_credentials_in_stored_json_are_scrubbed_and_marked(monkeypatch):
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
    failure = reproduction(sent)
    assert failure["credentials_redacted"] is True
    assert "SECRET_CANARY" not in failure["inputs"]["payload_json"]
