import json
from dataclasses import replace
from types import SimpleNamespace

import pytest

from tests.support.responses import assistant_message_events
from tests.test_model_tool_loop import _FakeResponsesClient, _tool_snapshot
from vestry.attribution.compiler import AttributionContractError
from vestry.attribution.run import AttributionRun
from vestry.infrastructure.clients.responses_types import (
    ResponseCompleted,
    ResponseToolCall,
)
from vestry.orchestrator.tool_contract import ToolCatalogSpec, ToolDef, ToolDisplaySpec
from vestry.orchestrator.tool_pool import (
    ToolPoolRequest,
    ToolRegistry,
    compile_tool_execution_snapshot,
)
from vestry.orchestrator.tool_runtime_state import ToolRuntimeState
from vestry.runtime.durable_intent import (
    IntentContractSnapshot,
    IntentFrontierCheckpoint,
)
from vestry.runtime.loop.execution import (
    _contract_snapshot_from_resume,
    _DurableFrontierSession,
)
from vestry.runtime.loop.model_loop import ModelToolLoop, RuntimeCompleted


class Reader:
    def __init__(self):
        self.calls = []

    async def read(self, _arguments, *, call_id):
        self.calls.append(call_id)
        return {"balance": 100}


def snapshots(reader):
    request = ToolPoolRequest(
        provider="deepseek",
        model="deepseek-v4-pro",
        mode="automation",
        automation_id="automation-1",
        automation_user_id="user-1",
        enabled_tool_names=frozenset({"read_balance"}),
    )
    old = _tool_snapshot({"read_balance": reader.read}, request=request)
    unrelated = ToolDef(
        name="unrelated_tool",
        input_schema={
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
        handler=reader.read,
        description_builder="Added in the new release.",
        display=ToolDisplaySpec(capability_kind="read"),
    )
    new = compile_tool_execution_snapshot(
        ToolRegistry((*old.tool_defs, unrelated)), old.request
    )
    return old, new


def contract(snapshot):
    return IntentContractSnapshot.create(
        system_prompt="Original prompt\n",
        active_user_request="Original request\n",
        provider="deepseek",
        provider_model="deepseek-v4-pro",
        tool_snapshot_id=snapshot.snapshot_id,
        automation_resume_contract_id=snapshot.automation_resume_contract_id,
    )


def resume(saved, snapshot, **changes):
    return _contract_snapshot_from_resume(
        context=SimpleNamespace(
            provider=SimpleNamespace(
                name=SimpleNamespace(value=changes.get("provider", "deepseek")),
                model=changes.get("model", "deepseek-v4-pro"),
            ),
            request=SimpleNamespace(query=changes.get("query", "Original request\n")),
        ),
        intent_payload={"contract_snapshot": saved.model_dump(mode="json")},
        tool_snapshot_id=snapshot.snapshot_id,
        automation_resume_contract_id=snapshot.automation_resume_contract_id,
    )


def test_unrelated_catalog_upgrade_preserves_automation_contract():
    old, new = snapshots(Reader())
    assert old.snapshot_id != new.snapshot_id
    assert old.automation_resume_contract_id == new.automation_resume_contract_id
    saved = contract(old)
    restored = resume(saved, new)
    assert restored.tool_snapshot_id == new.snapshot_id
    assert restored.system_prompt == saved.system_prompt
    assert restored.active_user_request == saved.active_user_request


@pytest.mark.parametrize(
    "change", ["handler", "permission", "allowlist", "grants", "pipeline", "searchable"]
)
def test_changed_execution_contract_still_blocks_upgrade(change, monkeypatch):
    old, new = snapshots(Reader())
    defs, request = new.tool_defs, new.request
    if change == "handler":

        async def changed(_arguments):
            return {"balance": 200}

        defs = (replace(defs[0], handler=changed), *defs[1:])
    elif change == "permission":
        defs = (
            replace(
                defs[0],
                permissions=replace(
                    defs[0].permissions, check_permissions=lambda *_: False
                ),
            ),
            *defs[1:],
        )
    elif change == "allowlist":
        request = replace(request, enabled_tool_names=frozenset({"unrelated_tool"}))
    elif change == "grants":
        request = replace(request, automation_grants=({"capability": "changed"},))
    elif change == "pipeline":
        monkeypatch.setattr(
            "vestry.orchestrator.tool_pool.TOOL_INVOCATION_PIPELINE_REVISION", "changed"
        )
    elif change == "searchable":
        request = replace(
            request, enabled_tool_names=frozenset({"read_balance", "unrelated_tool"})
        )
        defs = (
            defs[0],
            replace(defs[1], catalog=ToolCatalogSpec(exposure="searchable")),
        )
    changed = compile_tool_execution_snapshot(ToolRegistry(defs), request)
    with pytest.raises(AttributionContractError):
        resume(contract(old), changed)


@pytest.mark.parametrize(
    "change", [{"provider": "openai"}, {"model": "different"}, {"query": "changed"}]
)
def test_compatible_tools_never_override_request_or_provider(change):
    old, new = snapshots(Reader())
    with pytest.raises(AttributionContractError):
        resume(contract(old), new, **change)


def test_legacy_checkpoint_requires_original_snapshot():
    old, new = snapshots(Reader())
    payload = contract(old).model_dump(mode="json")
    payload.pop("automation_resume_contract_id")
    legacy = IntentContractSnapshot.model_validate(payload)
    assert resume(legacy, old) == legacy
    with pytest.raises(AttributionContractError):
        resume(legacy, new)


@pytest.mark.asyncio
async def test_committed_tool_frontier_resumes_after_upgrade_without_reexecution():
    reader = Reader()
    old, new = snapshots(reader)

    class Store:
        checkpoint = None

        async def save(self, checkpoint, **_kwargs):
            # Use the real storage payload, not an in-memory reference.
            self.checkpoint = IntentFrontierCheckpoint.model_validate_json(
                json.dumps(checkpoint.storage_payload())
            )
            return True

    store = Store()
    frontier = _DurableFrontierSession(
        store=store,
        lease_id="lease",
        run_id="run",
        session_id="session",
        user_id="user-1",
        actor="user-1",
        query="Original request\n",
        provider="deepseek",
        provider_options={},
        checkpoint_metadata={},
        contract_snapshot=contract(old),
    )

    class Restart(Exception):
        pass

    async def persist(state):
        await frontier.persist(
            state,
            attribution_run=AttributionRun.open(run_id="run", session_id="session"),
            tool_runtime_state=ToolRuntimeState(),
            publish_compaction_activity=lambda *_: None,
        )
        raise Restart

    client = _FakeResponsesClient(
        [
            [
                ResponseToolCall(
                    call_id="read-once", tool_name="read_balance", arguments="{}"
                ),
                ResponseCompleted(response_id="read", usage={}),
            ]
        ]
    )
    with pytest.raises(Restart):
        async for _ in ModelToolLoop(client=client, tool_registry=old).run(
            model="deepseek-v4-pro",
            input=[{"role": "user", "content": "Original request\n"}],
            metadata={"run_id": "run"},
            frontier_checkpoint_sink=persist,
        ):
            pass
    saved = store.checkpoint
    assert (
        saved.contract_snapshot.automation_resume_contract_id
        == old.automation_resume_contract_id
    )
    restored = resume(saved.contract_snapshot, new)
    assert restored.tool_snapshot_id == new.snapshot_id
    client = _FakeResponsesClient(
        [
            [
                *assistant_message_events("Completed from saved result."),
                ResponseCompleted(response_id="final", usage={}),
            ]
        ]
    )
    events = [
        event
        async for event in ModelToolLoop(client=client, tool_registry=new).run(
            model="deepseek-v4-pro",
            input=saved.resume_payload(lease_id="new-lease")["prepared_outputs"],
            resume_state=saved.loop_state.to_payload(),
            previous_response_id=saved.previous_response_id,
            continuation_state=saved.continuation_state,
            metadata={"run_id": "run"},
        )
    ]
    assert any(isinstance(event, RuntimeCompleted) for event in events)
    assert reader.calls == ["read-once"]
    assert "100" in str(client.create_calls[0]["input"])


def test_searchable_admitted_tool_change_is_incompatible_even_without_wire_change():
    _old, base = snapshots(Reader())
    hidden = replace(base.tool_defs[1], catalog=ToolCatalogSpec(exposure="searchable"))
    request = replace(
        base.request, enabled_tool_names=frozenset({"read_balance", hidden.name})
    )
    before = compile_tool_execution_snapshot(
        ToolRegistry((base.tool_defs[0], hidden)), request
    )
    after = compile_tool_execution_snapshot(
        ToolRegistry(
            (base.tool_defs[0], replace(hidden, description_builder="Changed contract"))
        ),
        request,
    )
    assert before.provider_tools() == after.provider_tools()
    assert before.automation_resume_contract_id != after.automation_resume_contract_id
    with pytest.raises(AttributionContractError):
        resume(contract(before), after)
