"""Exercise actual model-loop -> collector publication and retirement boundaries."""

import asyncio
from types import SimpleNamespace

import pytest

from tests.test_answer_authoring_loop import (
    _FakeResponsesClient,
    _stream,
)
from tests.test_loop_execution import _execution_context
from tests.test_model_tool_loop import (
    _runtime_tool_handler,
    _tool_snapshot,
)
from vestry.attribution.run import AttributionRun
from vestry.infrastructure.clients.responses_types import (
    ResponseAssistantMessageDelta,
    ResponseAssistantMessageDone,
    ResponseAssistantMessageStart,
    ResponseCompleted,
    ResponseToolCall,
)
from vestry.orchestrator.tool_runtime_state import ToolRuntimeState
from vestry.runtime.loop.execution import _RuntimeEventCollector
from vestry.runtime.loop.model_loop import ModelToolLoop, ProviderRetryPolicy


def _collector():
    context = _execution_context()
    return context, _RuntimeEventCollector(
        context=context,
        activity=SimpleNamespace(
            work=lambda *_a, **_kw: None,
            context_window_usage=lambda *_a, **_kw: None,
        ),
        attribution_run=AttributionRun.open(
            run_id=context.request.run_id, session_id=context.request.session_id
        ),
        source_snapshot_tasks={},
        mission_planning_gate=None,
        tool_runtime_state=ToolRuntimeState(),
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("with_done", [False, True])
async def test_authoritative_commentary_completion_releases_literal_tail_once(
    with_done,
):
    @_runtime_tool_handler
    async def read(_arguments):
        return {"summary": "ready"}

    sequence = [
        ResponseAssistantMessageStart("pending", None, 0),
        ResponseAssistantMessageDelta("pending", None, "Literal <", 0),
    ]
    if with_done:
        sequence.append(ResponseAssistantMessageDone("pending", None, "Literal <", 0))
    sequence.extend(
        [
            ResponseToolCall(call_id="read", tool_name="read_data", arguments="{}"),
            ResponseCompleted(response_id="tools", usage={}),
        ]
    )
    client = _FakeResponsesClient(streams=[sequence, _stream("Final.", "final")])
    context, collector = _collector()
    await collector.collect(
        ModelToolLoop(
            client=client, tool_registry=_tool_snapshot({"read_data": read})
        ).run(
            model="deepseek-v4-pro", input="Answer.", metadata={"provider": "deepseek"}
        ),
        recommended_skill_ids=(),
    )
    items = [
        e for e in context.emitter.events if getattr(e, "item_id", None) == "pending"
    ]
    assert "".join(e.delta for e in items if e.event == "assistant_message_delta") == ""
    completed = [e for e in items if e.event == "assistant_message"]
    assert [(e.status, e.phase, e.text) for e in completed] == [
        ("completed", "commentary", "Literal <")
    ]
    assert "pending" not in collector._assistant_raw_chunks


@pytest.mark.asyncio
async def test_cancel_retires_private_final_without_disclosing_draft():
    entered = asyncio.Event()
    never = asyncio.Event()
    draft = "Expense: 100 HKD."

    class GatedClient(_FakeResponsesClient):
        async def create(self, **kwargs):
            self.create_calls.append(kwargs)

            async def stream():
                yield ResponseAssistantMessageStart("partial", None, 0)
                yield ResponseAssistantMessageDelta(
                    "partial", None, "Visible [value:", 0
                )
                entered.set()
                await never.wait()

            return stream()

    context, collector = _collector()
    task = asyncio.create_task(
        collector.collect(
            ModelToolLoop(client=GatedClient(streams=[_stream(draft, "draft")])).run(
                model="test",
                input="Explain.",
            ),
            recommended_skill_ids=(),
        )
    )
    await asyncio.wait_for(entered.wait(), 1)
    # The pump can enqueue ahead of the collector; wait for its observable seam.
    for _ in range(100):
        if any(e.event == "assistant_message_delta" for e in context.emitter.events):
            break
        await asyncio.sleep(0)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    retracted = [
        e
        for e in context.emitter.events
        if e.event == "assistant_message" and e.status == "retracted"
    ]
    assert len(retracted) == 1
    assert retracted[0].item_id == "partial"
    assert retracted[0].text == ""
    assert not any(
        e.event in {"answer_document", "run_completed"} for e in context.emitter.events
    )
    assert not collector._assistant_raw_chunks
    assert not collector._assistant_previews
    assert not collector._assistant_phases
    assert not collector._assistant_public_starts


@pytest.mark.asyncio
@pytest.mark.parametrize("retry", [False, True])
async def test_failed_provider_attempt_retracts_once_and_retry_uses_new_item(retry):
    class Client:
        calls = 0

        async def create(self, **_kwargs):
            self.calls += 1
            attempt = self.calls

            async def stream():
                if attempt == 1:
                    yield ResponseAssistantMessageStart("partial", None, 0)
                    yield ResponseAssistantMessageDelta("partial", None, "Partial <", 0)
                    if retry:
                        raise RuntimeError("connection reset by peer")
                    return  # Bare EOF is not a completed answer.
                for event in _stream("Recovered.", "answer"):
                    yield event

            return stream()

    context, collector = _collector()
    stream = ModelToolLoop(
        client=Client(),
        provider_retry_policy=ProviderRetryPolicy(
            max_attempts=2 if retry else 1, base_delay_seconds=0, max_delay_seconds=0
        ),
    ).run(model="test", input="Answer.")
    if retry:
        result = await collector.collect(stream, recommended_skill_ids=())
        assert result.final_response_identity["item_id"] == "answer-item"
        assert result.draft_markdown == "Recovered."
    else:
        with pytest.raises(RuntimeError, match="ResponseCompleted"):
            await collector.collect(stream, recommended_skill_ids=())
    retracted = [
        e
        for e in context.emitter.events
        if e.event == "assistant_message" and e.status == "retracted"
    ]
    assert [e.item_id for e in retracted] == ["partial"]
    assert retracted[0].text == ""
    assert "partial" not in collector._assistant_raw_chunks
    assert not any(e.event == "answer_document" for e in context.emitter.events)
