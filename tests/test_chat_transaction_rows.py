from __future__ import annotations

from functools import partial
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from jsonschema import Draft202012Validator

from tests.support.analysis_runtime import CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
from tests.support.vql_commands import command_harness, patch_command_dependency
from vestry.application.services.ledger_commands import support as command_support
from vestry.application.services.proposals import ProposalService
from vestry.application.services.proposals_store import InMemoryProposalStore
from vestry.orchestrator.tool_contract import ToolInputContractError

ACCOUNT = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
CATEGORY = "bbbbbbbb-cccc-dddd-eeee-ffffffffffff"


def row(**changes):
    return {
        "type": "expense",
        "amount": "17.74",
        "currency": "CNY",
        "description": "CSV purchase",
        "date": "2026-07-18",
        "source_account_id": ACCOUNT,
        "category_id": CATEGORY,
        "tags": ["Daily Expenses"],
        "sources": [
            {
                "provider": "wechat",
                "external_id": changes.get("description", "source-001"),
            }
        ],
        **changes,
    }


@pytest.fixture
def runtime(monkeypatch):
    state = SimpleNamespace()
    repo = SimpleNamespace(
        get_account_identities=AsyncMock(
            return_value=[{"id": ACCOUNT, "name": "Cash", "currency_code": "CNY"}]
        ),
        get_categories=AsyncMock(
            return_value=[{"id": CATEGORY, "name": "Food", "type": "expense"}]
        ),
    )
    patch_command_dependency(
        monkeypatch, "LedgerTransactionRepository", lambda **_kw: repo
    )
    state.account_guard = AsyncMock()
    state.category_guard = AsyncMock()
    patch_command_dependency(monkeypatch, "_assert_account_exists", state.account_guard)
    patch_command_dependency(
        monkeypatch, "_assert_category_exists", state.category_guard
    )
    state.writer = AsyncMock(return_value={"success": True})
    state.service = ProposalService(
        store=InMemoryProposalStore(), executors={"create_transaction": state.writer}
    )
    state.create_group = AsyncMock(wraps=state.service.create_group)
    monkeypatch.setattr(state.service, "create_group", state.create_group)
    _, handlers = command_harness(
        state.service, market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    state.propose = handlers["transaction.insert"]
    state.repo = repo
    return state


async def test_1457_rows_use_one_catalog_and_existing_approval_gate(runtime):
    items = [row(description=f"CSV row {i}") for i in range(1457)]
    result = await runtime.propose({"rows": items}, session_id="chat", actor="actor")
    group = result["proposal_group"]
    assert len(group["items"]) == 1457
    runtime.repo.get_account_identities.assert_awaited_once()
    runtime.repo.get_categories.assert_awaited_once()
    runtime.account_guard.assert_awaited_once()
    runtime.category_guard.assert_awaited_once()
    runtime.writer.assert_not_awaited()
    approved = await runtime.service.approve_all(
        group["group_id"], actor="actor", expected_version=group["version"]
    )
    assert approved.status == "approved"
    assert runtime.writer.await_count == 1457
    assert runtime.writer.call_args.args[0]["amount"] == "17.74"
    await runtime.service.approve_all(
        group["group_id"], actor="actor", expected_version=group["version"]
    )
    assert runtime.writer.await_count == 1457


async def test_adjustment_rows_preserves_semantics_without_posting(runtime):
    item = row(
        category_id=None,
        tags=[],
        exclude_from_budget=True,
        exclude_from_ei=True,
        sources=[
            {
                "provider": "bank",
                "external_id": "balance-1",
                "record_kind": "balance_adjustment",
            }
        ],
    )
    items = [item]
    result = await runtime.propose({"rows": items}, session_id="chat", actor="actor")
    payload = result["proposal_group"]["items"][0]["current_revision"]["payload"]
    assert payload["sources"][0]["record_kind"] == "balance_adjustment"
    assert payload["category_id"] is None and payload["tags"] == []
    assert payload["exclude_from_budget"] and payload["exclude_from_ei"]
    runtime.writer.assert_not_awaited()


@pytest.mark.parametrize(
    "changes",
    [
        {"amount": "NaN"},
        {"amount": "-1"},
        {"date": "not-a-date"},
        {"description": ""},
        {"idempotency_key": "injected-key"},
        {"entry_kind": "purchase"},
        {"fx_rate_source": "injected-source"},
        {"fx_gain_loss_amount": "10"},
        {"fx_gain_loss_currency": "HKD"},
        {"journal_entry_id": "injected-journal"},
        {"reference_fx_rate": "1"},
        {"reference_fx_rate_source": "injected-source"},
        {"source_id": "injected-source"},
        {"source_type": "goal"},
        {"unknown": True},
    ],
)
async def test_invalid_last_row_does_not_publish_partial_batch(runtime, changes):
    items = [row() for _ in range(1000)] + [row(**changes)]
    with pytest.raises(ToolInputContractError) as rejected:
        await runtime.propose({"rows": items}, session_id="chat", actor="actor")
    assert rejected.value.cause.errors()[0]["loc"][:2] == ("rows", 1000)
    runtime.repo.get_account_identities.assert_not_awaited()
    runtime.repo.get_categories.assert_not_awaited()
    runtime.create_group.assert_not_awaited()
    runtime.writer.assert_not_awaited()


@pytest.mark.parametrize("field", ["idempotency_key", "entry_kind", "fx_rate_source"])
def test_published_proposal_schema_separates_direct_write_metadata(field):
    from vestry.application.services.ledger_commands.approval_catalog import (
        resolve_proposal_command,
    )
    from vestry.application.services.ledger_commands.contracts import TransactionInsert
    from vestry.presentation.schemas.transactions import TransactionCreateRequest

    schema = resolve_proposal_command("transaction", "insert").describe()["parameters"]
    validator = Draft202012Validator(schema)
    example = row()
    example["transaction_date"] = example.pop("date")
    example["transaction_type"] = example.pop("type")
    parameters = {"rows": [example]}
    validator.validate(parameters)
    parameters["rows"][0][field] = "synthetic-value"
    assert not validator.is_valid(parameters)
    for value in (None, "synthetic-value"):
        direct = TransactionInsert.model_validate({"rows": [row(**{field: value})]})
        assert getattr(direct.rows[0], field) == value
        rest_input = row(**{field: value})
        rest_input.pop("sources")
        rest = TransactionCreateRequest.model_validate(rest_input)
        assert getattr(rest, field) == value


@pytest.mark.parametrize("field", ["idempotency_key", "entry_kind", "fx_rate_source"])
@pytest.mark.parametrize("value", [None, "synthetic-private-value"])
async def test_scheduler_rejects_internal_fields_before_handler_and_allows_repair(
    runtime, monkeypatch, field, value
):
    from vestry.attribution.run import AttributionRun
    from vestry.orchestrator import tool_scheduler
    from vestry.orchestrator.tool_policy import PermissionDecision
    from vestry.orchestrator.tool_runtime_handlers import build_runtime_tool_handlers
    from vestry.orchestrator.tool_runtime_state import ToolRuntimeState
    from vestry.orchestrator.tools.vql import make_vql_proposal_tool

    tool = make_vql_proposal_tool(
        CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER, runtime.service
    )
    handlers = build_runtime_tool_handlers(
        custom_tool_handlers={tool.name: tool.handler},
        tool_defs=(tool,),
        attribution_run=AttributionRun.open(run_id="run-9q", session_id="chat"),
        intent_actor_id="actor",
    )
    log = Mock()
    monkeypatch.setattr(tool_scheduler, "logger", log)
    call = tool_scheduler.BufferedToolCall(
        index=0,
        call_id="invalid-proposal",
        wire_tool_name=tool.name,
        effective_tool_name=tool.name,
        tool_ref=tool.tool_ref,
        arguments={
            "domain": "transaction",
            "action": "insert",
            "parameters": {"rows": [row(**{field: value})]},
        },
        tool_def=tool,
        handler=handlers[tool.name],
        permission=PermissionDecision.allow(),
    )
    result = await tool_scheduler.ToolSchedulerV2(
        tool_runtime_state=ToolRuntimeState()
    ).execute_turn((call,), session_id="chat")
    event = next(
        e for e in result.events if isinstance(e, tool_scheduler.SchedulerToolResult)
    )
    outcome = event.outcome
    assert outcome.kind.value == "input_rejected"
    assert outcome.execution_state.value == "not_started"
    assert outcome.side_effect_state.value == "none"
    assert outcome.response_action.value == "repair_call"
    assert outcome.details["validation_path"] == f"$.parameters.rows[0].{field}"
    assert outcome.details["validation_keyword"] == "extra_forbidden"
    assert "synthetic-private-value" not in str(event.output)
    log.error.assert_not_called()
    completed = [
        c for c in log.info.call_args_list if c.args[0] == "tool_invocation_completed"
    ]
    assert len(completed) == 1
    assert completed[0].kwargs["stage"] == "input_validation"
    runtime.repo.get_account_identities.assert_not_awaited()
    runtime.create_group.assert_not_awaited()
    runtime.writer.assert_not_awaited()

    repaired = await runtime.propose(
        {"rows": [row(sources=[])]}, session_id="chat", actor="actor"
    )
    group = repaired["proposal_group"]
    payload = group["items"][0]["current_revision"]["payload"]
    assert payload["idempotency_key"].startswith("proposal:transaction:")
    for _ in range(2):
        await runtime.service.approve_all(
            group["group_id"], actor="actor", expected_version=group["version"]
        )
    runtime.writer.assert_awaited_once()
    assert (
        runtime.writer.call_args.args[0]["idempotency_key"]
        == payload["idempotency_key"]
    )


async def test_explicit_input_contract_and_uncapped_rows(runtime):
    with pytest.raises(ToolInputContractError) as rejected:
        await runtime.propose(
            {"rows": [row()], "items_artifact": {}}, session_id="chat", actor="actor"
        )
    assert rejected.value.cause.errors()[0]["type"] == "extra_forbidden"
    assert rejected.value.cause.errors()[0]["loc"] == ("items_artifact",)
    items = [row(description=f"row-{i}") for i in range(10001)]
    result = await runtime.propose({"rows": items}, session_id="chat", actor="actor")
    assert len(result["proposal_group"]["items"]) == 10001
    runtime.repo.get_account_identities.assert_awaited_once()
    runtime.repo.get_categories.assert_awaited_once()
    runtime.writer.assert_not_awaited()


async def test_source_identity_survives_new_batches_and_manual_rows_use_native_insert(
    runtime,
):
    items = [row()]
    first = await runtime.propose({"rows": items}, session_id="chat", actor="actor")
    second = await runtime.propose({"rows": items}, session_id="chat", actor="actor")
    a = first["proposal_group"]["items"][0]["current_revision"]["payload"]
    b = second["proposal_group"]["items"][0]["current_revision"]["payload"]
    assert "idempotency_key" not in a and "idempotency_key" not in b
    assert a["sources"][0] == b["sources"][0]
    assert a["sources"][0]["provider"] == "wechat"
    assert a["sources"][0]["external_id"] == "source-001"
    missing = row()
    missing.pop("sources")
    items = [missing]
    manual = await runtime.propose({"rows": items}, session_id="chat", actor="actor")
    assert len(manual["proposal_group"]["items"]) == 1


async def test_approval_reuses_reference_reads_but_next_request_revalidates(runtime):
    normalizer = partial(
        command_support._normalize_transaction_payload,
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
    )
    runtime.service._payload_normalizers["create_transaction"] = normalizer
    items = [row(description=f"row-{i}") for i in range(100)]
    result = await runtime.propose({"rows": items}, session_id="chat", actor="actor")
    group = result["proposal_group"]
    runtime.repo.get_account_identities.reset_mock()
    runtime.repo.get_categories.reset_mock()
    runtime.account_guard.reset_mock()
    runtime.category_guard.reset_mock()
    await runtime.service.approve_all(
        group["group_id"], actor="actor", expected_version=group["version"]
    )
    runtime.repo.get_account_identities.assert_awaited_once()
    runtime.repo.get_categories.assert_awaited_once()
    runtime.account_guard.assert_awaited_once()
    runtime.category_guard.assert_awaited_once()
    await normalizer(group["items"][0]["current_revision"]["payload"])
    assert runtime.repo.get_account_identities.await_count == 2
    assert runtime.account_guard.await_count == 2


@pytest.mark.parametrize("missing", [{"category_id": None}, {"tags": []}, {"tags": ["food"]}])
async def test_incomplete_expense_cannot_create_a_proposal(runtime, missing):
    with pytest.raises(ToolInputContractError) as rejected:
        await runtime.propose(
            {"rows": [row(**missing)]}, session_id="chat", actor="actor"
        )
    assert "requires" in str(rejected.value.cause)
    runtime.create_group.assert_not_awaited()
    runtime.writer.assert_not_awaited()


@pytest.mark.parametrize("automatic", [False, True])
async def test_transaction_proposal_survives_event_history_and_protocol(
    runtime, automatic
):
    from tests.test_assistant_publication_lifecycle import _collector
    from tests.test_chat_protocol_tool_result_projection import _TurnControl
    from vestry.orchestrator.tool_outcome import ToolOutcome
    from vestry.orchestrator.tools.vql import make_vql_proposal_tool
    from vestry.runtime.chat_protocol import ChatProtocolProjector
    from vestry.runtime.chat_run_events import ChatRunEventRecord, ChatRunEventStore
    from vestry.runtime.json_types import thaw_json_value
    from vestry.runtime.loop.model_loop import RuntimeToolEnd
    from vestry.runtime.turn_coordinator import _proposal_groups_from_events

    if automatic:
        await runtime.service.set_approval_mode(actor="actor", mode="approve_for_me")
    result = await runtime.propose({"rows": [row()]}, session_id="chat", actor="actor")
    group = result["proposal_group"]
    assert group["status"] == ("approved" if automatic else "pending")
    assert runtime.writer.await_count == int(automatic)
    tool = make_vql_proposal_tool(None, runtime.service)
    context, collector = _collector()
    collector._tool_end(
        RuntimeToolEnd(
            call_id="proposal-call",
            tool_name=tool.name,
            is_native=False,
            summary=result["summary"],
            output=result,
            outcome=ToolOutcome.succeeded_result(tool_name=tool.name, output=result),
            duration_ms=1,
            tool_def=tool,
        )
    )
    event = next(e for e in context.emitter.events if e.event == "tool_result")
    assert thaw_json_value(event.output)["proposal_group"] == group
    assert _proposal_groups_from_events([event]) == [group]
    control = _TurnControl()
    await ChatProtocolProjector(control).project(
        ChatRunEventRecord(
            global_seq=2,
            run_id=event.run_id,
            session_id="chat",
            user_id="actor",
            seq=event.sequence,
            item_kind="emitted_event",
            event=ChatRunEventStore._event_payload(event),
        ),
        user_id="actor",
        thread_id="chat",
    )
    assert len(control.writes) == 1
    item = control.writes[0].payload["item"]
    assert item["type"] == "dynamicToolCall" and item["tool"] == "vql_propose"
    assert item["output"]["proposal_group"] == group
    assert collector._tool_results[-1].proposal_group_id == group["group_id"]
