"""Memory consumes retry notifications from the real shared model loop."""

import httpx
import pytest

from tests.support.responses import assistant_message_events
from vestry.infrastructure.clients.responses_types import ResponseCompleted
from vestry.memories import worker
from vestry.memories.wiki import WikiOrganization
from vestry.runtime.loop.model_loop import (
    ModelToolLoop,
    ProviderRetryPolicy,
    RuntimeCompleted,
)
from vestry.runtime.providers.model_info import ProviderModelInfo


@pytest.mark.asyncio
@pytest.mark.parametrize("phase", ["generation", "compaction"])
@pytest.mark.parametrize("recovers", [True, False])
@pytest.mark.parametrize("error_type", [httpx.ConnectError, httpx.RemoteProtocolError])
async def test_memory_keeps_shared_provider_retries(
    tmp_path, monkeypatch, phase, recovers, error_type
):
    organization = WikiOrganization(id="retry", stage="organizing")
    summarize = None

    class Client:
        calls = 0

        async def create(self, **_kwargs):
            self.calls += 1
            attempt = self.calls

            async def stream():
                if attempt == 1 or not recovers:
                    raise error_type("connection interrupted")
                for event in assistant_message_events("Recovered"):
                    yield event
                yield ResponseCompleted("recovered", {})

            return stream()

    class Compactor:
        def __init__(self, *, summarizer, **_kwargs):
            nonlocal summarize
            summarize = summarizer

    class CompactionOwner:
        async def run(self, **_kwargs):
            assert await summarize([]) == "Recovered"
            yield RuntimeCompleted("compacted", {})

    def loop(**kwargs):
        if phase == "compaction" and "tool_registry" in kwargs:
            return CompactionOwner()
        return ModelToolLoop(
            **kwargs,
            provider_retry_policy=ProviderRetryPolicy(
                max_attempts=2, base_delay_seconds=0, max_delay_seconds=0
            ),
        )

    client = Client()
    monkeypatch.setattr(worker, "ModelToolLoop", loop)
    if phase == "compaction":
        monkeypatch.setattr(worker, "ContextCompactor", Compactor)
    call = worker.consolidate(
        root=tmp_path,
        client=client,
        model="test",
        prompt="Organize",
        parent_policy="disabled",
        organization=organization,
        model_info=ProviderModelInfo(
            context_window=10_000,
            auto_compact_token_limit_override=8000,
            effective_context_window_percent=100,
            source_url="https://test.invalid/model",
        ),
    )
    if recovers:
        await call
    else:
        with pytest.raises(error_type, match="connection interrupted"):
            await call
    assert client.calls == 2
    assert organization.progress is None


@pytest.mark.asyncio
async def test_memory_restores_real_tool_frontier_without_executing_completed_tool(
    tmp_path, monkeypatch
):
    import json

    from vestry.infrastructure.clients.responses_types import ResponseToolCall

    executed = []
    checkpoint = None

    async def command(_self, arguments, **_kwargs):
        executed.append(arguments)
        return {"output": "source already read", "exit_code": 0}

    monkeypatch.setattr(worker.ConsolidationCommands, "exec", command)

    class Client:
        def __init__(self, first):
            self.first = first
            self.inputs = []

        async def create(self, **kwargs):
            self.inputs.append(kwargs)

            async def stream():
                if self.first:
                    yield ResponseToolCall(
                        call_id="read-once",
                        tool_name="exec_command",
                        arguments=json.dumps({"cmd": "cat source.md"}),
                    )
                else:
                    for event in assistant_message_events("Done"):
                        yield event
                yield ResponseCompleted("first" if self.first else "second", {})

            return stream()

    async def persist_and_stop(state):
        nonlocal checkpoint
        checkpoint = {
            "input": state.next_input,
            "loop_state": state.loop_state.to_payload(),
        }
        raise ConnectionError("process stopped after durable frontier")

    first = Client(True)
    with pytest.raises(ConnectionError, match="durable frontier"):
        await worker.consolidate(
            root=tmp_path,
            client=first,
            model="test",
            prompt="Organize",
            parent_policy="disabled",
            model_info=ProviderModelInfo(
                context_window=10_000,
                auto_compact_token_limit_override=8000,
                effective_context_window_percent=100,
                source_url="https://test.invalid/model",
            ),
            checkpoint=persist_and_stop,
        )
    second = Client(False)
    await worker.consolidate(
        root=tmp_path,
        client=second,
        model="test",
        prompt="Organize",
        parent_policy="disabled",
        model_info=ProviderModelInfo(
            context_window=10_000,
            auto_compact_token_limit_override=8000,
            effective_context_window_percent=100,
            source_url="https://test.invalid/model",
        ),
        resume=checkpoint,
    )
    assert len(executed) == 1
    assert len(second.inputs) == 1
    assert "source already read" in json.dumps(second.inputs[0]["input"])
    assert second.inputs[0].get("previous_response_id") is None


@pytest.mark.asyncio
@pytest.mark.parametrize("reject_replacement", [False, True])
@pytest.mark.parametrize("saved_format", ["explicit", "prior"])
async def test_memory_recovers_a_rejected_request_and_resumes_one_copy_of_summary(
    tmp_path, saved_format, reject_replacement
):
    import json

    from vestry.infrastructure.clients.deepseek_responses import DeepSeekHTTPError

    requests = []
    checkpoint = None
    instructions = "Memory system instructions"

    class Client:
        async def create(self, **kwargs):
            requests.append(kwargs)
            request_index = len(requests)

            async def stream():
                if request_index == 1 or (reject_replacement and request_index == 3):
                    raise DeepSeekHTTPError(
                        status_code=400,
                        message="too large",
                        error_code="context_length_exceeded",
                        provider_request_id=None,
                        retry_after_seconds=None,
                    )
                text = "Saved summary" if request_index == 2 else "Finished"
                for event in assistant_message_events(text):
                    yield event
                yield ResponseCompleted(str(request_index), {})

            return stream()

    async def save(state):
        nonlocal checkpoint
        assert state.compacted
        checkpoint = {
            "input": state.next_input,
            "loop_state": state.loop_state.to_payload(),
        }
        if saved_format == "explicit":
            checkpoint["compacted"] = True
        raise ConnectionError("stopped after checkpoint")

    options = dict(
        root=tmp_path,
        client=Client(),
        model="test",
        parent_policy="disabled",
        prompt=instructions,
        max_output_tokens=8192,
        model_info=ProviderModelInfo(
            context_window=64_000, source_url="https://test.invalid"
        ),
    )
    with pytest.raises(ConnectionError, match="stopped after checkpoint"):
        await worker.consolidate(**options, checkpoint=save)
    assert checkpoint is not None
    if reject_replacement:
        with pytest.raises(DeepSeekHTTPError):
            await worker.consolidate(**options, resume=checkpoint)
    else:
        await worker.consolidate(**options, resume=checkpoint)
    assert len(requests) == 3
    assert all(request["max_output_tokens"] == 8192 for request in requests)
    for request in requests:
        assert request["instructions"] == instructions
        assert instructions not in json.dumps(request["input"])
    restored = json.dumps(requests[-1]["input"])
    assert restored.count("Saved summary") == 1
    assert restored.count("Organize the changed conversation sources.") == 1
