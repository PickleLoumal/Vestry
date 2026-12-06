from __future__ import annotations

from unittest.mock import AsyncMock

import pytest

from tests.test_session_actor_rollout_items import (
    _admit_control_turn,
    _FakeCoordinator,
    _FakeStore,
    _run_admitted_turn,
)
from vestry.runtime.chat_protocol import fold_protocol_items
from vestry.runtime.contracts import (
    AssistantMessageDeltaEvent,
    AssistantMessageStartedEvent,
    ReasoningDeltaEvent,
    ReasoningWindowCompletedEvent,
    ReasoningWindowStartedEvent,
)
from vestry.runtime.session_actor import SessionActor, TurnStartOp


@pytest.mark.asyncio
async def test_transient_reconnect_snapshot_and_interrupt_preserve_unicode_text():
    store = _FakeStore()
    actor = SessionActor(
        "transient",
        owner_user_id="owner",
        coordinator=_FakeCoordinator(),
        event_store=store,
    )
    await _admit_control_turn(actor, run_id="run", query="stream")
    subscriber = actor.attach(actor="owner")
    await actor._enqueue_event(
        AssistantMessageStartedEvent(
            run_id="run", sequence=0, item_id="item", phase="commentary", output_index=0
        )
    )
    for sequence, delta in enumerate(("A😀", "B", "中文"), 1):
        await actor._enqueue_event(
            AssistantMessageDeltaEvent(
                run_id="run",
                sequence=sequence,
                item_id="item",
                phase="commentary",
                output_index=0,
                delta=delta,
            )
        )
    assert len(store.batches) == 1  # One item start; zero text writes.
    live = []
    while not subscriber.queue.empty():
        frame = subscriber.queue.get_nowait()
        if frame.get("method") == "item/agentMessage/delta":
            live.append(frame)
    assert [frame["params"]["textOffset"] for frame in live] == [0, 3, 4]
    snapshot = actor.transient_notifications()
    assert snapshot[0]["params"]["delta"] == "A😀B中文"
    assert snapshot[0]["params"]["textOffset"] == 0
    assert "seq" not in snapshot[0]
    # A live subscriber may already have all text; the durable terminal snapshot
    # describes the same covered range, not another append of that body.
    actor._next_abort_seq = 4
    await actor._emit_aborted("run", reason="interrupted")
    assert actor.transient_notifications() == ()
    records = await actor._turn_control.protocol_records(
        user_id="owner", thread_id="transient"
    )
    snapshots = [row for row in records if row.record_kind == "item_delta"]
    assert len(snapshots) == 1
    assert snapshots[0].payload["textOffset"] == 0
    assert snapshots[0].payload["delta"] == "A😀B中文"
    item = next(item for item in fold_protocol_items(records) if item["id"] == "item")
    assert item["text"] == "A😀B中文"
    assert not any(
        row.record_kind == "item_completed" and row.payload["item"]["id"] == "item"
        for row in records
    )
    await actor.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("status", ["completed", "cancelled"])
async def test_reasoning_completion_materializes_once_without_reading_old_deltas(
    status,
):
    store = _FakeStore()
    actor = SessionActor(
        "reasoning",
        owner_user_id="owner",
        coordinator=_FakeCoordinator(),
        event_store=store,
    )
    await _admit_control_turn(actor, run_id="run", query="stream")
    await actor._enqueue_event(
        ReasoningWindowStartedEvent(
            run_id="run", sequence=0, window_id="window", provider_turn=0
        )
    )
    for sequence in range(1, 101):
        await actor._enqueue_event(
            ReasoningDeltaEvent(
                run_id="run",
                sequence=sequence,
                window_id="window",
                provider_turn=0,
                chunk_seq=sequence - 1,
                delta="think ",
            )
        )
    assert len(store.batches) == 1
    actor._chat_protocol._item_text = AsyncMock(
        side_effect=AssertionError("no delta reads")
    )
    await actor._enqueue_event(
        ReasoningWindowCompletedEvent(
            run_id="run",
            sequence=101,
            window_id="window",
            provider_turn=0,
            duration_ms=100,
            status=status,
        )
    )
    assert len(store.batches) == 2
    assert store.batches[-1][2][0].text == "think " * 100
    assert actor.transient_notifications() == ()
    records = await actor._turn_control.protocol_records(
        user_id="owner", thread_id="reasoning"
    )
    item = next(item for item in fold_protocol_items(records) if item["id"] == "window")
    assert item["content"] == ["think " * 100]
    assert sum(row.record_kind == "item_completed" for row in records) == (
        status == "completed"
    )
    await actor.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("status", ["completed", "cancelled", "unclosed", "filtered"])
async def test_public_summary_parts_keep_their_text_offsets_and_survive_replay(status):
    actor = SessionActor(
        "public-summary",
        owner_user_id="owner",
        coordinator=_FakeCoordinator(),
        event_store=_FakeStore(),
    )
    await _admit_control_turn(actor, run_id="run", query="summary")
    start = {"run_id": "run", "window_id": "window", "provider_turn": 0}
    await actor._enqueue_event(ReasoningWindowStartedEvent(sequence=0, **start))
    subscriber = actor.attach(actor="owner")
    for seq, (index, text) in enumerate(
        [(0, "A😀"), (None, "internal"), (2, "第三段"), (0, " B")], start=1
    ):
        await actor._enqueue_event(
            ReasoningDeltaEvent(
                sequence=seq, chunk_seq=seq, summary_index=index, delta=text, **start
            )
        )
    sent = []
    while not subscriber.queue.empty():
        frame = subscriber.queue.get_nowait()
        if frame.get("method") == "item/reasoning/summaryTextDelta":
            params = frame["params"]
            sent.append((params["summaryIndex"], params["textOffset"], params["delta"]))
    assert sent == [(0, 0, "A😀"), (2, 0, "第三段"), (0, 3, " B")]
    if status == "unclosed":
        await actor._persist_partial_text("run")
    else:
        await actor._enqueue_event(
            ReasoningWindowCompletedEvent(
                sequence=5,
                duration_ms=20,
                status="error" if status == "filtered" else status,
                finish_reason="content_filter" if status == "filtered" else None,
                **start,
            )
        )
    records = await actor._turn_control.protocol_records(
        user_id="owner", thread_id="public-summary"
    )
    assert actor.transient_notifications() == ()
    item = next(item for item in fold_protocol_items(records) if item["id"] == "window")
    if status == "filtered":
        assert item["summaryRetracted"] is True
        assert item["summary"] == []
        assert item["content"] == []
    else:
        assert item["summary"] == ["A😀 B", "", "第三段"]
        assert item["content"] == ["internal"]
    assert any(record.record_kind == "item_completed" for record in records) == (
        status in {"completed", "filtered"}
    )
    await actor.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("persisted", [False, True])
async def test_actor_reuses_known_interaction_persistence_receipt(
    persisted, monkeypatch
):
    monkeypatch.setattr(
        "vestry.application.services.profiles.ProfileService.get_timezone",
        AsyncMock(return_value="UTC"),
    )

    class Coordinator(_FakeCoordinator):
        async def stream(self, **kwargs):
            async for event in super().stream(**kwargs):
                yield event
            kwargs["_persistence_receipt"].persisted = persisted

    actor = SessionActor(
        "receipt",
        owner_user_id="owner",
        coordinator=Coordinator(),
        event_store=_FakeStore(),
    )
    actor._ensure_completed_interaction_persisted = AsyncMock(return_value=True)
    await _run_admitted_turn(
        actor,
        TurnStartOp(
            kind="turn/start",
            query="test",
            actor="owner",
            user_id="owner",
            provider="deepseek",
            provider_model="deepseek-test",
            run_id="run",
        ),
    )
    assert actor._ensure_completed_interaction_persisted.await_count == (not persisted)
    await actor.close()


def test_completed_item_replaces_draft_in_cold_projection():
    from tests.test_chat_history_compact_replay import record
    from vestry.runtime.chat_protocol import compact_protocol_records

    source = (
        record(
            1,
            "item_started",
            {
                "item": {
                    "id": "answer",
                    "type": "agentMessage",
                    "text": "",
                    "phase": "commentary",
                }
            },
        ),
        record(
            2,
            "item_delta",
            {
                "itemId": "answer",
                "method": "item/agentMessage/delta",
                "delta": "Draft",
            },
        ),
        record(
            3,
            "item_completed",
            {
                "item": {
                    "id": "answer",
                    "type": "agentMessage",
                    "text": "Authoritative",
                    "phase": "commentary",
                }
            },
        ),
    )
    compact = compact_protocol_records(source)
    assert [item.sequence for item in compact] == [1, 3]
    assert fold_protocol_items(compact)[0]["text"] == "Authoritative"
