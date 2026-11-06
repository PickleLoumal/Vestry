"""Cold recovery accepts one saved frontier without repeating physical writes.

All PostgreSQL work uses a disposable schema; no product rows are read.
"""

import asyncio
import json
import os
from contextlib import asynccontextmanager
from types import SimpleNamespace
from uuid import uuid4

import asyncpg
import pytest

from tests.test_model_tool_loop import (
    _FakeResponsesClient,
    _runtime_tool_handler,
    _tool_snapshot,
)
from vestry.infrastructure.clients.responses_types import (
    ResponseAssistantMessageDone,
    ResponseCompleted,
    ResponseToolCall,
)
from vestry.infrastructure.runtime_store.store import RuntimeStore
from vestry.orchestrator.tool_contract import (
    ExecutionMode,
    ResourceClaim,
    ToolCatalogSpec,
    ToolDef,
    ToolPermissionSpec,
    ToolRuntimeSpec,
)
from vestry.orchestrator.tool_pool import tool_pool_request_payload
from vestry.runtime.durable_intent import (
    DurableIntentCheckpointStore,
    IntentContractSnapshot,
    IntentFrontierCheckpoint,
)
from vestry.runtime.loop.model_loop import ModelToolLoop, RuntimeCompleted
from vestry.runtime.transcript_items import provider_input_from_response_items


@pytest.fixture
async def history_database():
    dsn = os.getenv("VESTRY_TEST_RAG_POSTGRES_DSN")
    if not dsn:
        pytest.skip("Set VESTRY_TEST_RAG_POSTGRES_DSN for response-history acceptance")
    conn = await asyncpg.connect(dsn)
    schema = "response_recovery_" + uuid4().hex
    await conn.execute(f'CREATE SCHEMA "{schema}"')
    try:
        await conn.execute(f'SET search_path TO "{schema}", public')
        await RuntimeStore()._create_table_if_needed(conn)

        @asynccontextmanager
        async def connection():
            yield conn

        memory = SimpleNamespace(
            _connection=connection,
            _parse_jsonb=lambda value: json.loads(value)
            if isinstance(value, str)
            else value,
        )
        yield conn, memory
    finally:
        await conn.execute(f'DROP SCHEMA "{schema}" CASCADE')
        await conn.close()


@pytest.mark.asyncio
async def test_cancel_after_saved_write_frontier_cold_resume_never_executes_write_again(
    history_database,
):
    conn, memory = history_database
    owner, session, run = "owner", "session", "run"
    lease = str(uuid4())
    physical_calls = []
    waiting_for_second_response = asyncio.Event()
    saved = []

    @_runtime_tool_handler
    async def write(arguments):
        physical_calls.append(arguments)
        return {"summary": "write accepted", "receipt_id": "receipt-once"}

    definition = ToolDef(
        name="write_once",
        input_schema={"type": "object", "properties": {}},
        handler=write,
        description_builder="Controlled external write fixture",
        catalog=ToolCatalogSpec(
            permission_class="write",
            resource_claims=(ResourceClaim("test", "*", "write"),),
        ),
        permissions=ToolPermissionSpec(check_permissions=lambda _context: "allow"),
        runtime=ToolRuntimeSpec(execution_mode=ExecutionMode.EXTERNAL_WRITE),
    )
    snapshot = _tool_snapshot({"write_once": write}, tool_defs=(definition,))
    contract = IntentContractSnapshot.create(
        system_prompt="system",
        active_user_request="Write once",
        tool_snapshot_id=snapshot.snapshot_id,
        provider="openai",
        provider_model="gpt-test",
    )
    base = {
        "run_id": run,
        "session_id": session,
        "user_id": owner,
        "actor": owner,
        "query": "Write once",
        "provider": "openai",
        "provider_model": "gpt-test",
        "runtime_metadata": {},
        "tool_pool_request": tool_pool_request_payload(snapshot.request),
        "contract_snapshot": contract,
    }
    store = DurableIntentCheckpointStore(memory=memory)
    assert await store.admit(
        IntentFrontierCheckpoint(**base, phase="admitted", frontier_index=0),
        lease_id=lease,
    )
    native_reasoning = {
        "type": "reasoning",
        "id": "rs",
        "encrypted_content": "opaque-untouched",
        "summary": [],
    }
    native_call = {
        "type": "function_call",
        "id": "fc",
        "call_id": "write",
        "name": "write_once",
        "arguments": "{}",
        "status": "completed",
    }
    continuation = {
        "schema_version": 1,
        "provider": "openai",
        "input": [
            {"role": "user", "content": "Write once"},
            native_reasoning,
            native_call,
        ],
    }

    class InterruptedClient:
        calls = 0

        async def create(self, **_kwargs):
            self.calls += 1
            request = self.calls

            async def stream():
                if request == 1:
                    yield ResponseToolCall(
                        call_id="write",
                        tool_name="write_once",
                        arguments="{}",
                        item_id="fc",
                        output_index=1,
                    )
                    yield ResponseCompleted(
                        response_id="written",
                        usage={},
                        continuation_state=continuation,
                        provider_output=(native_reasoning, native_call),
                    )
                else:
                    waiting_for_second_response.set()
                    await asyncio.Event().wait()

            return stream()

    async def checkpoint(frontier):
        candidate = IntentFrontierCheckpoint(
            **base,
            frontier_index=frontier.frontier_index,
            previous_response_id=frontier.previous_response_id,
            continuation_state=frontier.continuation_state,
            loop_state=frontier.loop_state,
            next_input=frontier.next_input,
            compacted=frontier.compacted,
        )
        assert await store.save(candidate, lease_id=lease)
        saved.append(candidate)

    async def first_run():
        async for _ in ModelToolLoop(
            client=InterruptedClient(), tool_registry=snapshot
        ).run(
            model="gpt-test",
            input=[{"role": "user", "content": "Write once"}],
            metadata={"provider": "openai", "run_id": run},
            frontier_checkpoint_sink=checkpoint,
        ):
            pass

    task = asyncio.create_task(first_run())
    try:
        await asyncio.wait_for(waiting_for_second_response.wait(), timeout=5)
    finally:
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    assert physical_calls == [{}]
    assert len(saved) == 1

    # A new owner reads database bytes, not the live checkpoint instance.
    cold_store = DurableIntentCheckpointStore(memory=memory)
    restored = await cold_store.read_checkpoint(
        user_id=owner, session_id=session, run_id=run
    )
    assert restored == saved[0]
    assert restored is not saved[0]
    resume = restored.resume_payload(lease_id=lease)
    projected = provider_input_from_response_items(
        restored.loop_state.response_items, provider="openai"
    )
    assert projected[:2] == [native_reasoning, native_call]
    assert json.loads(projected[2]["output"])["receipt_id"] == "receipt-once"
    assert resume["continuation_state"]["input"] == continuation["input"]
    assert resume["prepared_outputs"] == [projected[2]]

    resumed_client = _FakeResponsesClient(
        [
            [
                ResponseAssistantMessageDone("answer", "final_answer", "Done.", 0),
                ResponseCompleted(response_id="done", usage={}),
            ]
        ]
    )
    events = [
        event
        async for event in ModelToolLoop(
            client=resumed_client, tool_registry=snapshot
        ).run(
            model="gpt-test",
            input=resume["prepared_outputs"],
            previous_response_id=resume["previous_response_id"],
            continuation_state=resume["continuation_state"],
            resume_state=resume["loop_state"],
            metadata={"provider": "openai", "run_id": run},
        )
    ]
    assert physical_calls == [{}]
    assert len(resumed_client.create_calls) == 1
    assert resumed_client.create_calls[0]["input"] == resume["prepared_outputs"]
    assert any(isinstance(event, RuntimeCompleted) for event in events)
    assert await conn.fetchval("SELECT frontier_index FROM rag_intent_checkpoints") == 1
