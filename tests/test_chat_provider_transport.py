from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from tests import test_openai_responses_websocket
from tests.test_openai_responses_websocket import receive
from tests.test_session_actor_rollout_items import (
    _FakeCoordinator,
    _FakeStore,
    _run_admitted_turn,
)
from vestry.infrastructure.clients.openai_responses import (
    OpenAIResponsesClient,
    OpenAIResponsesTransport,
)
from vestry.runtime.provider_transport import (
    current_responses_transport,
    responses_transport_scope,
)
from vestry.runtime.session_actor import SessionActor, TurnStartOp
from vestry.runtime.turn_coordinator import TurnCoordinator, _PostTerminalJobPlan

transport = test_openai_responses_websocket.transport


@pytest.mark.asyncio
async def test_actor_retains_websocket_owner_across_turns_and_releases_on_close(
    transport,
    monkeypatch,
):
    monkeypatch.setattr(
        "vestry.application.services.profiles.ProfileService.get_timezone",
        AsyncMock(return_value="UTC"),
    )
    connections, _ = transport
    client = OpenAIResponsesClient(api_key="key")

    class Coordinator(_FakeCoordinator):
        def __init__(self):
            super().__init__()
            self.continuation = None
            self.owners = []

        async def stream(self, **kwargs):
            self.owners.append(current_responses_transport())
            async with client.turn_session() as turn:
                result = await receive(
                    turn, input=kwargs["query"], continuation_state=self.continuation
                )
                self.continuation = result.continuation_state
            async for event in super().stream(**kwargs):
                yield event

    coordinator = Coordinator()
    actor = SessionActor(
        "thread",
        owner_user_id="owner",
        coordinator=coordinator,
        event_store=_FakeStore(),
    )
    try:
        for number in (1, 2):
            await _run_admitted_turn(
                actor,
                TurnStartOp(
                    kind="turn/start",
                    query=f"question-{number}",
                    actor="owner",
                    user_id="owner",
                    provider="openai",
                    provider_model="gpt-6.1-sol",
                    run_id=f"run-{number}",
                ),
            )
            assert current_responses_transport() is None
        assert coordinator.owners == [actor._responses_transport] * 2
        assert len(connections) == 1
        socket = connections[0][2]
        assert not socket.closed
        assert socket.sent[1]["previous_response_id"] == "response-1"
        assert socket.sent[1]["input"] == [{"role": "user", "content": "question-2"}]
        await actor.close()
        assert socket.closed
        assert actor._responses_transport.last_request is None
        assert actor._responses_transport.output is None
    finally:
        await actor.close()
        await client.close()


@pytest.mark.asyncio
async def test_post_terminal_job_uses_its_own_transport(transport):
    connections, _ = transport
    client = OpenAIResponsesClient(api_key="key")
    owner = OpenAIResponsesTransport()

    async def background():
        assert current_responses_transport() is None
        async with client.turn_session() as turn:
            await receive(turn, input="background")

    try:
        with responses_transport_scope(owner):
            async with client.turn_session() as turn:
                first = await receive(turn, input="chat")
            await TurnCoordinator._run_accounted_post_terminal_job(
                run_id="run",
                plan=_PostTerminalJobPlan("shadow", "shadow", background),
                accounting_job=SimpleNamespace(execute=lambda operation: operation()),
            )
            assert current_responses_transport() is owner
            assert not connections[0][2].closed
            assert connections[1][2].closed
            async with client.turn_session() as turn:
                await receive(
                    turn, input="next", continuation_state=first.continuation_state
                )
            assert len(connections) == 2
            assert connections[0][2].sent[1]["previous_response_id"] == "response-1"
    finally:
        await owner.close()
        await client.close()


@pytest.mark.asyncio
async def test_three_actor_turns_replay_native_items_through_canonical_history(
    monkeypatch,
):
    import asyncio
    import json

    from openai.lib import _websocket

    from tests.test_session_actor_rollout_items import _run_output
    from vestry.infrastructure.clients import openai_responses as native
    from vestry.runtime.contracts import (
        AnswerDocumentEvent,
        RunCompletedEvent,
        RunStartedEvent,
    )
    from vestry.runtime.loop.context_assembly import (
        CanonicalChatTranscriptStore,
        ContextAssembler,
    )
    from vestry.runtime.loop.model_loop import ModelToolLoop, RuntimeCompleted

    class Socket:
        def __init__(self):
            self.sent = []
            self.events = asyncio.Queue()
            self.closed = False

        async def send(self, message):
            self.sent.append(json.loads(message))
            number = len(self.sent)
            self.events.put_nowait(
                {
                    "type": "response.completed",
                    "response": {
                        "id": f"response-{number}",
                        "status": "completed",
                        "object": "response",
                        "output": [
                            {
                                "type": "reasoning",
                                "id": f"reasoning-{number}",
                                "encrypted_content": f"opaque-{number}",
                                "summary": [],
                            },
                            {
                                "type": "message",
                                "id": f"assistant-{number}",
                                "role": "assistant",
                                "phase": "final_answer",
                                "status": "completed",
                                "content": [
                                    {
                                        "type": "output_text",
                                        "text": "Finished.",
                                        "annotations": [],
                                    }
                                ],
                            },
                        ],
                        "usage": {
                            "input_tokens": 20,
                            "output_tokens": 10,
                            "total_tokens": 30,
                        },
                    },
                }
            )

        async def recv(self, *, decode=False):
            assert decode is False
            return json.dumps(await self.events.get()).encode()

        async def close(self, **_kwargs):
            self.closed = True

    socket = Socket()
    connect = AsyncMock(return_value=socket)
    monkeypatch.setattr(_websocket, "_WebSocketConnect", connect)
    monkeypatch.setattr(native.settings, "inference_mode", "direct")
    monkeypatch.setattr(native, "record_ai_usage", AsyncMock())
    monkeypatch.setattr(
        "vestry.application.services.profiles.ProfileService.get_timezone",
        AsyncMock(return_value="UTC"),
    )
    client = OpenAIResponsesClient(api_key="key")

    class Coordinator(_FakeCoordinator):
        async def stream(self, **kwargs):
            run_id = kwargs["_run_id"]
            sequence = kwargs["_sequence_start"]
            yield RunStartedEvent(
                run_id=run_id,
                sequence=sequence,
                input=kwargs["query"],
                thread_id="canonical",
            )
            history = await CanonicalChatTranscriptStore.from_turn_control(
                actor._turn_control,
                user_id="owner",
                thread_id="canonical",
                exclude_run_id=run_id,
            )
            inputs = (
                ContextAssembler(
                    system_prompt="Stable instructions",
                    query=kwargs["query"],
                    transcript_store=history,
                    provider="openai",
                )
                .assemble()
                .provider_input()
            )
            events = [
                event
                async for event in ModelToolLoop(client=client).run(
                    model="gpt-6.1-sol",
                    input=inputs,
                    metadata={"provider": "openai", "run_id": run_id},
                )
            ]
            completion = next(
                event for event in events if isinstance(event, RuntimeCompleted)
            )
            output = _run_output("Finished.", run_id=run_id, session_id="canonical")
            yield AnswerDocumentEvent(
                run_id=run_id,
                sequence=sequence + 1,
                document=output.document,
                attribution=output.attribution,
                final_response_identity=completion.final_response_identity,
            )
            yield RunCompletedEvent(
                run_id=run_id,
                sequence=sequence + 2,
                output=output,
                final_response_identity=completion.final_response_identity,
                rollout_response_items=tuple(
                    item.model_dump(mode="json") for item in completion.response_items
                ),
            )

    class CanonicalEventStore(_FakeStore):
        async def commit_terminal(self, **kwargs):
            from datetime import UTC, datetime

            from vestry.runtime.chat_run_events import ChatRunEventRecord

            records = []
            for item in kwargs["items"]:
                self._global_seq += 1
                records.append(
                    ChatRunEventRecord(
                        global_seq=self._global_seq,
                        run_id=kwargs["run_id"],
                        session_id=kwargs["session_id"],
                        user_id=kwargs["user_id"],
                        seq=self._global_seq,
                        item_kind="response_item",
                        event=item.model_dump(mode="json", exclude_none=True),
                        created_at=datetime.now(UTC),
                    )
                )
            return [*records, *await super().commit_terminal(**kwargs)]

    actor = SessionActor(
        "canonical",
        owner_user_id="owner",
        coordinator=Coordinator(),
        event_store=CanonicalEventStore(),
    )
    try:
        for number in (1, 2, 3):
            await _run_admitted_turn(
                actor,
                TurnStartOp(
                    kind="turn/start",
                    query=f"question-{number}",
                    actor="owner",
                    user_id="owner",
                    provider="openai",
                    provider_model="gpt-6.1-sol",
                    run_id=f"run-{number}",
                ),
            )
        assert len(socket.sent) == 3
        assert connect.await_count == 1
        assert "previous_response_id" not in socket.sent[0]
        for number in (2, 3):
            assert (
                socket.sent[number - 1]["previous_response_id"]
                == f"response-{number - 1}"
            )
            assert socket.sent[number - 1]["input"] == [
                {"role": "user", "content": f"question-{number}"}
            ]
        protocol = await actor._turn_control.protocol_records(
            user_id="owner", thread_id="canonical"
        )
        public_records = [record for record in protocol if not record.context_only]
        public_json = json.dumps([record.payload for record in public_records])
        assert "provider_item" not in public_json
        assert "encrypted_content" not in public_json
        assert [
            record.payload["item"]["text"]
            for record in public_records
            if record.record_kind == "item_completed"
            and record.payload["item"].get("phase") == "final_answer"
        ] == ["Finished."] * 3
        # Rebuild from the persisted canonical records, not a run-local continuation.
        history = await CanonicalChatTranscriptStore.from_turn_control(
            actor._turn_control, user_id="owner", thread_id="canonical"
        )
        restored = (
            ContextAssembler(
                system_prompt="Stable instructions",
                query="cold",
                transcript_store=history,
                provider="openai",
            )
            .assemble()
            .provider_input()
        )
        assert [
            item["encrypted_content"]
            for item in restored
            if item.get("type") == "reasoning"
        ] == [
            "opaque-1",
            "opaque-2",
            "opaque-3",
        ]
        await actor.close()
        assert socket.closed
    finally:
        await actor.close()
        await client.close()


@pytest.mark.asyncio
async def test_memory_startup_task_does_not_borrow_foreground_transport(monkeypatch):
    import asyncio

    from tests.support.model_preferences import EMPTY_MODEL_PREFERENCES_REPOSITORY
    from tests.test_turn_coordinator_stream import _completed_outcome, _FakeLoop

    monkeypatch.setattr(
        "vestry.application.services.profiles.ProfileService.get_timezone",
        AsyncMock(return_value="UTC"),
    )
    monkeypatch.setattr(
        "vestry.runtime.turn_coordinator.load_actor_provider_credentials",
        AsyncMock(return_value={}),
    )
    owners = []
    background_tasks = []
    owner = OpenAIResponsesTransport()

    async def memory_worker():
        owners.append(current_responses_transport())

    def memory_start(*_args, **_kwargs):
        background_tasks.append(asyncio.create_task(memory_worker()))

    def foreground(request, emitter):
        assert current_responses_transport() is owner
        return _completed_outcome(request, emitter)

    coordinator = TurnCoordinator(
        loop=_FakeLoop(foreground),
        model_preferences_repository=EMPTY_MODEL_PREFERENCES_REPOSITORY,
        memories=SimpleNamespace(start=memory_start),
    )
    try:
        with responses_transport_scope(owner):
            events = [
                event
                async for event in coordinator.stream(
                    query="hello",
                    session_id="thread",
                    actor="owner",
                    provider="openai",
                    provider_model="gpt-6.1-sol",
                )
            ]
            assert events[-1].event == "run_completed"
            await asyncio.gather(*background_tasks)
            assert current_responses_transport() is owner
        assert len(background_tasks) == 1
        assert owners == [None]
    finally:
        await owner.close()
