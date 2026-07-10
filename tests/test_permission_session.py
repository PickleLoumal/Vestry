from __future__ import annotations

import asyncio
import contextlib
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from vestry.orchestrator.tool_policy import (
    InMemoryToolPermissionStore,
    PendingToolPermission,
)
from vestry.runtime import ToolPermissionRequestEvent, ToolPermissionResolvedEvent
from vestry.runtime.permission_session import PermissionSession


def _pending(**overrides: object) -> PendingToolPermission:
    values = {
        "session_id": "sess-perm-1",
        "actor": "dev-token",
        "call_id": "call-perm-1",
        "tool_name": "propose_transaction",
        "arguments": {"amount": 88.2},
        "previous_response_id": "resp-pending-1",
        "provider": "xai",
        "provider_model": "grok-test",
        "prepared_outputs": (
            {
                "type": "function_call_output",
                "call_id": "call-before-1",
                "output": "{}",
            },
        ),
        "collected_facts": ({"id": "q_001", "label": "Net Worth"},),
        "original_query": "Record this transaction.",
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
        "tool_name": "propose_transaction",
        "arguments": {"amount": 88.2},
        "previous_response_id": "resp-pending-1",
        "provider": "xai",
        "provider_model": "grok-test",
        "prepared_outputs": [
            {
                "type": "function_call_output",
                "call_id": "call-before-1",
                "output": "{}",
            }
        ],
        "collected_facts": [{"id": "q_001", "label": "Net Worth"}],
        "original_query": "Record this transaction.",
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


def test_permission_session_preserves_automation_resume_boundary() -> None:
    pending = _pending(
        run_id="automation-attempt:attempt-1",
        runtime_metadata={
            "automation_id": "automation-1",
            "automation_enabled_tool_names": ["memory_dream_consolidate"],
            "automation_grants": [
                {"tool_name": "memory_dream_consolidate", "resource_scope": {}}
            ],
        },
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


def test_permission_session_snapshots_and_clears_resolved_pending() -> None:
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

    snapshots = session.pending_snapshots_for_events(
        events,
        session_id="sess-perm-1",
        actor="dev-token",
    )

    assert snapshots == [PermissionSession.serialize_pending(_pending())]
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
async def test_permission_session_resolve_restores_detached_pending() -> None:
    store = InMemoryToolPermissionStore()
    snapshot = PermissionSession.serialize_pending(_pending())
    memory = SimpleNamespace(
        retrieve_session_history=AsyncMock(
            return_value=[
                SimpleNamespace(
                    interaction_metadata={"pending_tool_permissions": [snapshot]}
                )
            ]
        )
    )
    session = PermissionSession(store=store, memory_service=memory)

    result = await session.resolve(
        session_id="sess-perm-1",
        call_id="call-perm-1",
        actor="dev-token",
        approved=True,
        user_id="tenant-1",
    )

    assert result.to_response_payload() == {
        "status": "continuation_required",
        "session_id": "sess-perm-1",
        "call_id": "call-perm-1",
    }
    memory.retrieve_session_history.assert_awaited_once_with(
        session_id="sess-perm-1",
        limit=25,
        user_id="tenant-1",
    )
    assert (
        store.get(
            session_id="sess-perm-1",
            call_id="call-perm-1",
            actor="dev-token",
        )
        == _pending()
    )
