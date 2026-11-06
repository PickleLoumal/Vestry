from __future__ import annotations

import asyncio
import json

import httpx
import pytest

from tests.test_model_tool_loop import _runtime_tool_handler, _tool_snapshot
from tests.test_openai_responses_client import MODEL, Fragments, client, terminal
from tests.test_openai_responses_client import usage as usage
from vestry.infrastructure.clients import openai_responses as native
from vestry.orchestrator.tool_contract import (
    ExecutionMode,
    ResourceClaim,
    ToolCatalogSpec,
    ToolDef,
    ToolDisplaySpec,
    ToolPermissionSpec,
    ToolRuntimeSpec,
)
from vestry.orchestrator.tool_pool import ToolPoolRequest
from vestry.runtime.loop.model_loop import ModelToolLoop, RuntimeToolEnd


@pytest.mark.asyncio
@pytest.mark.parametrize("finish", ["success", "failure", "cancel", "write_failure"])
async def test_native_item_done_overlap_respects_terminal_and_run_cleanup(finish):
    started, released, stopped = asyncio.Event(), asyncio.Event(), asyncio.Event()
    calls, requests = [], []
    checkpoints, events = [], []
    is_write = finish == "write_failure"

    @_runtime_tool_handler
    async def handler(_arguments):
        calls.append("executed")
        started.set()
        try:
            await released.wait()
            return {"summary": "observation"}
        finally:
            stopped.set()

    call = {
        "id": "call-item",
        "type": "function_call",
        "call_id": "call-1",
        "name": "observe",
        "arguments": "{}",
        "status": "completed",
    }

    class GateStream(httpx.AsyncByteStream):
        async def __aiter__(self):
            done = {
                "type": "response.output_item.done",
                "output_index": 0,
                "item": call,
            }
            yield f"data: {json.dumps(done)}\n\n".encode()
            if not is_write:
                # The real SDK + adapter must publish the item before terminal.
                await asyncio.wait_for(started.wait(), 1)
            if finish == "cancel":
                await asyncio.Event().wait()
            elif finish in {"failure", "write_failure"}:
                value = terminal(
                    [call], status="failed", error={"code": "invalid_request_error"}
                )
                yield f"data: {json.dumps(value)}\n\n".encode()
            else:
                released.set()
                yield f"data: {json.dumps(terminal([call]))}\n\n".encode()

    def http(request):
        requests.append(request)
        return httpx.Response(
            200,
            headers={"content-type": "text/event-stream"},
            stream=GateStream() if len(requests) == 1 else Fragments([terminal()]),
        )

    definition = ToolDef(
        name="observe",
        input_schema={"type": "object", "properties": {}},
        handler=handler,
        description_builder="Observe.",
        catalog=ToolCatalogSpec(
            permission_class="write" if is_write else "read",
            resource_claims=(ResourceClaim("external", "*", "write"),)
            if is_write
            else (),
        ),
        permissions=ToolPermissionSpec(check_permissions=lambda _context: "allow"),
        display=ToolDisplaySpec(capability_kind="action" if is_write else "read"),
        runtime=ToolRuntimeSpec(
            execution_mode=ExecutionMode.EXTERNAL_WRITE
            if is_write
            else ExecutionMode.READ
        ),
    )
    adapter = client(http)

    async def checkpoint(state):
        checkpoints.append(state)

    async def consume():
        async for event in ModelToolLoop(
            client=adapter,
            tool_registry=_tool_snapshot(
                {"observe": handler},
                tool_defs=(definition,),
                request=ToolPoolRequest(provider="openai"),
            ),
        ).run(
            model=MODEL,
            input="Observe",
            metadata={"provider": "openai"},
            frontier_checkpoint_sink=checkpoint,
        ):
            events.append(event)

    task = asyncio.create_task(consume())
    try:
        if finish == "cancel":
            await asyncio.wait_for(started.wait(), 1)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
        elif finish in {"failure", "write_failure"}:
            with pytest.raises(native.OpenAIResponseError):
                await asyncio.wait_for(task, 2)
        else:
            await asyncio.wait_for(task, 2)
        assert len(calls) == (0 if is_write else 1)
        assert stopped.is_set() is (not is_write)
        if finish == "success":
            assert sum(isinstance(event, RuntimeToolEnd) for event in events) == 1
            assert checkpoints
        else:
            assert not any(isinstance(event, RuntimeToolEnd) for event in events)
            assert checkpoints == []
    finally:
        await adapter.close()
