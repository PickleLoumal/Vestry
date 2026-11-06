from __future__ import annotations

import asyncio
import contextlib
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from vestry.attribution.contracts import AttributionRunSnapshot
from vestry.infrastructure.runtime_store.store import (
    RuntimeStore,
    ToolContinuationResolutionConflict,
)
from vestry.orchestrator.tool_policy import (
    InMemoryToolPermissionStore,
    PendingToolInvocation,
    PendingToolPermission,
)
from vestry.runtime import ToolPermissionRequestEvent, ToolPermissionResolvedEvent
from vestry.runtime.json_types import thaw_json_object
from vestry.runtime.loop_state import ResponsesLoopState
from vestry.runtime.permission_session import (
    DurableToolContinuationLeaseLost,
    PermissionSession,
)


def _pending(**overrides: object) -> PendingToolPermission:
    values = {
        "session_id": "sess-perm-1",
        "actor": "dev-token",
        "call_id": "call-perm-1",
        "wire_tool_name": "propose_transaction",
        "effective_tool_name": "propose_transaction",
        "tool_ref": "propose_transaction@1",
        "tool_snapshot_id": "sha256:" + "1" * 64,
        "tool_pool_request": {
            "provider": "xai",
            "model": "grok-test",
            "provider_tool_variant": None,
            "route": "vestry_loop",
            "mode": "chat",
            "enabled_tool_names": [],
            "disabled_tool_names": [],
            "allow_native_tools": True,
            "automation_id": None,
            "automation_user_id": None,
            "automation_grants": [],
        },
        "arguments": {"amount": 88.2},
        "previous_response_id": "resp-pending-1",
        "provider": "xai",
        "provider_model": "grok-test",
        "continuation_state": {
            "schema_version": 1,
            "provider": "xai_sdk",
            "messages": [{"role": "assistant", "tool_calls": ["call-perm-1"]}],
        },
        "prepared_outputs": (
            {
                "type": "function_call_output",
                "call_id": "call-before-1",
                "output": "{}",
            },
        ),
        "attribution_snapshot": AttributionRunSnapshot(
            run_id="run-perm-1",
            session_id="sess-perm-1",
        ).model_dump(mode="json"),
        "original_query": "Record this transaction.",
        "loop_state": ResponsesLoopState.create(),
    }
    values.update(overrides)
    return PendingToolPermission(**values)


def test_permission_session_preserves_pending_snapshot_wire_shape() -> None:
    pending = _pending()

    snapshot = PermissionSession.serialize_pending(pending)

    assert snapshot == {
        "session_id": "sess-perm-1",
        "actor": "dev-token",
        "call_id": "call-perm-1",
        "wire_tool_name": "propose_transaction",
        "effective_tool_name": "propose_transaction",
        "tool_ref": "propose_transaction@1",
        "tool_snapshot_id": "sha256:" + "1" * 64,
        "tool_pool_request": thaw_json_object(pending.tool_pool_request),
        "arguments": {"amount": 88.2},
        "previous_response_id": "resp-pending-1",
        "provider": "xai",
        "provider_model": "grok-test",
        "continuation_state": {
            "schema_version": 1,
            "provider": "xai_sdk",
            "messages": [{"role": "assistant", "tool_calls": ["call-perm-1"]}],
        },
        "prepared_outputs": [
            {
                "type": "function_call_output",
                "call_id": "call-before-1",
                "output": "{}",
            }
        ],
        "deferred_calls": [],
        "attribution_snapshot": {
            "schema_version": 4,
            "run_id": "run-perm-1",
            "session_id": "sess-perm-1",
            "sources": [],
            "evidence": [],
            "evidence_spans": [],
            "handles": [],
            "formulas": [],
        },
        "original_query": "Record this transaction.",
        "loop_state": ResponsesLoopState.create().to_payload(),
    }

    restored = PermissionSession.pending_from_payload(
        snapshot,
        session_id="sess-perm-1",
        call_id="call-perm-1",
        actor="dev-token",
    )

    assert restored == pending
    assert (
        PermissionSession.pending_from_payload(
            snapshot,
            session_id="sess-perm-1",
            call_id="call-other",
            actor="dev-token",
        )
        is None
    )


def test_permission_session_preserves_original_query_exactly() -> None:
    original_query = "  Record this transaction.\n"
    pending = _pending(original_query=original_query)

    snapshot = PermissionSession.serialize_pending(pending)
    restored = PermissionSession.pending_from_payload(
        snapshot,
        session_id="sess-perm-1",
        call_id="call-perm-1",
        actor="dev-token",
    )

    assert snapshot["original_query"] == original_query
    assert restored is not None
    assert restored.original_query == original_query


def test_pending_permission_rejects_a_missing_original_query() -> None:
    with pytest.raises(ValueError, match="exact original query"):
        _pending(original_query=None)


def test_pending_permission_rejects_a_missing_loop_state() -> None:
    with pytest.raises(ValueError, match="canonical loop state"):
        _pending(loop_state=None)


def test_permission_snapshot_round_trips_provider_item_identity() -> None:
    pending = _pending(
        item_id="fc-current",
        output_index=2,
        provider_turn=4,
        raw_arguments='{"amount":88.2}',
        deferred_calls=(
            PendingToolInvocation(
                index=3,
                call_id="call-next",
                wire_tool_name="read_after_approval",
                effective_tool_name="read_after_approval",
                tool_ref="read_after_approval@1",
                arguments={"scope": "ledger"},
                item_id="fc-next",
                output_index=3,
                provider_turn=4,
                raw_arguments='{"scope":"ledger"}',
            ),
        ),
    )

    snapshot = PermissionSession.serialize_pending(pending)
    restored = PermissionSession.pending_from_payload(
        snapshot,
        session_id=pending.session_id,
        call_id=pending.call_id,
        actor=pending.actor,
    )

    assert restored == pending
    assert restored is not None
    assert restored.item_id == "fc-current"
    assert restored.output_index == 2
    assert restored.provider_turn == 4
    assert restored.deferred_calls[0].item_id == "fc-next"
    assert restored.deferred_calls[0].output_index == 3
    assert restored.deferred_calls[0].provider_turn == 4


def test_permission_session_preserves_automation_resume_boundary() -> None:
    pending = _pending(
        run_id="automation-attempt:attempt-1",
        runtime_metadata={
            "automation_id": "automation-1",
            "automation_enabled_tool_names": ["dream_profile_commit"],
            "automation_grants": [
                {"tool_name": "dream_profile_commit", "resource_scope": {}}
            ],
        },
        loop_state=ResponsesLoopState.create(
            accumulated_usage={
                "input_tokens": 10,
                "cached_input_tokens": 0,
                "output_tokens": 4,
                "reasoning_tokens": 0,
            },
            executed_tool_call_count=2,
        ),
    )

    snapshot = PermissionSession.serialize_pending(pending)
    restored = PermissionSession.pending_from_payload(
        snapshot,
        session_id=pending.session_id,
        call_id=pending.call_id,
        actor=pending.actor,
    )

    assert restored == pending
    assert snapshot["run_id"] == "automation-attempt:attempt-1"
    assert snapshot["runtime_metadata"] == pending.runtime_metadata
    assert pending.loop_state is not None
    assert snapshot["loop_state"] == pending.loop_state.to_payload()


def test_permission_session_clears_resolved_pending() -> None:
    store = InMemoryToolPermissionStore()
    store.put(_pending())
    session = PermissionSession(store=store, memory_service=None)
    events = (
        ToolPermissionRequestEvent(
            run_id="run-perm-1",
            sequence=0,
            call_id="call-perm-1",
            tool_name="propose_transaction",
            arguments={"amount": 88.2},
            reason="Approval required.",
            matched_rule="ledger-write",
        ),
        ToolPermissionResolvedEvent(
            run_id="run-perm-1",
            sequence=1,
            call_id="call-perm-1",
            tool_name="propose_transaction",
            decision="allow",
            reason="Approved.",
            matched_rule="user-decision",
        ),
    )

    session.clear_resolved(events, session_id="sess-perm-1", actor="dev-token")
    with pytest.raises(KeyError):
        store.get(
            session_id="sess-perm-1",
            call_id="call-perm-1",
            actor="dev-token",
        )


@pytest.mark.asyncio
async def test_permission_session_resolve_reports_live_waiter_status() -> None:
    store = InMemoryToolPermissionStore()
    store.put(_pending())
    session = PermissionSession(store=store, memory_service=None)
    waiter = asyncio.create_task(
        store.wait_for_resolution(
            session_id="sess-perm-1",
            call_id="call-perm-1",
            actor="dev-token",
        )
    )
    await asyncio.sleep(0)

    result = await session.resolve(
        session_id="sess-perm-1",
        call_id="call-perm-1",
        actor="dev-token",
        approved=False,
        answers={"Proceed?": "No"},
    )

    assert result.to_response_payload() == {
        "status": "live_waiter_notified",
        "session_id": "sess-perm-1",
        "call_id": "call-perm-1",
    }
    resolution = await waiter
    assert resolution.approved is False
    assert resolution.answers == {"Proceed?": "No"}


@pytest.mark.asyncio
async def test_permission_resolution_is_latched_before_waiter_starts() -> None:
    store = InMemoryToolPermissionStore()
    store.put(_pending())
    session = PermissionSession(store=store, memory_service=None)

    result = await session.resolve(
        session_id="sess-perm-1",
        call_id="call-perm-1",
        actor="dev-token",
        approved=True,
        answers={"Proceed?": "Yes"},
    )
    resolution = await asyncio.wait_for(
        store.wait_for_resolution(
            session_id="sess-perm-1",
            call_id="call-perm-1",
            actor="dev-token",
        ),
        timeout=0.1,
    )

    assert result.to_response_payload()["status"] == "continuation_required"
    assert resolution.approved is True
    assert resolution.answers == {"Proceed?": "Yes"}


@pytest.mark.asyncio
async def test_permission_store_isolates_same_call_id_by_actor() -> None:
    store = InMemoryToolPermissionStore()
    store.put(_pending(actor="actor-a"))
    waiter_a = asyncio.create_task(
        store.wait_for_resolution(
            session_id="sess-perm-1",
            call_id="call-perm-1",
            actor="actor-a",
        )
    )
    await asyncio.sleep(0)

    store.put(_pending(actor="actor-b"))
    waiter_b = asyncio.create_task(
        store.wait_for_resolution(
            session_id="sess-perm-1",
            call_id="call-perm-1",
            actor="actor-b",
        )
    )
    await asyncio.sleep(0)

    assert store.get(
        session_id="sess-perm-1",
        call_id="call-perm-1",
        actor="actor-a",
    ) == _pending(actor="actor-a")
    assert store.get(
        session_id="sess-perm-1",
        call_id="call-perm-1",
        actor="actor-b",
    ) == _pending(actor="actor-b")

    assert store.resolve(
        session_id="sess-perm-1",
        call_id="call-perm-1",
        actor="actor-b",
        approved=True,
    )
    resolution_b = await waiter_b
    assert resolution_b.approved is True
    await asyncio.sleep(0)
    assert not waiter_a.done()

    waiter_a.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await waiter_a


@pytest.mark.asyncio
async def test_permission_session_rejects_pre_continuation_metadata_records() -> None:
    store = InMemoryToolPermissionStore()
    memory = SimpleNamespace(retrieve_session_history=AsyncMock(return_value=[]))
    session = PermissionSession(store=store, memory_service=memory)

    with pytest.raises(KeyError, match="call-perm-1"):
        await session.resolve(
            session_id="sess-perm-1",
            call_id="call-perm-1",
            actor="dev-token",
            approved=True,
            user_id="tenant-1",
        )

    memory.retrieve_session_history.assert_not_awaited()


@pytest.mark.asyncio
async def test_private_continuation_persists_decision_and_claims_after_restart() -> (
    None
):
    pending = _pending(run_id="run-perm-1")
    snapshot = PermissionSession.serialize_pending(pending)
    persisted_snapshot = {
        **snapshot,
        "resolution": {
            "approved": True,
            "answers": {"Account": "Checking"},
        },
    }
    first_memory = SimpleNamespace(
        persist_tool_continuation=AsyncMock(),
        resolve_tool_continuation=AsyncMock(return_value=True),
        claim_tool_continuation=AsyncMock(return_value=persisted_snapshot),
    )
    first_store = InMemoryToolPermissionStore()
    first_store.put(pending)
    first_session = PermissionSession(store=first_store, memory_service=first_memory)
    request_event = ToolPermissionRequestEvent(
        run_id="run-private-1",
        sequence=0,
        call_id=pending.call_id,
        tool_name=pending.effective_tool_name,
        arguments=pending.arguments,
    )

    await first_session.persist_pending_for_events(
        (request_event,),
        session_id=pending.session_id,
        actor=pending.actor,
        user_id="tenant-1",
    )
    resolution = await first_session.resolve(
        session_id=pending.session_id,
        call_id=pending.call_id,
        actor=pending.actor,
        user_id="tenant-1",
        approved=True,
        answers={"Account": "Checking"},
    )

    assert resolution.status == "continuation_required"
    first_memory.persist_tool_continuation.assert_awaited_once_with(
        snapshot=PermissionSession.serialize_pending(pending, include_history=False),
        response_histories={
            "canonical": pending.loop_state.response_items,
            "initial": pending.loop_state.compaction_initial_input,
            "native": (),
        },
        session_id=pending.session_id,
        call_id=pending.call_id,
        user_id="tenant-1",
        run_id=pending.run_id,
    )
    first_memory.resolve_tool_continuation.assert_awaited_once_with(
        session_id=pending.session_id,
        call_id=pending.call_id,
        user_id="tenant-1",
        approved=True,
        answers={"Account": "Checking"},
    )
    first_claim_kwargs = first_memory.claim_tool_continuation.await_args.kwargs
    assert first_claim_kwargs["session_id"] == pending.session_id
    assert first_claim_kwargs["call_id"] == pending.call_id
    assert first_claim_kwargs["user_id"] == "tenant-1"
    assert isinstance(first_claim_kwargs["lease_id"], str)

    restarted_memory = SimpleNamespace(
        claim_tool_continuation=AsyncMock(return_value=persisted_snapshot),
        complete_tool_continuation=AsyncMock(return_value=True),
    )
    restarted_store = InMemoryToolPermissionStore()
    restarted_session = PermissionSession(
        store=restarted_store,
        memory_service=restarted_memory,
    )
    restored = await restarted_session.get_or_restore_pending(
        session_id=pending.session_id,
        call_id=pending.call_id,
        actor=pending.actor,
        user_id="tenant-1",
    )

    assert restored == pending
    claimed = restarted_session.claimed_resolution(
        session_id=pending.session_id,
        call_id=pending.call_id,
        actor=pending.actor,
    )
    assert claimed is not None
    assert claimed.approved is True
    assert claimed.answers == {"Account": "Checking"}

    await restarted_session.complete_pending(
        session_id=pending.session_id,
        call_id=pending.call_id,
        actor=pending.actor,
        user_id="tenant-1",
    )
    completed_kwargs = restarted_memory.complete_tool_continuation.await_args.kwargs
    assert completed_kwargs["session_id"] == pending.session_id
    assert completed_kwargs["call_id"] == pending.call_id
    assert completed_kwargs["user_id"] == "tenant-1"
    assert isinstance(completed_kwargs["lease_id"], str)


@pytest.mark.asyncio
async def test_memory_continuation_resolution_is_first_write_wins() -> None:
    pending = _pending()
    state: dict[str, object] = {
        "status": "pending",
        "snapshot": PermissionSession.serialize_pending(pending),
        "decision_id": None,
    }
    queries: list[str] = []
    transaction_lock = asyncio.Lock()

    class Connection:
        def transaction(self):
            @contextlib.asynccontextmanager
            async def transaction_context():
                async with transaction_lock:
                    # Let a second resolution reach the same transactional
                    # boundary so this exercises winner/loser behavior.
                    await asyncio.sleep(0)
                    yield

            return transaction_context()

        async def fetchrow(self, query: str, *args: object):
            queries.append(query)
            normalized = " ".join(query.split())
            if normalized.startswith("UPDATE rag_tool_continuations"):
                if state["status"] != "pending":
                    return None
                assert "AND status = 'pending'" in normalized
                assert "status IN ('pending', 'resolved')" not in normalized
                snapshot = dict(state["snapshot"])
                snapshot["resolution"] = json.loads(str(args[3]))
                state.update(
                    status="resolved",
                    snapshot=snapshot,
                    decision_id=args[4],
                )
                return dict(state)
            if normalized.startswith("SELECT status, snapshot, decision_id"):
                return dict(state)
            raise AssertionError(f"Unexpected query: {normalized}")

    memory = RuntimeStore()

    @contextlib.asynccontextmanager
    async def connection():
        yield Connection()

    memory._connection = connection  # type: ignore[method-assign]

    results = await asyncio.gather(
        memory.resolve_tool_continuation(
            session_id=pending.session_id,
            call_id=pending.call_id,
            user_id="tenant-1",
            approved=True,
            answers={"b": "2", "a": "1"},
        ),
        memory.resolve_tool_continuation(
            session_id=pending.session_id,
            call_id=pending.call_id,
            user_id="tenant-1",
            approved=False,
            answers={"a": "1", "b": "2"},
        ),
        return_exceptions=True,
    )
    assert sum(result is True for result in results) == 1
    assert (
        sum(
            isinstance(result, ToolContinuationResolutionConflict) for result in results
        )
        == 1
    )
    first_resolution = dict(state["snapshot"])["resolution"]
    assert isinstance(first_resolution, dict)
    winning_approval = bool(first_resolution["approved"])

    # JSON object ordering differences are the same decision and retry safely.
    assert await memory.resolve_tool_continuation(
        session_id=pending.session_id,
        call_id=pending.call_id,
        user_id="tenant-1",
        approved=winning_approval,
        answers={"a": "1", "b": "2"},
    )
    assert dict(state["snapshot"])["resolution"] == first_resolution

    with pytest.raises(ToolContinuationResolutionConflict):
        await memory.resolve_tool_continuation(
            session_id=pending.session_id,
            call_id=pending.call_id,
            user_id="tenant-1",
            approved=not winning_approval,
            answers={"a": "1", "b": "2"},
        )
    assert dict(state["snapshot"])["resolution"] == first_resolution
    assert len([query for query in queries if "UPDATE" in query]) == 4


@pytest.mark.asyncio
async def test_memory_lists_only_database_clock_recoverable_continuations() -> None:
    seen_query = ""

    class Connection:
        async def fetch(self, query: str, *args: object):
            nonlocal seen_query
            seen_query = " ".join(query.split())
            assert args == ("tenant-1", "session-1")
            return [
                {
                    "call_id": "call-resolved",
                    "run_id": "run-1",
                    "status": "resolved",
                    "recoverable": True,
                    "retry_after_seconds": None,
                },
                {
                    "call_id": "call-live-lease",
                    "run_id": "run-1",
                    "status": "claimed",
                    "recoverable": False,
                    "retry_after_seconds": 42.5,
                },
            ]

    memory = RuntimeStore()

    @contextlib.asynccontextmanager
    async def connection():
        yield Connection()

    memory._connection = connection  # type: ignore[method-assign]

    states = await memory.list_tool_continuation_states(
        session_id="session-1",
        user_id="tenant-1",
    )

    assert states == [
        {
            "call_id": "call-resolved",
            "run_id": "run-1",
            "status": "resolved",
            "recoverable": True,
            "retry_after_seconds": None,
        },
        {
            "call_id": "call-live-lease",
            "run_id": "run-1",
            "status": "claimed",
            "recoverable": False,
            "retry_after_seconds": 42.5,
        },
    ]
    assert "lease_expires_at <= NOW()" in seen_query
    assert "EXTRACT(EPOCH FROM lease_expires_at - NOW())" in seen_query
    assert "status IN ('pending', 'resolved', 'claimed')" in seen_query


@pytest.mark.asyncio
async def test_permission_session_claims_before_notifying_warm_waiter() -> None:
    pending = _pending()
    snapshot = {
        **PermissionSession.serialize_pending(pending),
        "resolution": {"approved": True, "answers": None},
    }
    order: list[str] = []

    async def resolve_durable(**_kwargs: object) -> bool:
        order.append("resolved")
        return True

    async def claim_durable(**_kwargs: object) -> dict[str, object]:
        order.append("claimed")
        return snapshot

    memory = SimpleNamespace(
        resolve_tool_continuation=resolve_durable,
        claim_tool_continuation=claim_durable,
    )
    store = InMemoryToolPermissionStore()
    store.put(pending)
    session = PermissionSession(store=store, memory_service=memory)
    waiter = asyncio.create_task(
        store.wait_for_resolution(
            session_id=pending.session_id,
            call_id=pending.call_id,
            actor=pending.actor,
        )
    )
    await asyncio.sleep(0)

    result = await session.resolve(
        session_id=pending.session_id,
        call_id=pending.call_id,
        actor=pending.actor,
        user_id="tenant-1",
        approved=True,
    )

    assert order == ["resolved", "claimed"]
    assert result.status == "live_waiter_notified"
    assert (await waiter).approved is True


@pytest.mark.asyncio
async def test_permission_session_losing_claim_never_notifies_warm_waiter() -> None:
    pending = _pending()
    memory = SimpleNamespace(
        resolve_tool_continuation=AsyncMock(return_value=True),
        claim_tool_continuation=AsyncMock(return_value=None),
    )
    store = InMemoryToolPermissionStore()
    store.put(pending)
    session = PermissionSession(store=store, memory_service=memory)
    waiter = asyncio.create_task(
        store.wait_for_resolution(
            session_id=pending.session_id,
            call_id=pending.call_id,
            actor=pending.actor,
        )
    )
    await asyncio.sleep(0)

    result = await session.resolve(
        session_id=pending.session_id,
        call_id=pending.call_id,
        actor=pending.actor,
        user_id="tenant-1",
        approved=True,
    )

    assert result.status == "continuation_already_claimed"
    assert not waiter.done()
    waiter.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await waiter


@pytest.mark.asyncio
async def test_permission_session_does_not_dispatch_same_local_claim_twice() -> None:
    pending = _pending()
    snapshot = {
        **PermissionSession.serialize_pending(pending),
        "resolution": {"approved": True, "answers": None},
    }
    memory = SimpleNamespace(
        resolve_tool_continuation=AsyncMock(return_value=True),
        claim_tool_continuation=AsyncMock(return_value=snapshot),
    )
    store = InMemoryToolPermissionStore()
    store.put(pending)
    session = PermissionSession(store=store, memory_service=memory)

    first = await session.resolve(
        session_id=pending.session_id,
        call_id=pending.call_id,
        actor=pending.actor,
        user_id="tenant-1",
        approved=True,
    )
    second = await session.resolve(
        session_id=pending.session_id,
        call_id=pending.call_id,
        actor=pending.actor,
        user_id="tenant-1",
        approved=True,
    )

    assert first.status == "continuation_required"
    assert second.status == "continuation_already_claimed"
    resolution = await asyncio.wait_for(
        store.wait_for_resolution(
            session_id=pending.session_id,
            call_id=pending.call_id,
            actor=pending.actor,
        ),
        timeout=0.1,
    )
    assert resolution.approved is True


@pytest.mark.asyncio
async def test_warm_permission_claim_reuses_the_active_intent_lease() -> None:
    intent_lease_id = str(uuid4())
    pending = _pending(
        run_id="run-perm-1",
        runtime_metadata={"intent_lease_id": intent_lease_id},
    )
    snapshot = {
        **PermissionSession.serialize_pending(pending),
        "resolution": {"approved": True, "answers": None},
    }
    memory = SimpleNamespace(
        resolve_tool_continuation=AsyncMock(return_value=True),
        claim_tool_continuation=AsyncMock(return_value=snapshot),
    )
    store = InMemoryToolPermissionStore()
    store.put(pending)
    session = PermissionSession(store=store, memory_service=memory)

    result = await session.resolve(
        session_id=pending.session_id,
        call_id=pending.call_id,
        actor=pending.actor,
        user_id="tenant-1",
        approved=True,
    )

    assert result.status == "continuation_required"
    assert memory.claim_tool_continuation.await_args.kwargs["lease_id"] == (
        intent_lease_id
    )
    assert (
        session.claimed_lease_id(
            session_id=pending.session_id,
            call_id=pending.call_id,
            actor=pending.actor,
        )
        == intent_lease_id
    )


@pytest.mark.asyncio
async def test_cumulative_permission_events_complete_each_claim_once() -> None:
    memory = SimpleNamespace(
        complete_tool_continuation=AsyncMock(return_value=True),
    )
    session = PermissionSession(
        store=InMemoryToolPermissionStore(),
        memory_service=memory,
    )
    first = _pending(call_id="call-first")
    second = _pending(call_id="call-second")
    session._claims[
        session._key(
            session_id=first.session_id,
            call_id=first.call_id,
            actor=first.actor,
        )
    ] = str(uuid4())
    session._claims[
        session._key(
            session_id=second.session_id,
            call_id=second.call_id,
            actor=second.actor,
        )
    ] = str(uuid4())

    first_request = ToolPermissionRequestEvent(
        run_id="run-perm-1",
        sequence=0,
        call_id=first.call_id,
        tool_name=first.effective_tool_name,
        arguments=dict(first.arguments),
    )
    first_resolved = ToolPermissionResolvedEvent(
        run_id="run-perm-1",
        sequence=1,
        call_id=first.call_id,
        tool_name=first.effective_tool_name,
        decision="allow",
    )
    second_request = ToolPermissionRequestEvent(
        run_id="run-perm-1",
        sequence=2,
        call_id=second.call_id,
        tool_name=second.effective_tool_name,
        arguments=dict(second.arguments),
    )
    second_resolved = ToolPermissionResolvedEvent(
        run_id="run-perm-1",
        sequence=3,
        call_id=second.call_id,
        tool_name=second.effective_tool_name,
        decision="allow",
    )

    await session.complete_resolved_for_events(
        (first_request, first_resolved, second_request),
        session_id=first.session_id,
        actor=first.actor,
        user_id="tenant-1",
    )
    await session.complete_resolved_for_events(
        (first_request, first_resolved, second_request, second_resolved),
        session_id=first.session_id,
        actor=first.actor,
        user_id="tenant-1",
    )

    assert [
        call.kwargs["call_id"]
        for call in memory.complete_tool_continuation.await_args_list
    ] == ["call-first", "call-second"]


@pytest.mark.asyncio
async def test_failed_durable_completion_retains_the_claim_for_fenced_retry() -> None:
    pending = _pending(run_id="run-perm-1")
    snapshot = {
        **PermissionSession.serialize_pending(pending),
        "resolution": {"approved": True, "answers": None},
    }
    memory = SimpleNamespace(
        claim_tool_continuation=AsyncMock(return_value=snapshot),
        complete_tool_continuation=AsyncMock(side_effect=[False, True]),
    )
    session = PermissionSession(
        store=InMemoryToolPermissionStore(),
        memory_service=memory,
    )
    claim = await session.claim_for_execution(
        session_id=pending.session_id,
        call_id=pending.call_id,
        actor=pending.actor,
        user_id="tenant-1",
    )
    assert claim is not None

    with pytest.raises(DurableToolContinuationLeaseLost):
        await session.complete_pending(
            session_id=pending.session_id,
            call_id=pending.call_id,
            actor=pending.actor,
            user_id="tenant-1",
        )

    assert (
        session.claimed_lease_id(
            session_id=pending.session_id,
            call_id=pending.call_id,
            actor=pending.actor,
        )
        == claim.lease_id
    )
    await session.complete_pending(
        session_id=pending.session_id,
        call_id=pending.call_id,
        actor=pending.actor,
        user_id="tenant-1",
    )
    first_lease = memory.complete_tool_continuation.await_args_list[0].kwargs[
        "lease_id"
    ]
    second_lease = memory.complete_tool_continuation.await_args_list[1].kwargs[
        "lease_id"
    ]
    assert first_lease == second_lease == claim.lease_id


@pytest.mark.asyncio
async def test_claim_failure_propagates_and_discards_local_lease() -> None:
    pending = _pending(run_id="run-perm-1")
    snapshot = {
        **PermissionSession.serialize_pending(pending),
        "resolution": {"approved": True, "answers": None},
    }
    memory = SimpleNamespace(
        claim_tool_continuation=AsyncMock(
            side_effect=[ConnectionError("database unavailable"), snapshot]
        ),
    )
    session = PermissionSession(
        store=InMemoryToolPermissionStore(),
        memory_service=memory,
    )

    with pytest.raises(ConnectionError, match="database unavailable"):
        await session.claim_for_execution(
            session_id=pending.session_id,
            call_id=pending.call_id,
            actor=pending.actor,
            user_id="tenant-1",
        )

    claim = await session.claim_for_execution(
        session_id=pending.session_id,
        call_id=pending.call_id,
        actor=pending.actor,
        user_id="tenant-1",
    )
    assert claim is not None
    first_lease = memory.claim_tool_continuation.await_args_list[0].kwargs["lease_id"]
    second_lease = memory.claim_tool_continuation.await_args_list[1].kwargs["lease_id"]
    assert first_lease != second_lease == claim.lease_id
