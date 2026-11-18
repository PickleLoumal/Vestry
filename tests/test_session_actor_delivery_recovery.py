"""Committed publication must reach resident subscribers in durable order."""

import asyncio
from unittest.mock import AsyncMock

import pytest

from tests.test_session_actor_rollout_items import (
    _admit_control_turn,
    _FakeCoordinator,
    _FakeStore,
    _final_response_identity,
    _run_output,
)
from vestry.runtime.contracts import (
    AnswerDocumentEvent,
    AssistantMessageStartedEvent,
    RunCompletedEvent,
    RunStartedEvent,
    WorkActivityEvent,
)
from vestry.runtime.session_actor import SessionActor


def drain(subscriber):
    messages = []
    while not subscriber.queue.empty():
        messages.append(subscriber.queue.get_nowait())
    return messages


async def actor_case(monkeypatch):
    store = _FakeStore()
    actor = SessionActor(
        "delivery-session",
        owner_user_id="dev-token",
        coordinator=_FakeCoordinator(),
        event_store=store,
    )
    monkeypatch.setattr(actor, "_schedule_continuation_recovery", lambda _delay: None)
    await _admit_control_turn(actor, run_id="delivery-run", query="Offline")
    subscriber = actor.attach(actor="dev-token")
    started = RunStartedEvent(
        run_id="delivery-run", sequence=0, input="Offline", thread_id=actor.session_id
    )
    await actor._enqueue_event(started)
    drain(subscriber)
    return actor, store, subscriber, started


@pytest.mark.asyncio
@pytest.mark.parametrize("fault", ["document", "terminal", "lost_ack"])
@pytest.mark.parametrize("provider_started", [False, True])
async def test_committed_final_recovers_partial_projection_and_lost_ack(
    monkeypatch,
    fault,
    provider_started,
):
    actor, store, subscriber, started = await actor_case(monkeypatch)
    observed = []

    async def listener(record):
        observed.append(record.global_seq)

    actor._event_listener = listener
    output = _run_output(
        "Verified offline", run_id=started.run_id, session_id=actor.session_id
    )
    identity = _final_response_identity(started.run_id)
    if provider_started:
        await actor._enqueue_event(
            AssistantMessageStartedEvent(
                run_id=started.run_id,
                sequence=1,
                item_id=str(identity["item_id"]),
                phase="final_answer",
                output_index=0,
            )
        )
        await actor._flush(started.run_id)
        initial = drain(subscriber)
        assert [message["data"]["method"] for message in initial] == ["item/started"]
        observed.clear()
    document = AnswerDocumentEvent(
        run_id=started.run_id,
        sequence=2 if provider_started else 1,
        document=output.document,
        attribution=output.attribution,
        final_response_identity=identity,
    )
    completed = RunCompletedEvent(
        run_id=started.run_id,
        sequence=3 if provider_started else 2,
        output=output,
        final_response_identity=identity,
    )
    original = actor._chat_protocol.project
    failed = False

    async def project(record, **kwargs):
        nonlocal failed
        target = "answer_document" if fault == "document" else "run_completed"
        if record.event.get("event") == target and not failed:
            failed = True
            if fault == "lost_ack":
                await original(record, **kwargs)
            raise TimeoutError("projection fault")
        return await original(record, **kwargs)

    monkeypatch.setattr(actor._chat_protocol, "project", project)
    try:
        with pytest.raises(TimeoutError, match="projection fault"):
            await actor._commit_terminal(
                run_id=started.run_id,
                query="Offline",
                events=[started, document, completed],
                terminal=completed,
            )
        assert not drain(subscriber)
        retained = list(actor._pending_delivery)
        assert len(retained) == 2
        await actor._reconcile_running_turns()
        wire = drain(subscriber)
        assert [message["data"]["method"] for message in wire] == [
            *([] if provider_started else ["item/started"]),
            "item/completed",
            "vestry/answer/document",
            "turn/completed",
        ]
        assert [message["seq"] for message in wire] == sorted(
            {message["seq"] for message in wire}
        )
        assert store.response_items[-1]["phase"] == "final_answer"
        assert len(observed) == len(set(observed)) == 2
        assert not actor._pending_delivery
        # Explicit duplicate caller input and empty reconciliations cannot emit
        # duplicate notifications, observer callbacks, or waiter resolutions.
        await actor._deliver_records(retained)
        for _ in range(3):
            await actor._reconcile_running_turns()
        assert not drain(subscriber)
        assert len(observed) == 2
    finally:
        await actor.close()


@pytest.mark.asyncio
async def test_later_delivery_cannot_overtake_failed_batch_or_unprojected_middle(
    monkeypatch,
):
    actor, store, subscriber, started = await actor_case(monkeypatch)
    original = actor._chat_protocol.project
    remaining_faults = 2

    async def project(record, **kwargs):
        nonlocal remaining_faults
        if record.event.get("item_id") == "a" and remaining_faults:
            remaining_faults -= 1
            raise TimeoutError("A blocked")
        return await original(record, **kwargs)

    monkeypatch.setattr(actor._chat_protocol, "project", project)

    async def append(label, sequence):
        return await store.append_batch(
            run_id=started.run_id,
            session_id=actor.session_id,
            user_id="dev-token",
            events=[
                WorkActivityEvent(
                    run_id=started.run_id,
                    sequence=sequence,
                    item_id=label,
                    activity_key="checking_evidence",
                    status="started",
                )
            ],
        )

    try:
        first = await append("a", 1)
        with pytest.raises(TimeoutError):
            await actor._deliver_records(first)
        middle = await append("b", 2)
        with pytest.raises(TimeoutError):
            await actor._deliver_records(middle)
        latest = await append("c", 3)
        await actor._deliver_records(latest)
        wire = drain(subscriber)
        assert [message["data"]["params"]["item_id"] for message in wire] == [
            "a",
            "b",
            "c",
        ]
        assert [message["seq"] for message in wire] == sorted(
            {message["seq"] for message in wire}
        )
        await actor._deliver_records(first + middle + latest)
        assert not drain(subscriber)
    finally:
        await actor.close()


@pytest.mark.asyncio
async def test_restart_projects_unprojected_sources_before_bootstrap(monkeypatch):
    actor, store, _subscriber, started = await actor_case(monkeypatch)
    record = WorkActivityEvent(
        run_id=started.run_id,
        sequence=1,
        item_id="restart-work",
        activity_key="checking_evidence",
        status="started",
    )
    await store.append_batch(
        run_id=started.run_id,
        session_id=actor.session_id,
        user_id="dev-token",
        events=[record],
    )
    control = actor._turn_control
    await actor.close()
    restarted = SessionActor(
        actor.session_id,
        owner_user_id="dev-token",
        coordinator=_FakeCoordinator(),
        event_store=store,
        turn_control=control,
    )
    try:
        await restarted.ensure_started()
        attached = restarted.attach(actor="dev-token")
        assert not drain(attached)
        history = await restarted.fetch_replay()
        assert any(
            r.payload.get("params", {}).get("item_id") == "restart-work"
            for r in history
        )
        assert not restarted._pending_delivery
    finally:
        await restarted.close()


@pytest.mark.asyncio
async def test_delivery_fast_path_has_no_recovery_read_and_observer_can_reenter(
    monkeypatch,
):
    actor, _store, subscriber, started = await actor_case(monkeypatch)
    query = AsyncMock(wraps=actor._turn_control.unprojected_events)
    monkeypatch.setattr(type(actor._turn_control), "unprojected_events", query)
    callbacks = []

    async def listener(record):
        callbacks.append(record.global_seq)
        await actor._deliver_records([record])
        raise RuntimeError("optional observer failure")

    actor._event_listener = listener
    try:
        await actor._enqueue_event(
            WorkActivityEvent(
                run_id=started.run_id,
                sequence=1,
                item_id="work",
                activity_key="checking_evidence",
                status="started",
            )
        )
        assert len(drain(subscriber)) == 1
        assert len(callbacks) == 1
        query.assert_not_awaited()
        assert not actor._pending_delivery
    finally:
        await actor.close()


@pytest.mark.asyncio
async def test_cancelled_lock_waiter_retains_committed_batch_in_delivery_order(
    monkeypatch,
):
    actor, store, subscriber, started = await actor_case(monkeypatch)
    entered = asyncio.Event()
    release = asyncio.Event()
    original = actor._chat_protocol.project

    async def project(record, **kwargs):
        if record.event.get("item_id") == "a":
            entered.set()
            await release.wait()
        return await original(record, **kwargs)

    monkeypatch.setattr(actor._chat_protocol, "project", project)

    async def append(label, sequence):
        return await store.append_batch(
            run_id=started.run_id,
            session_id=actor.session_id,
            user_id="dev-token",
            events=[
                WorkActivityEvent(
                    run_id=started.run_id,
                    sequence=sequence,
                    item_id=label,
                    activity_key="checking_evidence",
                    status="started",
                )
            ],
        )

    try:
        first = await append("a", 1)
        first_task = asyncio.create_task(actor._deliver_records(first))
        await entered.wait()
        middle = await append("b", 2)
        middle_task = asyncio.create_task(actor._deliver_records(middle))
        await asyncio.sleep(0)
        middle_task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await middle_task
        assert {record.global_seq for record in actor._pending_delivery} == {
            first[0].global_seq,
            middle[0].global_seq,
        }
        release.set()
        await first_task
        assert actor._pending_delivery == middle
        latest = await append("c", 3)
        await actor._deliver_records(latest)
        wire = drain(subscriber)
        assert [message["data"]["params"]["item_id"] for message in wire] == [
            "a",
            "b",
            "c",
        ]
        assert [message["seq"] for message in wire] == sorted(
            {message["seq"] for message in wire}
        )
        assert not actor._pending_delivery
    finally:
        release.set()
        await actor.close()


@pytest.mark.asyncio
async def test_restart_retires_orphaned_turn_with_an_unprojectable_durable_source(
    monkeypatch,
):
    actor, store, _, started = await actor_case(monkeypatch)
    # An already-persisted source can predate the current producer's validation.
    item = AssistantMessageStartedEvent(
        run_id=started.run_id,
        sequence=1,
        item_id="old-item",
        phase="commentary",
        output_index=0,
    ).model_copy(update={"phase": "unknown"})
    [source] = await store.append_batch(
        run_id=started.run_id,
        session_id=actor.session_id,
        user_id=actor.owner_user_id,
        events=[item],
    )
    control = actor._turn_control
    await actor.close()
    restarted = SessionActor(
        actor.session_id,
        owner_user_id=actor.owner_user_id,
        coordinator=_FakeCoordinator(),
        event_store=store,
        turn_control=control,
    )
    try:
        await restarted.ensure_started()
        await restarted._reconcile_running_turns()
        history = await restarted.fetch_replay()
        assert [r.source_sequence for r in history if r.record_kind == "error"] == [
            source.global_seq
        ]
        assert [
            r.payload["turn"]["status"]
            for r in history
            if r.record_kind == "turn_completed"
        ] == ["failed"]
        assert not restarted._pending_delivery
    finally:
        await restarted.close()
