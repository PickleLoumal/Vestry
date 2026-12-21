"""Termination reads publication/cleanup inputs without restoring execution."""

from contextlib import asynccontextmanager
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from tests.test_automation_upgrade_recovery import Reader, contract, resume, snapshots
from tests.test_chat_final_publication_postgres import case as _publication_case
from tests.test_permission_session import _pending
from tests.test_response_history_recovery_postgres import history_database as _database
from tests.test_response_history_storage_postgres import admit, checkpoint
from tests.test_session_actor_rollout_items import _FakeCoordinator, _FakeStore
from vestry.attribution.contracts import AttributionRunSnapshot
from vestry.infrastructure.runtime_store.attribution_records import snapshot_frontier
from vestry.infrastructure.runtime_store.store import RuntimeStore
from vestry.orchestrator.tool_policy import InMemoryToolPermissionStore
from vestry.orchestrator.tool_pool import ToolRegistry, compile_tool_execution_snapshot
from vestry.runtime import durable_intent
from vestry.runtime.contracts import RunInterruptedEvent
from vestry.runtime.durable_intent import (
    DurableIntentCheckpointStore,
    DurableIntentCorruption,
)
from vestry.runtime.permission_session import PermissionSession
from vestry.runtime.session_actor import SessionActor

history_database = _database
publication_case = _publication_case


def test_new_contract_hashes_once_and_restored_hashes_are_still_verified():
    original = durable_intent.stable_payload_sha256
    with patch.object(
        durable_intent, "stable_payload_sha256", wraps=original
    ) as digest:
        saved = durable_intent.IntentContractSnapshot(
            system_prompt="Exact prompt\n",
            active_user_request="Exact request\n",
            tool_snapshot_id="sha256:" + "1" * 64,
            provider="openai",
            provider_model="test",
        )
        assert digest.call_count == 2
        assert durable_intent.IntentContractSnapshot.model_validate(saved) is saved
        assert digest.call_count == 2
        payload = saved.model_dump(mode="json")
        assert durable_intent.IntentContractSnapshot.model_validate(payload) == saved
        assert digest.call_count == 4
    payload["system_prompt"] = "changed"
    with pytest.raises(ValueError, match="system prompt hash is invalid"):
        durable_intent.IntentContractSnapshot.model_validate(payload)


def test_chat_uses_the_same_resume_compatibility_as_automation():
    old, new = snapshots(Reader())
    request = replace(
        old.request, mode="chat", automation_id=None, automation_user_id=None
    )
    old = compile_tool_execution_snapshot(old.registry, request)
    new = compile_tool_execution_snapshot(new.registry, request)
    assert old.snapshot_id != new.snapshot_id
    assert old.resume_contract_id == new.resume_contract_id
    assert resume(contract(old), new).tool_snapshot_id == new.snapshot_id
    # Searchable tools remain callable through discovery even outside direct names.
    searchable = replace(
        new.tool_defs[-1],
        catalog=replace(new.tool_defs[-1].catalog, exposure="searchable"),
    )
    changed = compile_tool_execution_snapshot(
        ToolRegistry((new.tool_defs[0], searchable)), request
    )
    with pytest.raises(ValueError, match="Durable intent contract"):
        resume(contract(old), changed)


@pytest.mark.asyncio
@pytest.mark.parametrize("activity", ["none", "approval", "write", "frontier"])
async def test_updated_chat_catalog_can_only_readmit_an_unstarted_request(
    history_database, activity
):
    from vestry.orchestrator.tool_pool import ToolPoolRequest, tool_pool_request_payload
    from vestry.runtime.contracts import ExecutionMode
    from vestry.runtime.loop.context import TurnContextSnapshot
    from vestry.runtime.loop.execution import (
        AgentTurnExecutor,
        _contract_snapshot_from_resume,
        _ResumeDirective,
    )

    _, memory = history_database
    request = ToolPoolRequest(provider="openai", model="gpt-test", mode="chat")
    registry = compile_tool_execution_snapshot(snapshots(Reader())[0].registry, request)
    saved = checkpoint().model_copy(
        update={"tool_pool_request": tool_pool_request_payload(request)}
    )
    store, lease = await admit(memory, saved)
    identity = {"user_id": "owner", "session_id": "session", "run_id": "run"}
    if activity == "frontier":
        assert await store.save(saved, lease_id=lease)
    if activity == "approval":
        runtime = RuntimeStore()
        runtime._connection = memory._connection
        pending = _pending(run_id="run")
        await runtime.persist_tool_continuation(
            snapshot=PermissionSession.serialize_pending(pending),
            **identity,
            call_id=pending.call_id,
        )
    if activity == "write":
        attempt = durable_intent.DurableToolExecutionAttempt.create(
            provider_call_id="write",
            provider_turn=0,
            tool_name="vql_write",
            arguments={},
            execution_mode=ExecutionMode.EXTERNAL_WRITE,
        )
        assert await store.admit_tool_execution_attempt(
            **identity, lease_id=lease, attempt=attempt
        )
        await store.begin_tool_execution(**identity, lease_id=lease, attempt=attempt)

    current = await store.read_checkpoint(**identity)
    payload = current.resume_payload(lease_id=lease)
    turn = TurnContextSnapshot(
        **identity,
        actor="owner",
        query=saved.query,
        provider="openai",
        business_date="2026-12-15",
        intent_resume=payload,
    )
    admission = SimpleNamespace(
        tool_registry=registry,
        turn_context=turn,
        resume=_ResumeDirective.from_turn_context(turn),
    )
    executor = AgentTurnExecutor(
        tool_registry=registry, memory_service=memory, system_prompt_builder=str
    )
    allowed = await executor._can_readmit_chat(admission)
    assert allowed is (activity == "none")
    context = SimpleNamespace(
        request=SimpleNamespace(query=saved.query),
        provider=SimpleNamespace(
            name=SimpleNamespace(value="openai"), model="gpt-test"
        ),
    )

    def resume_chat():
        return _contract_snapshot_from_resume(
            context=context,
            intent_payload=payload,
            tool_snapshot_id=registry.snapshot_id,
            resume_contract_id=registry.resume_contract_id,
            unstarted_chat=allowed,
        )

    if allowed:
        assert resume_chat() is None
        context.request.query = "changed"
        admission.tool_registry = compile_tool_execution_snapshot(
            registry.registry, replace(request, unlimited=True)
        )
        assert not await executor._can_readmit_chat(admission)
    with pytest.raises(ValueError, match="Durable intent contract"):
        resume_chat()


def test_persisted_automation_contract_key_remains_readable():
    old, new = snapshots(Reader())
    payload = contract(old).model_dump(mode="json")
    payload["automation_resume_contract_id"] = payload.pop("resume_contract_id")
    saved = durable_intent.IntentContractSnapshot.model_validate(payload)
    assert resume(saved, new).tool_snapshot_id == new.snapshot_id


@pytest.mark.asyncio
async def test_terminal_retains_canonical_history_and_proof_reference(
    history_database, monkeypatch
):
    conn, memory = history_database
    proof = AttributionRunSnapshot(run_id="run", session_id="session")
    saved = checkpoint(count=3).model_copy(update={"attribution_snapshot": proof})
    store, lease = await admit(memory, saved)
    assert await store.save(saved, lease_id=lease)
    # Native recovery corruption must not prevent truthful termination.
    await conn.execute(
        "UPDATE rag_response_history_records SET payload='{}' WHERE kind='native'"
    )
    monkeypatch.setattr(
        durable_intent,
        "load_snapshot",
        AsyncMock(
            side_effect=AssertionError("terminal must retain the stored reference")
        ),
    )
    projection = await store.read_terminal_snapshot(
        user_id="owner", session_id="session", run_id="run"
    )
    assert projection.response_items == tuple(
        saved.loop_state.to_payload()["response_items"]
    )
    assert projection.attribution_frontier == snapshot_frontier(proof)
    with pytest.raises(DurableIntentCorruption):
        await store.read_checkpoint(user_id="owner", session_id="session", run_id="run")
    await conn.execute(
        "UPDATE rag_response_history_records SET payload='{}' WHERE kind='canonical'"
    )
    with pytest.raises(DurableIntentCorruption):
        await store.read_terminal_snapshot(
            user_id="owner", session_id="session", run_id="run"
        )


@pytest.mark.asyncio
async def test_approval_cleanup_projects_inputs_even_when_recovery_history_is_corrupt(
    history_database,
):
    conn, memory = history_database
    runtime = RuntimeStore()
    runtime._connection = memory._connection
    pending = _pending(run_id="run-perm-1")
    payload = PermissionSession.serialize_pending(pending)
    await runtime.persist_tool_continuation(
        snapshot=payload,
        user_id="dev-token",
        session_id=pending.session_id,
        run_id=pending.run_id,
        call_id=pending.call_id,
    )
    await conn.execute("UPDATE rag_response_history_records SET payload='{}'")
    runtime.load_tool_continuation = AsyncMock(
        side_effect=AssertionError("cleanup must not restore execution")
    )
    local = InMemoryToolPermissionStore()
    local.put(pending)
    service = PermissionSession(store=local, memory_service=runtime)
    cleanup = await service.approval_cleanup_for_run(
        user_id="dev-token", session_id=pending.session_id, run_id=pending.run_id
    )
    assert len(cleanup) == 1
    assert cleanup[0]["actor"] == pending.actor
    assert cleanup[0]["calls"][0]["arguments"] == pending.arguments
    assert cleanup[0]["calls"][0]["tool_ref"] == pending.tool_ref
    assert (
        await runtime.load_tool_approval_cleanup(
            user_id="another-owner",
            session_id=pending.session_id,
            run_id=pending.run_id,
        )
        == []
    )
    runtime.load_tool_continuation.assert_not_awaited()


@pytest.mark.asyncio
async def test_terminal_is_delivered_before_approval_cleanup():
    actor = SessionActor(
        "projection-session",
        owner_user_id="dev-token",
        coordinator=_FakeCoordinator(),
        event_store=_FakeStore(),
    )
    delivered = []
    actor._deliver_records = AsyncMock(
        side_effect=lambda records: delivered.extend(records)
    )
    actor._turn_control = SimpleNamespace(
        committed_inputs=AsyncMock(return_value=()),
        commit_terminal=AsyncMock(return_value=["terminal"]),
    )
    actor._provider_visible_query = AsyncMock(return_value="request")
    actor._persist_partial_text = AsyncMock()

    async def discard(**_kwargs):
        assert delivered == ["terminal"]

    actor._coordinator.discard_tool_approvals_for_run = discard
    await actor._commit_terminal(
        run_id="run",
        query="request",
        input_items=({"type": "text", "text": "request"},),
        events=[],
        terminal=RunInterruptedEvent(run_id="run", sequence=0),
    )


@pytest.mark.asyncio
async def test_active_postgres_fork_awaits_checkpoint_restore(publication_case):
    case = publication_case
    case.memory._parse_jsonb = RuntimeStore._parse_jsonb

    @asynccontextmanager
    async def transaction_connection(*, isolation):
        async with (
            case.pool.acquire() as conn,
            conn.transaction(isolation=isolation),
        ):
            yield conn

    case.memory._transaction_connection = transaction_connection
    async with case.pool.acquire() as conn:
        await conn.execute(
            "INSERT INTO rag_session_meta (session_id, user_id, title) "
            "VALUES ('thread', 'owner', 'Fork fixture')"
        )
    saved = checkpoint(count=2).model_copy(
        update={
            "run_id": case.run_id,
            "session_id": "thread",
            "attribution_snapshot": AttributionRunSnapshot(
                run_id=case.run_id, session_id="thread"
            ),
        }
    )
    store = DurableIntentCheckpointStore(memory=case.memory)
    assert await store.save(saved, lease_id=case.lease_id)
    fork = await case.control.fork_thread(
        user_id="owner",
        source_thread_id="thread",
        new_thread_id="forked-thread",
        metadata={},
        last_turn_id=None,
        before_turn_id=None,
    )
    assert fork.turn_ids == (case.run_id,)
    assert fork.turns[0].status.value == "interrupted"
    assert (
        await case.control.active_turn(user_id="owner", thread_id="thread") is not None
    )
