from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from tests.test_tools_registry_golden import _build_registry
from tests.vql.test_domain_protocol import materialize
from vestry.application.services.vql_commands import build_command_executor
from vestry.attribution.anchors import result_anchor
from vestry.orchestrator.tool_policy import (
    ToolPermissionContext,
    build_default_tool_policy_engine,
)
from vestry.orchestrator.tool_pool import ToolPoolRequest, is_tool_admitted
from vestry.runtime.loop.execution import _compile_answer_for_delivery
from vestry.vql.contracts import Write
from vestry.vql.observation_storage import observation_records


@pytest.fixture
def dinner_command():
    return {
        "domain": "transaction",
        "action": "insert",
        "parameters": {
            "rows": [
                {
                    "type": "expense",
                    "source_account_id": "A1",
                    "category_id": "dining",
                    "tags": ["Daily Expenses"],
                    "date": "2026-10-14",
                    "description": "Dinner",
                    "amount": "100",
                    "currency": "HKD",
                }
            ]
        },
    }


def test_native_catalog_owns_executable_parameters_without_approval_overrides():
    from vestry.application.services.ledger_commands.approval_catalog import (
        resolve_proposal_command,
    )
    from vestry.application.services.ledger_commands.catalog import COMMAND_DEFINITIONS
    from vestry.application.services.ledger_commands.contracts import PaymentWrite

    executor = build_command_executor(None)
    definitions = {(d.domain, d.action): d for d in COMMAND_DEFINITIONS}
    assert executor.commands.keys() == definitions.keys()
    for identity, definition in definitions.items():
        assert executor.commands[identity].parameters is definition.parameters
        assert not hasattr(definition, "prepare_method")
        assert not hasattr(definition, "write_parameters")
        command = executor.commands[identity]
        for result in (command, *command.results.values()):
            assert set(result.default_columns) <= result.columns.keys(), identity
    payment = definitions["payment", "pay_statement"]
    assert payment.parameters is PaymentWrite
    assert "scope_fingerprint" not in payment.parameters.model_fields
    proposal = resolve_proposal_command("payment", "pay_statement")
    assert "source_result_id" in proposal.parameters.model_fields
    assert "scope_fingerprint" not in proposal.parameters.model_fields
    assert proposal.meaning == payment.meaning


@pytest.mark.asyncio
async def test_committed_write_uses_same_result_and_evidence_as_query(dinner_command):
    executor = build_command_executor(None)
    calls = []
    committed = []

    @asynccontextmanager
    async def commit(args):
        calls.append(args)
        yield {
            "items": [
                {
                    "transaction_id": "tx",
                    "journal_entry_id": "journal",
                    "amount": "100",
                    "currency": "HKD",
                    "transaction_date": "2026-10-14",
                    "description": "Dinner",
                    "category": "Dining",
                }
            ],
            "query_scope": {"ledger_id": "L1", "as_of": "2026-10-14"},
        }
        committed.append(True)

    executor.commands["transaction", "insert"] = replace(
        executor.commands["transaction", "insert"],
        execute=commit,
    )
    result = await executor.execute({"commands": [dinner_command]})
    assert len(calls) == 1 and result["committed"] is True
    assert committed == [True]
    snapshot, model = materialize(result)
    assert model["committed"] is True
    answer = _compile_answer_for_delivery(
        draft=result_anchor(model["items"]["written"]["ref"]),
        snapshot=snapshot,
        visibility="user",
    )
    assert len(answer.document.blocks[0].rows) == 1
    assert (
        len({b.evidence_id for e in answer.attribution.edges for b in e.bindings}) == 4
    )
    assert "Dining" in answer.document.plain_text


@pytest.mark.asyncio
async def test_failed_commit_returns_no_receipt(dinner_command):
    executor = build_command_executor(None)

    @asynccontextmanager
    async def fail(_args):
        yield {
            "items": [],
            "query_scope": {"ledger_id": "L1", "as_of": "2026-10-14"},
        }
        raise RuntimeError("transaction rolled back")

    executor.commands["transaction", "insert"] = replace(
        executor.commands["transaction", "insert"],
        execute=fail,
    )
    with pytest.raises(RuntimeError, match="rolled back"):
        await executor.execute({"commands": [dinner_command]})


@pytest.mark.asyncio
async def test_result_failure_rolls_back_before_commit(dinner_command):
    executor = build_command_executor(None)
    events = []

    @asynccontextmanager
    async def write(_args):
        events.append("write")
        try:
            yield {"items": [], "query_scope": {"ledger_id": "L1"}}
        except Exception:
            events.append("rollback")
            raise
        else:
            events.append("commit")

    def invalid_evidence(_data):
        raise ValueError("source evidence cannot be constructed")

    executor.commands["transaction", "insert"] = replace(
        executor.commands["transaction", "insert"],
        execute=write,
        extractors=(invalid_evidence,),
    )
    with pytest.raises(ValueError, match="source evidence"):
        await executor.execute({"commands": [dinner_command]})
    assert events == ["write", "rollback"]


@pytest.mark.asyncio
async def test_source_rows_use_batch_writer_and_return_typed_journal_evidence(
    monkeypatch,
):
    from vestry.application.services import vql_commands as module
    from vestry.application.services.ledger_commands.context import (
        command_request_scope,
    )
    from vestry.application.services.ledger_commands.service import LedgerCommandService

    events = []
    session = object()

    @asynccontextmanager
    async def transaction():
        events.append("begin")
        yield session
        events.append("commit")

    class Writer:
        def __init__(self, _ledger=None, **_kwargs):
            pass

        async def _resolve_ledger_id(self, received_session):
            assert received_session is session
            return "ledger"

        async def create_many(self, rows, *, session, ledger_id):
            assert ledger_id == "ledger" and session is not None
            assert rows[0]["type"] == "expense"
            assert rows[0]["amount"] == Decimal("17.74")
            assert rows[0]["sources"][0]["external_id"] == "row-1"
            events.append("write")
            return SimpleNamespace(
                rows=[
                    SimpleNamespace(
                        id="tx",
                        journal_entry_id="journal",
                        account_id="account",
                        counter_account_id=None,
                        type="expense",
                        entry_kind="purchase",
                        tags=rows[0]["tags"],
                        exclude_from_budget=False,
                        exclude_from_ei=False,
                        category_id=rows[0]["category_id"],
                        category_snapshot={"name": "Food", "path": "Dining / Food"},
                        amount=Decimal("17.74"),
                        currency="CNY",
                        date=date(2026, 10, 15),
                        description="Dinner",
                        notes="Original source notes",
                    )
                ],
                sources=[],
                fx_by_journal_entry={},
            )

    monkeypatch.setattr(module, "session_scope", transaction)
    monkeypatch.setattr(module, "LedgerTransactionModule", Writer)
    monkeypatch.setattr(
        LedgerCommandService,
        "prepare_validated",
        AsyncMock(
            side_effect=AssertionError("Native write entered proposal preparation")
        ),
    )
    with command_request_scope(session_id="chat", actor="actor"):
        result = await module.build_command_executor(None).execute(
            {
                "commands": [
                    {
                        "domain": "transaction",
                        "action": "insert",
                        "parameters": {
                            "rows": [
                                {
                                    "type": "expense",
                                    "amount": "17.74",
                                    "source_account_id": "account",
                                    "category_id": "category",
                                    "tags": ["Daily Expenses"],
                                    "date": "2026-10-15",
                                    "description": "Dinner",
                                    "currency": "CNY",
                                    "sources": [
                                        {
                                            "provider": "bank",
                                            "external_id": "row-1",
                                        }
                                    ],
                                }
                            ]
                        },
                    }
                ]
            }
        )

    LedgerCommandService.prepare_validated.assert_not_awaited()
    assert events == ["begin", "write", "commit"]
    assert result["committed"] is True
    assert result["items"]["written"]["scope"]["ledger_id"] == "ledger"
    snapshot, model = materialize(result)
    amount = next(e for e in snapshot.evidence if e.locator.endswith("items.0.amount"))
    assert amount.quantity.decimal_value == Decimal("17.74")
    assert amount.quantity.currency == "CNY"
    assert amount.metadata["source_record_key"] == "tx"
    assert amount.metadata["journal_entry_id"] == "journal"
    answer = _compile_answer_for_delivery(
        draft=result_anchor(model["items"]["written"]["ref"]),
        snapshot=snapshot,
        visibility="user",
    )
    assert (
        "Food" in answer.document.plain_text
        and "17.74 CNY" in answer.document.plain_text
    )


def test_unlimited_write_has_no_proposal_or_approval():
    registry = _build_registry()
    definition = next(t for t in registry.tool_defs if t.name == "vql_write")
    assert not is_tool_admitted(definition, ToolPoolRequest(mode="chat"))
    request = ToolPoolRequest(mode="chat", unlimited=True)
    assert is_tool_admitted(definition, request)
    assert definition.display.interaction_kind == "none"
    decision = build_default_tool_policy_engine().evaluate(
        ToolPermissionContext(
            call_id="write",
            tool_name=definition.name,
            arguments={},
            tool_def=definition,
            request_ctx=request,
        )
    )
    assert decision.decision == "allow"


def test_native_command_catalog_covers_history_without_proposal_preparation():
    from vestry.application.services.ledger_commands.execution import (
        LedgerCommandExecutor,
    )
    from vestry.application.services.vql_commands import build_command_executor

    executor = build_command_executor(None)
    assert ("ledger", "repair_history") in executor.commands
    assert hasattr(LedgerCommandExecutor, "ledger_repair_history")
    for command in executor.commands.values():
        schema = command.parameters.model_json_schema()
        if command.domain != "ledger":
            assert "preview_ref" not in schema.get("properties", {})
        assert "Proposal" not in command.parameters.__name__


@pytest.mark.asyncio
async def test_proposal_and_direct_write_resolve_the_same_native_operands():
    from copy import deepcopy

    from tests.support.vql_publication import NativeRuntime
    from tests.vql.test_domain_protocol import engine
    from vestry.orchestrator.tools.vql import (
        make_vql_proposal_tool,
        make_vql_read_tools,
    )
    from vestry.orchestrator.vql_runtime import write_reference_value

    runtime = NativeRuntime(engine(n=1)[0])
    query_tool, _ = make_vql_read_tools(runtime.engine, None)
    selected = query_tool.runtime.prepare_arguments(
        {"domain": "transaction", "columns": ["account_id", "amount"], "limit": 1},
        runtime.context,
    )
    result = await query_tool.handler(selected.handler_arguments)
    (source,) = result["items"]["selected"]["rows"]
    arguments = {
        "domain": "transaction",
        "action": "insert",
        "parameters": {
            "rows": [
                {
                    "type": "expense",
                    "date": "2026-10-19",
                    "description": "Bound expense",
                    "category_id": "dining",
                    "tags": ["Daily Expenses"],
                    "currency": "HKD",
                }
            ]
        },
        "bindings": {
            "/rows/0/source_account_id": source["account_id"]["ref"],
            "/rows/0/amount": source["amount"]["ref"],
        },
    }
    original = deepcopy(arguments)
    _, _, direct = build_command_executor(None).bind(
        Write.model_validate(arguments),
        lambda ref: write_reference_value(ref, runtime.context),
    )
    tool = make_vql_proposal_tool(None, None)
    from vestry.orchestrator.tool_invocation import validate_tool_arguments

    prepared = await tool.runtime.prepare_arguments(
        validate_tool_arguments(tool, arguments), runtime.context
    )
    proposal = prepared.handler_arguments["parameters"]
    # The direct row also has execution-only fields. Compare every shared field.
    (proposal_row,) = proposal.rows
    (direct_row,) = direct.rows
    assert proposal_row.model_dump() == direct_row.model_dump(
        include=set(type(proposal_row).model_fields)
    )
    assert all(
        value is None
        for value in direct_row.model_dump(
            exclude=set(type(proposal_row).model_fields)
        ).values()
    )
    assert str(proposal.rows[0].amount) == "1"
    assert proposal.rows[0].source_account_id == "a1"
    assert arguments == original == prepared.snapshot_arguments


@pytest.mark.asyncio
async def test_receipt_references_original_values_with_lossless_member_addresses():
    from uuid import uuid4

    from vestry.application.services.ledger_commands.receipts import receipt_fields
    from vestry.attribution.source_locator import resolve_source_locator_context

    executor = build_command_executor(None)
    original = executor.commands["goal", "transition"]
    raw = {
        "a.b": Decimal("1.20"),
        "": 42,
        "bracket]": Decimal("2.30"),
        "slash/~": "kept",
    }

    @asynccontextmanager
    async def commit(_args):
        results = [{"action": "goal.transition", "result": raw}]
        yield {"results": results, "fields": receipt_fields(results)}

    executor.commands["goal", "transition"] = replace(original, execute=commit)
    bundle = await executor.execute(
        {
            "commands": [
                {
                    "domain": "goal",
                    "action": "transition",
                    "parameters": {"goal_id": str(uuid4()), "to_state": "paused"},
                }
            ]
        }
    )
    data = bundle["sources"][0]["data"]
    assert all("value" not in field for field in data["fields"])
    assert data["results"][0]["result"] == {
        "a.b": "1.20",
        "": 42,
        "bracket]": "2.30",
        "slash/~": "kept",
    }
    for row in bundle["items"]["written"]["rows"]:
        for path in row["cells"].values():
            resolve_source_locator_context(bundle, path)
    assert sorted(
        o["numeric_value"]
        for o in observation_records(bundle)
        if o.get("numeric_value") is not None and o["locator"].startswith("sources.")
    ) == ["1.20", "2.30", "42"]


@pytest.mark.parametrize(
    "unlimited,entry,excluded",
    [
        (True, "vql_write", "vql_propose"),
        (False, "vql_propose", "vql_write"),
    ],
)
def test_fresh_chat_exposes_only_the_admitted_mutation(unlimited, entry, excluded):
    from vestry.orchestrator.tool_pool import compile_tool_execution_snapshot
    from vestry.orchestrator.tool_runtime_state import ToolRuntimeState
    from vestry.runtime.loop.model_loop import ModelToolLoop

    snapshot = compile_tool_execution_snapshot(
        _build_registry().registry,
        request=ToolPoolRequest(mode="chat", unlimited=unlimited),
    )
    state = ToolRuntimeState()
    loop = ModelToolLoop(client=None, tool_registry=snapshot, tool_runtime_state=state)
    exposed = loop._resolved_tools().function_names
    assert entry in exposed and excluded not in exposed


@pytest.mark.parametrize("count", [1, 2])
def test_write_validates_command_shape_after_projecting_activity_title(
    dinner_command, count
):
    from pydantic import ValidationError
    from vestry.orchestrator.tool_invocation import validate_tool_arguments
    from vestry.vql.contracts import MutationProgram

    definition = _build_registry().registry.get("vql_write")
    assert "activity_title" in definition.render_tool()["parameters"]["properties"]
    schema = definition.render_tool()["parameters"]
    assert schema["required"] == ["commands", "activity_title"]
    assert set(schema["properties"]) == {"commands", "outputs", "activity_title"}
    command = {"commands": [{**dinner_command, "name": f"row{i}"} for i in range(count)]}
    args = validate_tool_arguments(
        definition,
        {
            **command,
            "activity_title": "记录午餐",
        },
    )
    assert args == command
    request = MutationProgram.model_validate(args)
    assert [item.action for item in request.commands] == [dinner_command["action"]] * count
    for invalid in (dinner_command, {"commands": []}, {**command, **dinner_command}):
        with pytest.raises(ValidationError):
            MutationProgram.model_validate(invalid)
    with pytest.raises(ValidationError) as exc:
        MutationProgram.model_validate({**args, "unknown": True})
    assert [e["loc"][-1] for e in exc.value.errors()] == ["unknown"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "unlimited,expected", [(True, "vql_write"), (False, "vql_propose")]
)
async def test_command_description_identifies_the_chat_tool(unlimited, expected):
    from tests.vql.test_domain_protocol import engine
    from vestry.orchestrator.tools.vql import make_vql_read_tools

    _, describe = make_vql_read_tools(engine(n=1)[0], build_command_executor(None))
    context = SimpleNamespace(
        invocation=SimpleNamespace(unlimited=unlimited),
        declares={expected}.__contains__,
    )
    prepared = describe.runtime.prepare_arguments(
        {"domain": "transaction", "action": "insert"}, context
    )
    result = await describe.handler(prepared.handler_arguments)
    assert result["tools"] == {"commands": expected}
    assert "transaction.insert" in result["commands"]

    context.declares = {"vql_describe"}.__contains__
    prepared = describe.runtime.prepare_arguments({"domain": "transaction"}, context)
    restricted = await describe.handler(prepared.handler_arguments)
    assert restricted["tools"] == {}
    assert "transaction.insert" in restricted["commands"]
