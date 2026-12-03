from __future__ import annotations

from typing import Any

import pytest

from vestry.attribution.contracts import AnswerDocument, AttributionGraphSnapshot
from vestry.runtime.chat_turn_control import (
    TURN_ABORTED_CONTEXT_MARKER,
    ChatProtocolRecordWrite,
    ChatTurnControlError,
    ChatTurnStatus,
    InMemoryChatTurnControl,
)
from vestry.runtime.contracts import (
    RunCompletedEvent,
    RunError,
    RunFailedEvent,
    RunInterruptedEvent,
    RunOutput,
)
from vestry.runtime.durable_intent import (
    IntentFrontierCheckpoint,
    NullDurableIntentCheckpointStore,
)


class _IntentFence(NullDurableIntentCheckpointStore):
    async def admit(self, _checkpoint: Any, *, lease_id: str) -> bool:
        assert lease_id
        return True


class _EventStore:
    def __init__(self) -> None:
        self.thread_items: list[dict[str, Any]] = []

    async def commit_terminal(self, **_kwargs: Any) -> list[Any]:
        return []

    async def append_thread_items(self, **kwargs: Any) -> list[Any]:
        self.thread_items.append(kwargs)
        return []


def _control(event_store: _EventStore | None = None) -> InMemoryChatTurnControl:
    return InMemoryChatTurnControl(
        intent_store=_IntentFence(),  # type: ignore[arg-type]
        event_store=event_store or _EventStore(),  # type: ignore[arg-type]
    )


def _completed(turn_id: str, *, thread_id: str = "thread-1") -> RunCompletedEvent:
    document = AnswerDocument.create(
        document_id=f"document-{turn_id}",
        revision=1,
        visibility="user",
        blocks=(),
        plain_text="完成",
    )
    attribution = AttributionGraphSnapshot.create(
        graph_id=f"graph-{turn_id}",
        run_id=turn_id,
        session_id=thread_id,
        document_id=document.document_id,
        revision=document.revision,
    )
    return RunCompletedEvent(
        run_id=turn_id,
        sequence=1,
        output=RunOutput(document=document, attribution=attribution),
        final_response_identity={
            "response_id": None,
            "item_id": f"{turn_id}:assistant",
            "output_index": 0,
            "provider_turn": 0,
            "phase": "final_answer",
        },
    )


def _checkpoint(
    turn_id: str = "turn-1",
    *,
    thread_id: str = "thread-1",
) -> IntentFrontierCheckpoint:
    return IntentFrontierCheckpoint(
        phase="admitted",
        run_id=turn_id,
        session_id=thread_id,
        user_id="user-1",
        actor="user-1",
        query="原始问题",
        provider="glm",
        provider_model="glm-5.2",
        runtime_metadata={},
        frontier_index=0,
    )


async def _start(
    control: InMemoryChatTurnControl,
    turn_id: str,
    *,
    thread_id: str = "thread-1",
    client_id: str | None = None,
    text: str = "原始问题",
):
    turn = (
        await control.admit_start(
            checkpoint=_checkpoint(turn_id, thread_id=thread_id),
            lease_id=f"lease-{turn_id}",
            kind="regular",
            client_user_message_id=client_id,
            input_items=({"type": "text", "text": text},),
        )
    ).turn
    await control.publish_initial_input(
        user_id="user-1",
        thread_id=thread_id,
        turn_id=turn_id,
    )
    return turn


@pytest.mark.asyncio
async def test_protocol_item_reads_keep_identity_order_and_exclude_context():
    control = _control()
    await _start(control, "turn-1")
    records = (
        ("item_started", {"item": {"id": "a"}}, False),
        ("item_delta", {"itemId": "a", "delta": "one"}, False),
        ("context_marker", {"itemId": "a", "snapshot": "private"}, True),
        ("item_delta", {"itemId": "b", "delta": "unrelated"}, False),
        ("item_delta", {"itemId": "a", "delta": "two"}, False),
    )
    await control.append_protocol_records(
        user_id="user-1",
        thread_id="thread-1",
        turn_id="turn-1",
        records=tuple(
            ChatProtocolRecordWrite(
                source_key=f"item-read:{index}",
                source_sequence=index,
                record_kind=kind,
                payload=payload,
                context_only=context,
            )
            for index, (kind, payload, context) in enumerate(records)
        ),
    )
    delta = await control.protocol_records(
        user_id="user-1",
        thread_id="thread-1",
        turn_ids=("turn-1",),
        include_context=False,
        record_kinds=("item_delta",),
        item_id="a",
    )
    assert [r.payload["delta"] for r in delta] == ["one", "two"]
    starts = await control.protocol_records(
        user_id="user-1",
        thread_id="thread-1",
        turn_ids=("turn-1",),
        include_context=False,
        record_kinds=("item_started",),
        item_id="a",
    )
    assert len(starts) == 1
    assert starts[0].payload["item"]["id"] == "a"
    assert not await control.protocol_records(
        user_id="other-owner",
        thread_id="thread-1",
        item_id="a",
    )


@pytest.mark.asyncio
async def test_stale_executor_cannot_publish_terminal():
    from unittest.mock import AsyncMock

    from vestry.runtime.durable_intent import DurableIntentLeaseLost

    control = _control()
    await _start(control, "stale")
    control.intent_store.owns_lease = AsyncMock(return_value=False)
    control.event_store.commit_terminal = AsyncMock()
    with pytest.raises(DurableIntentLeaseLost):
        await control.commit_terminal(
            user_id="user-1",
            thread_id="thread-1",
            turn_id="stale",
            items=(),
            terminal=_completed("stale"),
            intent_lease_id="old-lease",
        )
    control.event_store.commit_terminal.assert_not_awaited()
    assert await control.has_active_turns(user_id="user-1")
    control.intent_store.owns_lease.return_value = True
    await control.commit_terminal(
        user_id="user-1",
        thread_id="thread-1",
        turn_id="stale",
        items=(),
        terminal=_completed("stale"),
        intent_lease_id="new-lease",
    )
    control.event_store.commit_terminal.assert_awaited_once()
    assert not await control.has_active_turns(user_id="user-1")


@pytest.mark.asyncio
async def test_background_admission_uses_owner_active_turns_across_threads() -> None:
    control = _control()
    assert not await control.has_active_turns(user_id="user-1")
    await _start(control, "turn-1", thread_id="thread-1")
    await _start(control, "turn-2", thread_id="thread-2")
    assert await control.has_active_turns(user_id="user-1")
    assert not await control.has_active_turns(user_id="user-2")
    for turn_id, thread_id in (("turn-1", "thread-1"), ("turn-2", "thread-2")):
        await control.commit_terminal(
            user_id="user-1",
            thread_id=thread_id,
            turn_id=turn_id,
            items=(),
            terminal=_completed(turn_id, thread_id=thread_id),
        )
        assert await control.has_active_turns(user_id="user-1") == (turn_id == "turn-1")


@pytest.mark.asyncio
async def test_start_rejects_client_id_reuse_for_different_input() -> None:
    event_store = _EventStore()
    control = _control(event_store)
    first = await _start(
        control, "turn-first", client_id="same-client-id", text="first"
    )
    await control.commit_terminal(
        user_id="user-1",
        thread_id="thread-1",
        turn_id=first.id,
        items=(),
        terminal=_completed(first.id),
    )
    with pytest.raises(ChatTurnControlError) as conflict:
        await _start(control, "turn-second", client_id="same-client-id", text="second")
    assert conflict.value.code == "CLIENT_MESSAGE_CONFLICT"

    published_text = [
        call["items"][0]["content"][0]["text"] for call in event_store.thread_items
    ]
    assert published_text == ["first"]


@pytest.mark.asyncio
async def test_steer_remains_open_after_an_empty_drain_until_terminal_commit() -> None:
    control = _control()
    turn = await _start(control, "turn-1", client_id="message-1")

    await control.steer(
        user_id="user-1",
        thread_id="thread-1",
        expected_turn_id=turn.id,
        client_user_message_id="message-2",
        input_items=({"type": "text", "text": "补充条件"},),
    )
    first_drain = await control.drain_pending_inputs(
        user_id="user-1", thread_id="thread-1", turn_id=turn.id
    )
    assert [item.client_user_message_id for item in first_drain.inputs] == ["message-2"]
    assert (
        await control.drain_pending_inputs(
            user_id="user-1", thread_id="thread-1", turn_id=turn.id
        )
    ).inputs == ()

    assert (
        await control.steer(
            user_id="user-1",
            thread_id="thread-1",
            expected_turn_id=turn.id,
            client_user_message_id="message-3",
            input_items=({"type": "text", "text": "稍后的补充"},),
        )
    ).turn.id == turn.id


@pytest.mark.asyncio
async def test_interrupted_unconsumed_steer_can_start_once_under_its_original_id():
    control = _control()
    active = await _start(control, "first")
    payload = ({"type": "text", "text": "change course"},)
    await control.steer(
        user_id="user-1",
        thread_id="thread-1",
        expected_turn_id=active.id,
        client_user_message_id="steer",
        input_items=payload,
    )
    await control.commit_terminal(
        user_id="user-1",
        thread_id="thread-1",
        turn_id=active.id,
        items=(),
        terminal=RunInterruptedEvent(run_id=active.id, sequence=1),
    )
    retried = await _start(control, "second", client_id="steer", text="change course")
    duplicate = await control.steer(
        user_id="user-1",
        thread_id="thread-1",
        expected_turn_id=active.id,
        client_user_message_id="steer",
        input_items=payload,
    )
    assert retried.id == "second"
    assert duplicate.replayed and duplicate.turn.id == retried.id


@pytest.mark.asyncio
async def test_interrupt_targets_the_exact_active_turn() -> None:
    control = _control()
    await _start(control, "turn-1")

    with pytest.raises(ChatTurnControlError) as mismatch:
        await control.request_interrupt(
            user_id="user-1", thread_id="thread-1", turn_id="different-turn"
        )
    assert mismatch.value.code == "EXPECTED_TURN_MISMATCH"
    assert mismatch.value.data == {"actualTurnId": "turn-1"}

    interrupted = await control.request_interrupt(
        user_id="user-1", thread_id="thread-1", turn_id="turn-1"
    )
    assert interrupted is not None and interrupted.interrupt_requested


@pytest.mark.asyncio
async def test_fork_before_turn_snapshots_ancestors_into_a_new_linear_thread() -> None:
    control = _control()
    root = await _start(control, "turn-root", text="root")
    await control.commit_terminal(
        user_id="user-1",
        thread_id="thread-1",
        turn_id=root.id,
        items=(),
        terminal=_completed(root.id),
    )
    original = await _start(control, "turn-original", text="original")

    fork = await control.fork_thread(
        user_id="user-1",
        source_thread_id="thread-1",
        new_thread_id="thread-fork",
        metadata={"model": "glm-5.2", "cwd": "/workspace"},
        last_turn_id=None,
        before_turn_id=original.id,
    )
    assert fork.session_id == "thread-fork"
    assert fork.forked_from_id == "thread-1"
    assert fork.turn_ids == (root.id,)

    replacement = await _start(
        control, "turn-replacement", thread_id="thread-fork", text="edited"
    )
    assert await control.thread_turn_ids(user_id="user-1", thread_id="thread-fork") == (
        root.id,
        replacement.id,
    )
    assert await control.thread_turn_ids(user_id="user-1", thread_id="thread-1") == (
        root.id,
        original.id,
    )


@pytest.mark.asyncio
async def test_fork_answer_delivery_scope_preserves_immutable_origin_and_tenant() -> None:
    from dataclasses import replace
    from vestry.runtime.chat_protocol import protocol_record_notification

    control = _control()
    root = await _start(control, "turn-root", text="root")
    terminal = _completed(root.id)
    await control.commit_terminal(
        user_id="user-1", thread_id="thread-1", turn_id=root.id,
        items=(), terminal=terminal,
    )
    payload = {
        "run_id": root.id, "sequence": 1, "node": None,
        "document": terminal.output.document.model_dump(mode="json"),
        "attribution": terminal.output.attribution.model_dump(mode="json"),
        "final_response_identity": terminal.final_response_identity.model_dump(mode="json"),
    }
    original = await control.append_protocol_records(
        user_id="user-1", thread_id="thread-1", turn_id=root.id,
        records=(ChatProtocolRecordWrite(
            "legacy-answer", 1, "sidecar",
            {"method": "vestry/answer/document", "params": payload},
        ),),
    )
    for source, child in (("thread-1", "fork"), ("fork", "grandchild")):
        await control.fork_thread(
            user_id="user-1", source_thread_id=source, new_thread_id=child,
            metadata={}, last_turn_id=None, before_turn_id=None,
        )
        copied = await control.protocol_records(user_id="user-1", thread_id=child)
        record = next(r for r in copied if r.source_key == "legacy-answer")
        assert record.payload == original[0].payload
        wire = protocol_record_notification(record)
        assert wire["scope"] == {"threadId": child, "turnId": root.id}
        assert wire["params"]["attribution"] == payload["attribution"]
        assert wire["params"]["document"] == payload["document"]
        assert not await control.protocol_records(user_id="other", thread_id=child)
    with pytest.raises(ChatTurnControlError, match="owning turn"):
        protocol_record_notification(replace(original[0], turn_id="unrelated-turn"))
    with pytest.raises(ChatTurnControlError, match="no rollout"):
        await control.fork_thread(
            user_id="other", source_thread_id="thread-1", new_thread_id="stolen",
            metadata={}, last_turn_id=None, before_turn_id=None,
        )


@pytest.mark.asyncio
async def test_fork_without_boundary_freezes_snapshot_without_mutating_source() -> None:
    control = _control()
    completed = await _start(control, "turn-completed", text="completed")
    await control.append_protocol_records(
        user_id="user-1",
        thread_id="thread-1",
        turn_id=completed.id,
        records=(
            ChatProtocolRecordWrite(
                source_key="rollout:turn-completed:emitted_event:0",
                source_sequence=100,
                record_kind="turn_started",
                payload={"turn": {"id": completed.id}},
            ),
        ),
    )
    await control.commit_terminal(
        user_id="user-1",
        thread_id="thread-1",
        turn_id=completed.id,
        items=(),
        terminal=_completed(completed.id),
    )
    active = await _start(control, "turn-active", text="before fork")
    await control.append_protocol_records(
        user_id="user-1",
        thread_id="thread-1",
        turn_id=active.id,
        records=(
            ChatProtocolRecordWrite(
                source_key="rollout:turn-active:emitted_event:0",
                source_sequence=900,
                record_kind="turn_started",
                payload={"turn": {"id": active.id}},
            ),
            ChatProtocolRecordWrite(
                source_key="rollout:turn-active:thread_item:0",
                source_sequence=901,
                record_kind="item_completed",
                payload={"item": {"id": "before-fork"}},
            ),
            ChatProtocolRecordWrite(
                source_key="rollout:turn-active:emitted_event:sidecar",
                source_sequence=2,
                record_kind="sidecar",
                payload={
                    "namespace": "vestry",
                    "event": {"event": "work_update", "label": "Working"},
                },
            ),
        ),
    )
    await control.steer(
        user_id="user-1",
        thread_id="thread-1",
        expected_turn_id=active.id,
        client_user_message_id="pending-steer",
        input_items=({"type": "text", "text": "not committed"},),
    )

    metadata = {
        "model": "glm-5.2",
        "provider": "glm",
        "settings": {"serviceTier": "priority"},
    }
    fork = await control.fork_thread(
        user_id="user-1",
        source_thread_id="thread-1",
        new_thread_id="thread-fork",
        metadata=metadata,
        last_turn_id=None,
        before_turn_id=None,
    )

    assert fork.session_id == "thread-fork"
    metadata["settings"]["serviceTier"] = "mutated"
    assert fork.metadata["settings"] == {"serviceTier": "priority"}
    assert (
        await control.thread_metadata(user_id="user-1", thread_id="thread-fork")
        == fork.metadata
    )
    fork.metadata["settings"]["serviceTier"] = "mutated response"
    assert await control.thread_metadata(user_id="user-1", thread_id="thread-fork") == {
        "model": "glm-5.2",
        "provider": "glm",
        "settings": {"serviceTier": "priority"},
    }
    assert fork.turn_ids == (completed.id, active.id)
    assert fork.turns[-1].thread_id == "thread-fork"
    assert fork.turns[-1].status is ChatTurnStatus.INTERRUPTED
    child_snapshot = await control.replay_snapshot(
        user_id="user-1", thread_id="thread-fork"
    )
    assert child_snapshot.visible_turn_ids == (completed.id, active.id)
    assert child_snapshot.active_turn_id is None
    source_active = await control.active_turn(user_id="user-1", thread_id="thread-1")
    assert source_active is not None
    assert source_active.id == active.id
    assert source_active.status is ChatTurnStatus.IN_PROGRESS
    assert [
        item.state for item in control._inputs[("user-1", "thread-fork", active.id)]
    ] == ["committed"]

    child_records = await control.protocol_records(
        user_id="user-1", thread_id="thread-fork"
    )
    assert (
        await control.protocol_records(
            user_id="user-1",
            thread_id="thread-fork",
            after_sequence=0,
        )
        == child_records
    )
    assert [(record.turn_id, record.sequence) for record in child_records[:4]] == [
        (completed.id, 1),
        (active.id, 2),
        (active.id, 3),
        (active.id, 4),
    ]
    markers = child_records[4:]
    assert all(
        record.context_only and record.record_kind == "context_marker"
        for record in markers
    )
    assert markers[-1].payload["item"]["event"] == "run_interrupted"
    assert markers[-2].payload["item"]["content"] == TURN_ABORTED_CONTEXT_MARKER
    from vestry.runtime.loop.context_assembly import CanonicalChatTranscriptStore

    history = (
        await CanonicalChatTranscriptStore.from_turn_control(
            control,
            "thread-fork",
            user_id="user-1",
        )
    ).history_messages()
    assert history[0]["role"] == "user"
    assert history[-1]["content"] == TURN_ABORTED_CONTEXT_MARKER
    sidecar = child_records[3]
    assert sidecar.record_kind == "sidecar"
    assert not sidecar.context_only
    assert sidecar.payload["namespace"] == "vestry"

    child_turn = await _start(
        control,
        "turn-child",
        thread_id="thread-fork",
        text="child continuation",
    )
    child_write = ChatProtocolRecordWrite(
        source_key="rollout:turn-child:emitted_event:0",
        source_sequence=1,
        record_kind="turn_started",
        payload={"turn": {"id": child_turn.id}},
    )
    appended = await control.append_protocol_records(
        user_id="user-1",
        thread_id="thread-fork",
        turn_id=child_turn.id,
        records=(child_write,),
    )
    retried = await control.append_protocol_records(
        user_id="user-1",
        thread_id="thread-fork",
        turn_id=child_turn.id,
        records=(child_write,),
    )
    assert appended[0].sequence == markers[-1].sequence + 1
    assert retried[0].sequence == appended[0].sequence
    assert (
        await control.protocol_records(
            user_id="user-1",
            thread_id="thread-fork",
            after_sequence=markers[-1].sequence,
        )
        == appended
    )

    await control.append_protocol_records(
        user_id="user-1",
        thread_id="thread-1",
        turn_id=active.id,
        records=(
            ChatProtocolRecordWrite(
                source_key="rollout:turn-active:thread_item:1",
                source_sequence=1,
                record_kind="item_delta",
                payload={"delta": "after fork"},
            ),
        ),
    )
    assert all(
        record.payload.get("delta") != "after fork"
        for record in await control.protocol_records(
            user_id="user-1", thread_id="thread-fork"
        )
    )


@pytest.mark.asyncio
async def test_fork_boundaries_and_nested_fork_use_owned_child_turns() -> None:
    control = _control()
    with pytest.raises(ChatTurnControlError) as missing_source:
        await control.fork_thread(
            user_id="user-1",
            source_thread_id="thread-missing",
            new_thread_id="thread-invalid-source",
            metadata={"model": "glm-5.2"},
            last_turn_id=None,
            before_turn_id=None,
        )
    assert missing_source.value.code == "THREAD_NOT_FOUND"
    assert str(missing_source.value) == (
        "no rollout found for thread id thread-missing"
    )

    completed = await _start(control, "turn-completed")
    await control.commit_terminal(
        user_id="user-1",
        thread_id="thread-1",
        turn_id=completed.id,
        items=(),
        terminal=_completed(completed.id),
    )
    active = await _start(control, "turn-active")

    with pytest.raises(ChatTurnControlError) as invalid_last:
        await control.fork_thread(
            user_id="user-1",
            source_thread_id="thread-1",
            new_thread_id="thread-invalid",
            metadata={"model": "glm-5.2"},
            last_turn_id=active.id,
            before_turn_id=None,
        )
    assert invalid_last.value.code == "ACTIVE_TURN"
    assert str(invalid_last.value) == (
        "lastTurnId 'turn-active' identifies an in-progress turn"
    )

    before = await control.fork_thread(
        user_id="user-1",
        source_thread_id="thread-1",
        new_thread_id="thread-before",
        metadata={"model": "glm-5.2"},
        last_turn_id=None,
        before_turn_id=active.id,
    )
    assert before.turn_ids == (completed.id,)

    frozen = await control.fork_thread(
        user_id="user-1",
        source_thread_id="thread-1",
        new_thread_id="thread-frozen",
        metadata={"model": "glm-5.2", "provider": "glm"},
        last_turn_id=None,
        before_turn_id=None,
    )
    child_metadata = await control.thread_metadata(
        user_id="user-1", thread_id="thread-frozen"
    )
    assert child_metadata is not None
    nested = await control.fork_thread(
        user_id="user-1",
        source_thread_id="thread-frozen",
        new_thread_id="thread-nested",
        metadata=child_metadata,
        last_turn_id=active.id,
        before_turn_id=None,
    )
    assert nested.session_id == "thread-nested"
    assert nested.forked_from_id == "thread-frozen"
    assert nested.metadata == frozen.metadata
    assert nested.turn_ids == frozen.turn_ids
    assert all(turn.thread_id == "thread-nested" for turn in nested.turns)


@pytest.mark.asyncio
async def test_failed_turn_records_pending_input_in_thread_history() -> (
    None
):
    control = _control()
    turn = await _start(control, "turn-failed", client_id="message-start")
    await control.steer(
        user_id="user-1",
        thread_id="thread-1",
        expected_turn_id=turn.id,
        client_user_message_id="message-pending",
        input_items=({"type": "text", "text": "pending"},),
    )
    await control.commit_terminal(
        user_id="user-1",
        thread_id="thread-1",
        turn_id=turn.id,
        items=(),
        terminal=RunFailedEvent(
            run_id=turn.id,
            sequence=1,
            error=RunError(code="FAILED", message="failed"),
        ),
    )

    assert await control.thread_turn_ids(user_id="user-1", thread_id="thread-1") == (
        turn.id,
    )
    stored_states = [
        item.state for item in control._inputs[("user-1", "thread-1", turn.id)]
    ]
    assert stored_states == [
        "committed",
        "committed",
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize("boundary", ["before", "last", "all"])
async def test_fork_prepares_only_committed_inputs_in_selected_snapshot(boundary):
    control = _control()
    first = await _start(control, "first", text="early attachment")
    await control.commit_terminal(
        user_id="user-1",
        thread_id="thread-1",
        turn_id=first.id,
        items=(),
        terminal=_completed(first.id),
    )
    await _start(control, "second", text="later attachment")
    await control.steer(
        user_id="user-1",
        thread_id="thread-1",
        expected_turn_id="second",
        client_user_message_id="pending",
        input_items=({"type": "text", "text": "uncommitted attachment"},),
    )
    prepared = []

    async def prepare(inputs):
        prepared.extend(inputs)

    await control.fork_thread(
        user_id="user-1",
        source_thread_id="thread-1",
        new_thread_id="fork",
        metadata={},
        last_turn_id="first" if boundary == "last" else None,
        before_turn_id="second" if boundary == "before" else None,
        prepare_inputs=prepare,
    )
    expected = ["early attachment"]
    if boundary == "all":
        expected.append("later attachment")
    assert [item["text"] for item in prepared] == expected
    prepared.clear()
    await control.fork_thread(
        user_id="user-1",
        source_thread_id="fork",
        new_thread_id="nested",
        metadata={},
        last_turn_id=None,
        before_turn_id=None,
        prepare_inputs=prepare,
    )
    assert [item["text"] for item in prepared] == expected


@pytest.mark.asyncio
async def test_interrupt_latch_wins_before_final_publication():
    from unittest.mock import AsyncMock

    control = _control()
    await _start(control, "turn-1")
    await control.request_interrupt(
        user_id="user-1", thread_id="thread-1", turn_id="turn-1"
    )
    control.event_store.commit_terminal = AsyncMock()
    with pytest.raises(ChatTurnControlError) as interrupted:
        await control.commit_terminal(
            user_id="user-1",
            thread_id="thread-1",
            turn_id="turn-1",
            items=(),
            terminal=_completed("turn-1"),
        )
    assert interrupted.value.code == "TURN_INTERRUPTED"
    control.event_store.commit_terminal.assert_not_awaited()


@pytest.mark.asyncio
async def test_completed_seal_wins_before_late_interrupt():
    control = _control()
    await _start(control, "turn-1")
    await control.commit_terminal(
        user_id="user-1",
        thread_id="thread-1",
        turn_id="turn-1",
        items=(),
        terminal=_completed("turn-1"),
    )
    assert (
        await control.request_interrupt(
            user_id="user-1", thread_id="thread-1", turn_id="turn-1"
        )
        is None
    )
