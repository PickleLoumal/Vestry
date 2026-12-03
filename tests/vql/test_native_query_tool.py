from decimal import Decimal

import pytest

from tests.support.vql_publication import NativeRuntime
from tests.vql.test_domain_protocol import engine
from vestry.orchestrator.runtime_context import set_runtime_identity
from vestry.orchestrator.tool_contract import ToolInputRepairError
from vestry.orchestrator.tools.vql import make_vql_read_tools


@pytest.mark.asyncio
async def test_native_query_filters_groups_and_reuses_owned_result_without_reread():
    query_engine, reads = engine()
    query, _ = make_vql_read_tools(query_engine, None)
    native = NativeRuntime(query_engine)

    async def execute(args):
        prepared = query.runtime.prepare_arguments(args, native.context)
        return await query.handler(prepared.handler_arguments)

    result = await execute(
        {
            "domain": "transaction",
            "where": [{"field": "amount", "op": "gt", "value": 2}],
            "group_by": ["currency"],
            "aggregates": [{"name": "spent", "op": "sum", "field": "amount"}],
        }
    )
    model = query.results.model_projector(result)
    table = model["items"]["selected"]
    amount = table["rows"][0]["spent"]
    assert Decimal(amount["value"]) == 7
    assert (
        native.run.reference_index()
        .evidence_for_reference(amount["ref"])
        .quantity.canonical_unit
        == "HKD"
    )
    assert "proof_refs" not in model and result["proof_refs"]
    assert "rows" not in query.results.event_projector(result)["items"]["selected"]

    reuse = await execute(
        {
            "program": {
                "reuse": [{"name": "summary", "result_id": table["result_id"]}],
                "views": [
                    {"source": "summary", "name": "reused", "columns": ["spent"]}
                ],
            }
        }
    )
    assert Decimal(reuse["items"]["reused"]["rows"][0]["spent"]["value"]) == 7
    assert len(reads) == 1


@pytest.mark.asyncio
async def test_native_query_rejects_unselected_source_and_mixed_program_before_read():
    query_engine, reads = engine()
    query, _ = make_vql_read_tools(query_engine, None)
    with (
        set_runtime_identity(
            user_id="u", session_id="s", suggestion_sources=frozenset({"memory"})
        ),
        pytest.raises(PermissionError, match="Ledger is not selected"),
    ):
        prepared = query.runtime.prepare_arguments(
            {"domain": "transaction", "limit": 1}, None
        )
        await query.handler(prepared.handler_arguments)
    with pytest.raises(ToolInputRepairError, match="Pass program alone"):
        query.runtime.prepare_arguments({"program": {}, "limit": 1}, None)
    assert reads == []


@pytest.mark.asyncio
async def test_native_preview_preserves_complete_reuse_and_respects_turn_budget(
    tmp_path,
):
    from vestry.orchestrator.tool_result_store import (
        FileToolResultStore,
        prepare_tool_result,
    )

    query_engine, reads = engine(n=30)
    query, _ = make_vql_read_tools(query_engine, None)
    native = NativeRuntime(query_engine)

    async def execute(args):
        prepared = query.runtime.prepare_arguments(args, native.context)
        return await query.handler(prepared.handler_arguments)

    result = await execute(
        {"domain": "transaction", "all_rows": True, "columns": ["transaction_id"]}
    )
    table = result["items"]["selected"]
    assert int(table["row_count"]["value"]) == 30
    assert len(table["rows"]) == table["rows_previewed"] < 30

    store = FileToolResultStore(base_dir=tmp_path)
    delivery = prepare_tool_result(
        call_id="preview",
        tool_name=query.name,
        output=result,
        tool_def=query,
        tool_result_store=store,
        tool_runtime_state=None,
        session_id="s",
        aggregate_budget_chars=2000,
        summary="Ledger query",
    )
    assert delivery.model_char_count <= 2000 and delivery.reference is not None
    fetched = store.fetch(
        session_id="s",
        reference_id=delivery.reference.reference_id,
        select_path="items.selected.result_id",
        view="full",
    )
    assert fetched["value"] == table["result_id"]

    match = await execute(
        {
            "program": {
                "reuse": [{"name": "all", "result_id": table["result_id"]}],
                "views": [
                    {
                        "name": "matched",
                        "source": "all",
                        "where": [{"field": "transaction_id", "value": "t29"}],
                    }
                ],
            }
        }
    )
    rows = match["items"]["matched"]["rows"]
    assert [row["transaction_id"]["value"] for row in rows] == ["t29"]
    assert len(reads) == 1
