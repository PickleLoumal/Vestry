"""Socket → real actor/coordinator/loop → PostgreSQL → reconnect/next turn.

Only external model responses and source financial data are controlled. No
replacement runtime, mock transcript store, or private actor entrypoint.
"""

from __future__ import annotations

import asyncio
import json
import os
import socket
import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock

import asyncpg
import pytest
import uvicorn
import websockets
from fastapi import FastAPI

from tests.support.model_preferences import EMPTY_MODEL_PREFERENCES_REPOSITORY
from tests.support.responses import assistant_message_events
from tests.test_evidence_pipeline_runtime import (
    USER_ID,
    _BalanceRepository,
    _build_loop,
    _database_dsn,
    _freeze_fixture_business_date,
)
from vestry.application.services.analysis import AnalysisService
from vestry.application.services.session_history import RuntimeSessionHistoryBackend
from vestry.infrastructure.clients.responses_types import (
    ResponseCompleted,
    ResponseToolCall,
)
from vestry.infrastructure.runtime_store.store import RuntimeStore
from vestry.presentation.routers import agents
from vestry.runtime.chat_run_events import ChatRunEventStore
from vestry.runtime.loop.context_assembly import CanonicalChatTranscriptStore
from vestry.runtime.session_actor import SessionManager
from vestry.runtime.turn_coordinator import TurnCoordinator


class ScriptedExternalClient:
    enabled = True

    def __init__(self):
        self.steps = []
        self.requests = []
        self.entered = asyncio.Event()
        self.release = asyncio.Event()

    async def prewarm_transport(self):
        pass

    async def close(self):
        pass

    async def create(self, **kwargs):
        self.requests.append(kwargs)
        step = self.steps.pop(0)

        async def stream():
            if callable(step):
                self.entered.set()
                await self.release.wait()
                step_events = step()
            else:
                step_events = step
            for event in step_events:
                if isinstance(event, Exception):
                    raise event
                yield event

        return stream()


class BalanceRepository(_BalanceRepository):
    async def get_net_worth(self, **kwargs):
        balance = await super().get_net_worth(**kwargs)
        balance["financial_structure"]["liquid_assets"] = 2500.0
        return balance


def call(arguments, identity):
    return [
        ResponseToolCall(
            call_id=identity, tool_name="fixture_balance", arguments=arguments
        ),
        ResponseCompleted(response_id=identity, usage={}),
    ]


def answer(text="Complete answer."):
    return [
        *assistant_message_events(text),
        ResponseCompleted(response_id=str(uuid.uuid4()), usage={}),
    ]


@pytest.fixture
async def endpoint(monkeypatch):
    dsn = os.environ.get("VESTRY_TEST_RAG_POSTGRES_DSN")
    if not dsn:
        pytest.skip("Set VESTRY_TEST_RAG_POSTGRES_DSN for disposable PostgreSQL E2E")
    _freeze_fixture_business_date(monkeypatch)
    database = "vestry_runtime_e2e_" + uuid.uuid4().hex
    admin = await asyncpg.connect(dsn)
    await admin.execute(f'CREATE DATABASE "{database}" TEMPLATE template0')
    memory = RuntimeStore(
        dsn=_database_dsn(dsn, database),
    )
    manager = server_task = server = None
    try:
        await memory.initialize()
        async with memory._pool.acquire() as conn:
            await memory._create_table_if_needed(conn)
        memory._table_ensured = True
        repository, client = BalanceRepository(), ScriptedExternalClient()
        loop = _build_loop(repository=repository, client=client, memory_service=memory)
        coordinator = TurnCoordinator(
            loop=loop,
            memory_service=memory,
            model_preferences_repository=EMPTY_MODEL_PREFERENCES_REPOSITORY,
        )
        store = ChatRunEventStore(memory=memory)
        manager = SessionManager(coordinator=coordinator, event_store=store)
        # The same canonical owner is used by admission, context replay, and fork.
        loop._services.agent._chat_turn_control = manager._turn_control
        monkeypatch.setattr(agents, "get_session_manager", lambda: manager)
        monkeypatch.setattr(
            agents, "_authorize_ws", AsyncMock(return_value=(True, USER_ID))
        )
        monkeypatch.setattr(
            "vestry.application.services.profiles.ProfileService.get_timezone",
            AsyncMock(return_value="UTC"),
        )
        monkeypatch.setattr(
            "vestry.runtime.turn_coordinator.load_actor_provider_credentials",
            AsyncMock(return_value={}),
        )
        # An unavailable admission classifier exercises its real fail-closed path.
        monkeypatch.setattr(
            "vestry.runtime.model_routing.resolve_provider_client",
            lambda *_args, **_kwargs: (
                SimpleNamespace(enabled=False),
                SimpleNamespace(model="test", source="test"),
            ),
        )
        history = AnalysisService(history_service=RuntimeSessionHistoryBackend(memory))
        app = FastAPI()
        app.include_router(agents.router, prefix="/agents")
        app.dependency_overrides[agents.get_analysis_service] = lambda: history
        app.dependency_overrides[agents.get_analysis_workspace_service] = lambda: None
        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        server = uvicorn.Server(uvicorn.Config(app, log_level="error", lifespan="off"))
        server_task = asyncio.create_task(server.serve(sockets=[sock]))
        async with asyncio.timeout(10):
            while not server.started:
                await asyncio.sleep(0.01)
        yield SimpleNamespace(
            url=f"ws://127.0.0.1:{port}/agents/ws",
            client=client,
            repository=repository,
            memory=memory,
            store=store,
            control=manager._turn_control,
        )
    finally:
        if manager:
            await manager.shutdown()
        if server:
            server.should_exit = True
        if server_task:
            await asyncio.wait_for(server_task, 10)
        await memory.close()
        await admin.execute(
            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
            "WHERE datname=$1 AND pid<>pg_backend_pid()",
            database,
        )
        await admin.execute(f'DROP DATABASE "{database}"')
        await admin.close()


async def receive(ws, predicate):
    events = []
    async with asyncio.timeout(30):
        while True:
            event = json.loads(await ws.recv())
            events.append(event)
            assert not event.get("error"), event
            if predicate(event):
                return events


async def connect(endpoint, thread):
    ws = await websockets.connect(
        endpoint.url,
        origin="http://localhost:5173",
        subprotocols=["vestry.v2"],
        max_size=20_000_000,
    )
    await ws.send(
        json.dumps(
            {
                "id": "subscribe",
                "method": "vestry/subscribe",
                "params": {"sessionId": thread, "afterSeq": 0},
            }
        )
    )
    replay = await receive(ws, lambda e: e.get("id") == "subscribe")
    return ws, replay


async def start(ws, thread, query):
    await ws.send(
        json.dumps(
            {
                "id": "start",
                "method": "turn/start",
                "params": {
                    "threadId": thread,
                    "clientUserMessageId": str(uuid.uuid4()),
                    "input": [{"type": "text", "text": query}],
                    "model": "glm-5.2",
                    "effort": "high",
                },
            }
        )
    )
    events = await receive(ws, lambda e: e.get("id") == "start")
    return events[-1]["result"]["turn"]["id"]


async def terminal(ws):
    return await receive(ws, lambda e: e.get("method") == "turn/completed")


@pytest.mark.integration
async def test_ws_invalid_arguments_can_be_corrected_before_one_execution(endpoint):
    endpoint.client.steps = [
        call("{broken", "bad-json"),
        call("[]", "bad-envelope"),
        call('{"as_of":"2026-07-28","include_breakdown":true}', "valid"),
        answer(),
    ]
    thread = str(uuid.uuid4())
    ws, _ = await connect(endpoint, thread)
    try:
        run_id = await start(ws, thread, "Read the balance and complete the answer.")
        events = await terminal(ws)
    finally:
        await ws.close()
    assert events[-1]["params"]["turn"]["status"] == "completed"
    assert endpoint.repository.balance_reads == 1
    assert len(endpoint.client.requests) == 4
    output = next(
        item["output"]
        for item in reversed(endpoint.client.requests[-1]["input"])
        if item.get("type") == "function_call_output"
    )
    assert (
        "balance.financial_structure.liquid_assets" in output
        and "2,500.00 HKD" in output
    )
    live_answers = [
        e["params"] for e in events if e.get("method") == "vestry/answer/document"
    ]
    assert len(live_answers) == 1
    ws, replay = await connect(endpoint, thread)
    await ws.close()
    assert [
        e["params"] for e in replay if e.get("method") == "vestry/answer/document"
    ] == live_answers
    rows = await endpoint.store.list_events(run_id=run_id, user_id=USER_ID)
    assert sum(r.event.get("event") == "run_completed" for r in rows) == 1
    assert sum(r.event.get("event") == "answer_document" for r in rows) == 1


@pytest.mark.integration
@pytest.mark.parametrize("ending", ["failed", "interrupted"])
async def test_ws_unfinished_turn_reconnect_preserves_committed_tool_and_input(
    endpoint, ending
):
    # Pause the provider after a real tool frontier has been committed.
    endpoint.client.steps = [
        call('{"as_of":"2026-07-28"}', "read"),
        lambda: [ValueError("controlled external failure")],
    ]
    thread = str(uuid.uuid4())
    ws, _ = await connect(endpoint, thread)
    try:
        run_id = await start(ws, thread, "Original request: read balance.")
        await asyncio.wait_for(endpoint.client.entered.wait(), 20)
        if ending == "interrupted":
            await ws.send(
                json.dumps(
                    {
                        "id": "stop",
                        "method": "turn/interrupt",
                        "params": {"threadId": thread, "turnId": run_id},
                    }
                )
            )
        else:
            endpoint.client.release.set()
        events = await terminal(ws)
    finally:
        await ws.close()
    assert events[-1]["params"]["turn"]["status"] == ending
    assert not any(e.get("method") == "vestry/answer/document" for e in events)
    transcript = await CanonicalChatTranscriptStore.from_turn_control(
        endpoint.control, thread, user_id=USER_ID
    )
    history = transcript.history_messages()
    assert any("Original request" in str(item.get("content", "")) for item in history)
    # Raw history intentionally hides run-local vN aliases until the active
    # attribution frontier is restored. Assert the committed typed transcript,
    # then assert the actual rebound provider request below.
    rows = await endpoint.store.list_events(
        run_id=run_id, user_id=USER_ID, item_kind=None
    )
    assert (
        sum(
            row.item_kind == "response_item"
            and row.event.get("type") == "function_call_output"
            for row in rows
        )
        == 1
    )
    assert endpoint.repository.balance_reads == 1
    endpoint.client.steps = [answer("Recovered from the committed result.")]
    ws, replay = await connect(endpoint, thread)
    try:
        assert sum(e.get("method") == "turn/completed" for e in replay) == 1
        await start(
            ws, thread, "Continue using the earlier balance, no further queries."
        )
        completed = await terminal(ws)
    finally:
        await ws.close()
    assert completed[-1]["params"]["turn"]["status"] == "completed"
    assert endpoint.repository.balance_reads == 1
    next_input = endpoint.client.requests[-1]["input"]
    assert any(item.get("type") == "function_call_output" for item in next_input)
    assert any(
        "Original request" in str(item.get("content", "")) for item in next_input
    )


@pytest.mark.integration
async def test_ws_active_fork_restores_committed_frontier_without_changing_source(
    endpoint,
):
    endpoint.client.steps = [
        call('{"as_of":"2026-07-28"}', "read"),
        lambda: answer("Source completed."),
    ]
    thread = str(uuid.uuid4())
    ws, _ = await connect(endpoint, thread)
    try:
        run_id = await start(ws, thread, "Original request: read balance.")
        await asyncio.wait_for(endpoint.client.entered.wait(), 20)
        await ws.send(
            json.dumps(
                {"id": "fork", "method": "thread/fork", "params": {"threadId": thread}}
            )
        )
        events = await receive(ws, lambda e: e.get("id") == "fork")
        fork = events[-1]["result"]["thread"]
        assert fork["forkedFromId"] == thread
        assert fork["turns"][-1]["status"] == "interrupted"
        assert (
            await endpoint.control.active_turn(user_id=USER_ID, thread_id=thread)
        ).id == run_id
        endpoint.client.release.set()
        assert (await terminal(ws))[-1]["params"]["turn"]["status"] == "completed"
    finally:
        await ws.close()
    endpoint.client.steps = [answer("Child uses the saved balance.")]
    child, replay = await connect(endpoint, fork["id"])
    try:
        # The inherited interrupted state is returned by thread/fork above;
        # its context marker must not masquerade as a new source completion.
        assert not any(e.get("method") == "turn/completed" for e in replay)
        await start(child, fork["id"], "Continue without another balance read.")
        assert (await terminal(child))[-1]["params"]["turn"]["status"] == "completed"
    finally:
        await child.close()
    assert endpoint.repository.balance_reads == 1
    assert any(
        item.get("type") == "function_call_output"
        for item in endpoint.client.requests[-1]["input"]
    )


@pytest.mark.integration
async def test_ws_committed_steer_survives_interruption_without_client_message_id(
    endpoint,
):
    endpoint.client.steps = [
        call('{"as_of":"2026-07-28"}', "read-before-steer"),
        lambda: call('{"as_of":"2026-07-28"}', "read-after-steer"),
        lambda: answer(),
    ]
    thread = str(uuid.uuid4())
    ws, _ = await connect(endpoint, thread)
    try:
        run_id = await start(ws, thread, "Original balance request.")
        await asyncio.wait_for(endpoint.client.entered.wait(), 20)
        await ws.send(
            json.dumps(
                {
                    "id": "steer",
                    "method": "turn/steer",
                    "params": {
                        "threadId": thread,
                        "expectedTurnId": run_id,
                        "input": [
                            {"type": "text", "text": "Keep the corrected condition."}
                        ],
                    },
                }
            )
        )
        await receive(ws, lambda e: e.get("id") == "steer")
        endpoint.client.release.set()
        endpoint.client.entered, endpoint.client.release = (
            asyncio.Event(),
            asyncio.Event(),
        )
        await asyncio.wait_for(endpoint.client.entered.wait(), 20)
        assert "Keep the corrected condition." in str(
            endpoint.client.requests[-1]["input"]
        )
        await ws.send(
            json.dumps(
                {
                    "id": "stop",
                    "method": "turn/interrupt",
                    "params": {"threadId": thread, "turnId": run_id},
                }
            )
        )
        assert (await terminal(ws))[-1]["params"]["turn"]["status"] == "interrupted"
    finally:
        await ws.close()
    endpoint.client.steps = [answer("The correction is preserved.")]
    ws, _ = await connect(endpoint, thread)
    try:
        await start(ws, thread, "Continue.")
        assert (await terminal(ws))[-1]["params"]["turn"]["status"] == "completed"
    finally:
        await ws.close()
    inputs = endpoint.client.requests[-1]["input"]
    assert (
        sum(item.get("content") == "Keep the corrected condition." for item in inputs)
        == 1
    )
    # Steering supersedes the in-flight response; its uncommitted call is discarded.
    assert endpoint.repository.balance_reads == 1
    assert {
        item["call_id"] for item in inputs if item.get("type") == "function_call_output"
    } == {"read-before-steer"}
