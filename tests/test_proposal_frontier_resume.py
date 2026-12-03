"""Committed proposal receipts survive a crash before canonical publication."""

import json
import os
from contextlib import asynccontextmanager
from dataclasses import replace
from types import SimpleNamespace
from uuid import uuid4

import asyncpg
import pytest

from tests.support.responses import assistant_message_events
from tests.test_model_tool_loop import (
    _FakeResponsesClient,
    _runtime_tool_handler,
    _tool_snapshot,
)
from tests.test_vestry_loop_lifecycle import (
    _Agent,
    _agentic_request,
    _loop,
    _Verifier,
)
from vestry.application.services.proposal_models import (
    build_proposal_group_document,
    grouped_proposal_tool_output_schema,
    grouped_tool_result,
    validate_grouped_proposal_tool_result,
)
from vestry.infrastructure.clients.responses_types import (
    ResponseCompleted,
    ResponseToolCall,
)
from vestry.infrastructure.runtime_store.responses_loop_state_migration import (
    _upgrade_answer_state,
    _upgrade_progress_state,
    _upgrade_progress_history,
    _upgrade_proposal_completion,
)
from vestry.orchestrator.tool_contract import (
    ExecutionMode,
    ResourceClaim,
    ToolCatalogSpec,
    ToolDef,
    ToolDisplaySpec,
    ToolPermissionSpec,
    ToolResultSpec,
    ToolRuntimeSpec,
    ToolSemanticsSpec,
)
from vestry.orchestrator.tool_policy import InMemoryToolPermissionStore
from vestry.runtime.durable_intent import DurableIntentCheckpointStore
from vestry.runtime.loop.execution import (
    AgentTurnExecutor,
    _restore_proposal_tool_results,
)
from vestry.runtime.loop.model_loop import (
    ModelToolLoop,
    RuntimeTextDelta,
    RuntimeToolEnd,
    RuntimeToolPermissionRequest,
)
from vestry.runtime.loop.models import PendingTurnInput, ToolResultRecord, TurnStatus
from vestry.runtime.loop_state import ResponsesLoopState


@pytest.fixture
async def receipts():
    dsn = os.environ.get("VESTRY_TEST_POSTGRES_DSN")
    if not dsn:
        pytest.skip("proposal receipt replay requires isolated PostgreSQL")
    conn = await asyncpg.connect(dsn)
    schema = "test_receipt_" + uuid4().hex
    await conn.execute(f'CREATE SCHEMA "{schema}"')
    await conn.execute(f'SET search_path TO "{schema}"')
    await conn.execute("""
        CREATE TABLE rag_intent_tool_executions (
            user_id TEXT, session_id TEXT, run_id TEXT, call_id TEXT,
            tool_name TEXT, provider_turn INT, status TEXT, output JSONB
        );
        CREATE TABLE rag_intent_tool_execution_attempts (
            user_id TEXT, session_id TEXT, run_id TEXT,
            provider_call_id TEXT, journal_call_id TEXT, stage TEXT
        );
    """)

    class Memory:
        @asynccontextmanager
        async def _connection(self):
            yield conn

    try:
        yield conn, DurableIntentCheckpointStore(memory=Memory())
    finally:
        await conn.execute("SET search_path TO public")
        await conn.execute(f'DROP SCHEMA "{schema}" CASCADE')
        await conn.close()


async def crashed_frontier(conn, *, mixed=False, deferred=False):
    writes = []

    @_runtime_tool_handler
    async def propose(_arguments):
        document = build_proposal_group_document(
            session_id="s",
            actor="u",
            title="Dinner",
            summary="Pending approval",
            entries=[{"action_type": "create_transaction", "payload": {"amount": 190}}],
        )
        writes.append(document.group_id)
        return grouped_tool_result(document=document, summary="Pending approval")

    @_runtime_tool_handler
    async def read(_arguments):
        return {"summary": "Read complete"}

    proposal = ToolDef(
        name="propose_transaction",
        input_schema={"type": "object"},
        handler=propose,
        description_builder="Prepare proposal",
        runtime=ToolRuntimeSpec(execution_mode=ExecutionMode.EXTERNAL_WRITE),
        permissions=ToolPermissionSpec(check_permissions=lambda _: "allow"),
        catalog=ToolCatalogSpec(
            permission_class="write",
            resource_claims=(ResourceClaim("ledger_transaction", "*", "write"),),
        ),
        results=ToolResultSpec(
            never_persist=True,
            model_view="interaction_ref",
            validate_output=validate_grouped_proposal_tool_result,
            output_schema=grouped_proposal_tool_output_schema(),
        ),
        display=ToolDisplaySpec(
            capability_kind="action",
            interaction_kind="proposal",
            result_surface="answer_body",
        ),
    )
    read_def = ToolDef(
        name="read_data",
        input_schema={"type": "object"},
        handler=read,
        description_builder="Read",
        display=ToolDisplaySpec(capability_kind="read"),
    )
    snapshot = _tool_snapshot(
        {proposal.name: propose, read_def.name: read}, tool_defs=(proposal, read_def)
    )
    calls = [
        ResponseToolCall(
            call_id="proposal-call", tool_name=proposal.name, arguments="{}"
        )
    ]
    if mixed:
        calls.append(
            ResponseToolCall(
                call_id="read-call", tool_name=read_def.name, arguments="{}"
            )
        )
    if deferred:
        clarification = ToolDef(
            name="ask_user_question",
            input_schema={"type": "object"},
            handler=read,
            description_builder="Clarify account",
            semantics=ToolSemanticsSpec(requires_user_interaction=True),
            display=ToolDisplaySpec(
                interaction_kind="question", result_surface="interaction"
            ),
        )
        snapshot = _tool_snapshot(
            {proposal.name: propose, clarification.name: read},
            tool_defs=(proposal, clarification),
        )
        calls.append(
            ResponseToolCall(
                call_id="clarification-call",
                tool_name=clarification.name,
                arguments=json.dumps(
                    {
                        "questions": [
                            {
                                "header": "Account",
                                "question": "Which account?",
                                "options": [
                                    {"label": "Cash", "description": "Use cash"},
                                    {"label": "Card", "description": "Use card"},
                                ],
                            }
                        ]
                    }
                ),
            )
        )
    client = _FakeResponsesClient(
        [[*calls, ResponseCompleted(response_id="proposal-response", usage={})]]
    )
    checkpoints = []
    permission_store = InMemoryToolPermissionStore()

    async def crash(frontier):
        checkpoints.append(frontier)
        raise RuntimeError("process exit before answer publication")

    with pytest.raises(RuntimeError, match="process exit"):
        async for event in ModelToolLoop(
            client=client,
            tool_registry=snapshot,
            tool_permission_store=permission_store,
        ).run(
            model="test-model",
            input=[{"role": "user", "content": "Record dinner"}],
            metadata={
                "run_id": "r",
                "session_id": "s",
                "actor": "u",
                "provider": "xai",
                "original_query": "Record dinner",
            },
            frontier_checkpoint_sink=crash,
        ):
            if isinstance(event, RuntimeToolPermissionRequest):
                pending = permission_store.get(
                    session_id="s", actor="u", call_id=event.call_id
                )
                checkpoints.append(
                    SimpleNamespace(
                        loop_state=ResponsesLoopState.from_payload(pending.loop_state),
                        next_input=pending.prepared_outputs,
                        previous_response_id=pending.previous_response_id,
                    )
                )
                raise RuntimeError("process exit at permission checkpoint")
            if isinstance(event, RuntimeToolEnd) and event.outcome.succeeded:
                await conn.execute(
                    "INSERT INTO rag_intent_tool_executions "
                    "VALUES ('u','s','r',$1,$2,$3,'completed',$4::jsonb)",
                    event.call_id,
                    event.tool_name,
                    event.provider_turn,
                    json.dumps(event.outcome.to_durable_payload()),
                )
    return checkpoints[0], snapshot, writes


async def restore(frontier, snapshot, store):
    payload = {
        "loop_state": frontier.loop_state.to_payload(),
        "prepared_outputs": list(frontier.next_input),
    }
    executor = AgentTurnExecutor(tool_registry=snapshot, system_prompt_builder=None)
    resumed = await executor._build_loop_input(
        context=None,
        admitted=SimpleNamespace(
            resume=SimpleNamespace(is_resume=True, payload=payload),
            tool_registry=snapshot,
        ),
        attribution=SimpleNamespace(initial_evidence_catalog=None),
        activity=None,
        reserved_output_tokens=0,
        durable_frontier=SimpleNamespace(
            store=store, user_id="u", session_id="s", run_id="r"
        ),
    )
    return resumed.restored_tool_results


@pytest.mark.asyncio
@pytest.mark.parametrize("historical", [False, True])
async def test_resume_explains_committed_proposal_without_duplicate_write(
    receipts, historical
):
    conn, store = receipts
    frontier, snapshot, writes = await crashed_frontier(conn)
    state = frontier.loop_state.to_payload()
    if historical:
        state.update(
            schema_version=12,
            proposal_text_only_closeout=True,
            force_final_synthesis=True,
            last_frontier_fingerprint=None,
        )
        state.pop("empty_response_count")
        state["repeated_frontier_count"] = 0
        state = _upgrade_answer_state(
            _upgrade_progress_history(
                _upgrade_proposal_completion({"loop_state": state})
            )
        )
        state = _upgrade_progress_state(state)["loop_state"]
    restored = await restore(frontier, snapshot, store)
    client = _FakeResponsesClient(
        [
            [
                *assistant_message_events(
                    "Review this prepared change.\n\n[proposal:" + writes[0] + "]",
                    phase="final_answer",
                ),
                ResponseCompleted(response_id="resumed-answer", usage={}),
            ]
        ]
    )
    events = [
        event
        async for event in ModelToolLoop(client=client, tool_registry=snapshot).run(
            model="test-model",
            input=frontier.next_input,
            previous_response_id=frontier.previous_response_id,
            resume_state=state,
            restored_tool_results=restored,
            metadata={"run_id": "r"},
        )
    ]
    assert len(writes) == 1 and len(client.create_calls) == 1
    text = next(e.text for e in events if isinstance(e, RuntimeTextDelta))
    records = tuple(
        ToolResultRecord(
            call_id=e.call_id, tool_name=e.tool_name, status="success", output=e.output,
            proposal_group_id=(
                e.output["proposal_group"]["group_id"]
                if e.tool_def.display.interaction_kind == "proposal" else None
            ),
        )
        for e in events
        if isinstance(e, RuntimeToolEnd)
    )
    result = await _loop(
        agent=_Agent(markdown=text, tool_results=records),
        verification=_Verifier(),
    ).invoke(_agentic_request("reconciled-resume"))
    assert result.status is TurnStatus.COMPLETED
    assert [
        block.group_id
        for block in result.output.document.blocks
        if block.type == "proposal_ref"
    ] == writes


@pytest.mark.asyncio
@pytest.mark.parametrize("mixed", [False, True])
async def test_steered_or_mixed_frontier_continues_with_tools(receipts, mixed):
    conn, store = receipts
    frontier, snapshot, writes = await crashed_frontier(conn, mixed=mixed)
    pending = (
        []
        if mixed
        else [
            PendingTurnInput(
                client_user_message_id="more",
                input=({"type": "text", "text": "Also check the account"},),
            )
        ]
    )

    async def drain():
        return (pending.pop(),) if pending else ()

    client = _FakeResponsesClient(
        [
            [
                ResponseToolCall(
                    call_id="followup-read", tool_name="read_data", arguments="{}"
                ),
                ResponseCompleted(response_id="followup", usage={}),
            ],
            [
                *assistant_message_events("Checked the account."),
                ResponseCompleted(response_id="answer", usage={}),
            ],
        ]
    )
    events = [
        event
        async for event in ModelToolLoop(client=client, tool_registry=snapshot).run(
            model="test-model",
            input=frontier.next_input,
            previous_response_id=frontier.previous_response_id,
            resume_state=frontier.loop_state.to_payload(),
            restored_tool_results=await restore(frontier, snapshot, store),
            pending_input_source=drain,
            metadata={"run_id": "r"},
        )
    ]
    assert len(writes) == 1
    assert all(call["tool_choice"] is None for call in client.create_calls)
    assert any(
        isinstance(e, RuntimeToolEnd) and e.call_id == "followup-read" for e in events
    )


@pytest.mark.asyncio
async def test_deferred_proposal_does_not_require_a_completed_receipt(receipts):
    conn, store = receipts
    frontier, snapshot, writes = await crashed_frontier(conn, deferred=True)
    assert writes == []
    assert any(
        item.get("type") == "function_call_output"
        and json.loads(item["output"]).get("kind") == "tool_deferred"
        for item in frontier.loop_state.to_payload()["response_items"]
    )
    assert await restore(frontier, snapshot, store) == ()


@pytest.mark.asyncio
@pytest.mark.parametrize("corruption", ["missing", "forged", "unknown"])
async def test_missing_or_mismatched_receipt_fails_without_repeating_write(
    receipts, corruption
):
    conn, store = receipts
    frontier, snapshot, writes = await crashed_frontier(conn)
    if corruption == "missing":
        await conn.execute("DELETE FROM rag_intent_tool_executions")
    elif corruption == "unknown":
        await conn.execute(
            "UPDATE rag_intent_tool_executions SET tool_name='other_tool'"
        )
    else:
        state = frontier.loop_state.to_payload()
        output = next(
            i for i in state["response_items"] if i["type"] == "function_call_output"
        )
        payload = json.loads(output["output"])
        payload["answer_token"] = "[proposal:forged]"
        output["output"] = json.dumps(payload)
        frontier = replace(
            frontier, loop_state=type(frontier.loop_state).model_validate(state)
        )
    with pytest.raises(RuntimeError, match="receipt"):
        await restore(frontier, snapshot, store)
    assert len(writes) == 1


@pytest.mark.asyncio
async def test_resume_from_receipt_with_old_card_presentation_fields(receipts):
    conn, store = receipts
    frontier, snapshot, writes = await crashed_frontier(conn)
    (group_id,) = writes
    token = f"[proposal:{group_id}]"
    journal = json.loads(
        await conn.fetchval("SELECT output FROM rag_intent_tool_executions")
    )
    journal["canonical_output"].update(
        answer_part={"type": "proposal_ref", "group_id": group_id},
        answer_token=token,
        render_contract="Place answer_token once at the position where the card belongs in the final answer.",
    )
    await conn.execute(
        "UPDATE rag_intent_tool_executions SET output=$1", json.dumps(journal)
    )
    state = frontier.loop_state.to_payload()
    output = next(
        item
        for item in state["response_items"]
        if item["type"] == "function_call_output"
    )
    original_projection = json.loads(output["output"])
    output["output"] = json.dumps({**original_projection, "answer_token": token})
    frontier = replace(
        frontier, loop_state=type(frontier.loop_state).model_validate(state)
    )

    (restored,) = await restore(frontier, snapshot, store)
    assert restored.event_output["proposal_group"]["group_id"] == group_id
    assert "answer_token" not in restored.event_output
    assert len(writes) == 1


@pytest.mark.asyncio
async def test_durable_receipt_uses_recorded_replay_alias_and_actor_scope(receipts):
    conn, store = receipts
    frontier, snapshot, _ = await crashed_frontier(conn)
    await conn.execute(
        "UPDATE rag_intent_tool_executions SET call_id='journal-original'"
    )
    await conn.execute(
        "INSERT INTO rag_intent_tool_execution_attempts "
        "VALUES ('u','s','r','proposal-call','journal-original','replay')"
    )
    assert len(await restore(frontier, snapshot, store)) == 1
    assert (
        await store.read_completed_tool_executions(
            user_id="other",
            session_id="s",
            run_id="r",
            tool_names=("propose_transaction",),
        )
        == ()
    )


@pytest.mark.asyncio
async def test_compaction_keeps_receipt_visible_to_provider_and_final_card(receipts):
    conn, store = receipts
    frontier, snapshot, writes = await crashed_frontier(conn, mixed=True)
    state = frontier.loop_state.to_payload()
    state["response_items"] = []
    restored = await _restore_proposal_tool_results(
        loop_state=state,
        tool_registry=snapshot,
        checkpoint_store=store,
        user_id="u",
        session_id="s",
        run_id="r",
    )
    assert len(restored) == 1
    client = _FakeResponsesClient(
        [
            [
                *assistant_message_events("Checked the account."),
                ResponseCompleted(response_id="after-compaction", usage={}),
            ]
        ]
    )
    events = [
        event
        async for event in ModelToolLoop(client=client, tool_registry=snapshot).run(
            model="test-model",
            input=[
                {"role": "user", "content": "Summary: record dinner and check account."}
            ],
            resume_state=state,
            restored_tool_results=restored,
            metadata={"run_id": "r"},
        )
    ]
    provider_input = client.create_calls[0]["input"]
    assert not any(
        item.get("type") == "function_call_output" for item in provider_input
    )
    context = next(
        item["content"]
        for item in provider_input
        if "runtime_completed_proposals" in item.get("content", "")
    )
    assert writes[0] in context
    assert "already prepared" in context
    assert "Pending approval" in context
    assert client.create_calls[0]["tool_choice"] is None
    records = tuple(
        ToolResultRecord(
            call_id=e.call_id, tool_name=e.tool_name, status="success", output=e.output,
            proposal_group_id=(
                e.output["proposal_group"]["group_id"]
                if e.tool_def.display.interaction_kind == "proposal" else None
            ),
        )
        for e in events
        if isinstance(e, RuntimeToolEnd)
    )
    result = await _loop(
        agent=_Agent(markdown="Checked the account.", tool_results=records),
        verification=_Verifier(),
    ).invoke(_agentic_request("compacted-resume"))
    assert result.status is TurnStatus.COMPLETED
    assert [
        block.group_id
        for block in result.output.document.blocks
        if block.type == "proposal_ref"
    ] == writes
    assert len(writes) == 1
