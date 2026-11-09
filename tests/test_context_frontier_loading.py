"""Context owns proof decoding; protocol and UI reads retain immutable references."""

import json
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from tests.test_context_assembly import _committed_tool_run
from tests.vql.test_domain_protocol import engine, materialize
from vestry.attribution.run import AttributionRun
from vestry.infrastructure.runtime_store.attribution_records import snapshot_frontier
from vestry.runtime.chat_turn_control import PostgresChatTurnControl
from vestry.runtime.loop.context_assembly import CanonicalChatTranscriptStore
from vestry.runtime.transcript_items import AttributionFrontierItem


@pytest.mark.asyncio
async def test_protocol_reads_do_not_expand_context_or_mutate_persisted_frontier():
    snapshot = AttributionRun.open(run_id="run", session_id="session").freeze()
    frontier = snapshot_frontier(snapshot)
    payload = {
        "markerKind": "attribution_frontier",
        "item": {
            "type": "attribution_frontier",
            "run_id": "run",
            "snapshot": frontier,
        },
    }
    queries = []

    class Connection:
        async def fetch(self, sql, *_args):
            queries.append(sql)
            assert "rag_attribution_records" not in sql
            return [
                {
                    "user_id": "owner",
                    "thread_id": "session",
                    "turn_id": "run",
                    "sequence": 1,
                    "source_key": "source",
                    "source_sequence": 1,
                    "record_kind": "context_marker",
                    "payload": json.dumps(payload),
                    "context_only": True,
                    "created_at": datetime.now(UTC),
                }
            ]

    @asynccontextmanager
    async def connection():
        yield Connection()

    control = PostgresChatTurnControl(
        memory=SimpleNamespace(_connection=connection),
        event_store=None,
    )
    records = await control.protocol_records(user_id="owner", thread_id="session")
    assert len(queries) == 1
    assert records[0].payload == payload
    assert records[0].payload["item"]["snapshot"] == frontier


@pytest.mark.asyncio
async def test_context_reuses_typed_snapshot_for_repeated_reference_projection(
    monkeypatch,
):
    service, _ = engine(n=3)
    bundle = await service.execute(
        {"queries": [{"name": "rows", "domain": "transaction"}]}
    )
    snapshot, _ = materialize(bundle)
    snapshot = snapshot.model_copy(update={"session_id": "session-context"})
    payload = {
        "type": "attribution_frontier",
        "run_id": snapshot.run_id,
        "snapshot": snapshot_frontier(snapshot),
    }
    record = SimpleNamespace(
        record_kind="context_marker",
        turn_id=snapshot.run_id,
        thread_id=snapshot.session_id,
        sequence=1,
        payload={"markerKind": "attribution_frontier", "item": payload},
    )
    calls = []
    rollout = _committed_tool_run(
        snapshot.run_id,
        user="Read",
        answer="Done",
        call_id="read",
        output='{"ref":"e_1234567890abcdef1234"}',
    )
    protocol = tuple(
        SimpleNamespace(
            record_kind="context_marker",
            turn_id=item.run_id,
            thread_id=snapshot.session_id,
            sequence=i + 2,
            payload={"markerKind": item.item_kind, "item": item.event},
        )
        for i, item in enumerate(rollout)
    )

    class Control:
        async def model_context_records(self, **_kwargs):
            return (record, *protocol)

        async def attribution_snapshots(
            self, *, user_id, frontiers, select_evidence=None
        ):
            assert user_id == "owner"
            assert callable(select_evidence)
            assert frontiers == (snapshot_frontier(snapshot),)
            calls.append(frontiers)
            return (snapshot,)

    store = await CanonicalChatTranscriptStore.from_turn_control(
        Control(),
        snapshot.session_id,
        user_id="owner",
    )

    def decode_again(*_args, **_kwargs):
        pytest.fail("Typed database records must not be serialized and decoded again")

    monkeypatch.setattr(AttributionFrontierItem, "from_persisted", decode_again)
    for _ in range(2):
        store.attribution_snapshots_for_replay()
        assert store.history_messages_for_attribution(snapshot)[0]["content"] == "Read"
    assert len(calls) == 1
    assert record.payload["item"]["snapshot"] == snapshot_frontier(snapshot)


@pytest.mark.asyncio
async def test_context_does_not_load_proof_for_non_visible_tool_history():
    snapshot = AttributionRun.open(run_id="hidden", session_id="session").freeze()
    record = SimpleNamespace(
        record_kind="context_marker",
        turn_id="hidden",
        thread_id="session",
        sequence=1,
        payload={
            "markerKind": "attribution_frontier",
            "item": {
                "type": "attribution_frontier",
                "run_id": "hidden",
                "snapshot": snapshot_frontier(snapshot),
            },
        },
    )

    class Control:
        async def model_context_records(self, **_kwargs):
            return (record,)

        async def attribution_snapshots(
            self, *, user_id, frontiers, select_evidence=None
        ):
            assert user_id == "owner"
            assert callable(select_evidence)
            assert frontiers == ()
            return ()

    store = await CanonicalChatTranscriptStore.from_turn_control(
        Control(), "session", user_id="owner"
    )
    assert store.attribution_snapshots_for_replay() == ()
    assert store.history_messages_for_attribution(snapshot) == []


@pytest.mark.asyncio
@pytest.mark.parametrize("mismatch", ["run", "duplicate"])
async def test_typed_frontiers_still_validate_ownership(mismatch):
    snapshot = AttributionRun.open(run_id="run", session_id="session").freeze()
    record = SimpleNamespace(
        run_id="run",
        session_id="session",
        item_kind="attribution_frontier",
        event={"run_id": "other" if mismatch == "run" else "run"},
    )
    records = (record, record) if mismatch == "duplicate" else (record,)
    store = CanonicalChatTranscriptStore(
        records=records, attribution_frontiers=(snapshot,) * len(records)
    )
    with pytest.raises(ValueError, match=r"identity mismatch|duplicated"):
        store.attribution_snapshots_for_replay()
