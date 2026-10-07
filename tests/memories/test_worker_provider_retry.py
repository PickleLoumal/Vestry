"""Memory consumes retry notifications from the real shared model loop."""

from types import SimpleNamespace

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
        model_info=SimpleNamespace(
            effective_context_window=lambda: 10000,
            auto_compact_token_limit=lambda: 8000,
        ),
    )
    if recovers:
        await call
    else:
        with pytest.raises(error_type, match="connection interrupted"):
            await call
    assert client.calls == 2
    assert organization.progress is None
