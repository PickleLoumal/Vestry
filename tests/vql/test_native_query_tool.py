from decimal import Decimal

import pytest

from tests.support.vql_publication import NativeRuntime
from tests.vql.test_domain_protocol import engine
from vestry.orchestrator.runtime_context import set_runtime_identity
from vestry.orchestrator.tool_contract import ToolInputRepairError
from vestry.orchestrator.tools.vql import make_vql_read_tools


@pytest.mark.asyncio
async def test_native_and_python_goal_reads_use_the_catalog_projection(monkeypatch):
    from tests.support.vql_database import relational_session
    from vestry.application.services.vql import build_catalog
    from vestry.orchestrator.vql_runtime import prepare_vql
    from vestry.vql.engine import DomainQueryEngine
    from vestry.vql.sdk import ledger_client

    service = DomainQueryEngine(build_catalog(None), session_scope=relational_session)
    tool, _ = make_vql_read_tools(service, None)
    sent = []

    def capture(operation, *, program):
        assert operation == "vql"
        sent.append(program)
        return {"items": {"selected": {}}}

    monkeypatch.setattr(ledger_client, "_request", capture)
    for columns in (None, ["definition.title", "definition.priority"]):
        selection = {} if columns is None else {"columns": columns}
        ledger_client.read("goal", **selection)
        native = tool.runtime.prepare_arguments({"domain": "goal", **selection}, None)
        for program in (native.handler_arguments["program"], sent.pop()):
            query = (await prepare_vql(program, None, engine=service)).handler_arguments["query"]
            assert query.program.views[0].columns == (columns or ["definition.title", "lifecycle_state"])
            (read,) = query.plan.reads
            assert read.relation.execute.source_kind(read.parameters, read.fields) == "relation"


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
    assert delivery.model_char_count <= 2000
    assert delivery.reference is None
    assert delivery.model_output["items"]["selected"]["result_id"] == table["result_id"]
    assert "proof_refs" not in delivery.model_output
    assert delivery.event_output["proof_refs"] == result["proof_refs"]
    assert not list(tmp_path.rglob("*.json"))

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


@pytest.mark.parametrize("writer", [False, True])
def test_exhausted_budget_keeps_every_native_result_and_commit_receipt(
    tmp_path, writer
):
    from vestry.orchestrator.tool_result_store import (
        FileToolResultStore,
        prepare_tool_result,
    )
    from vestry.orchestrator.tool_runtime_state import ToolRuntimeState
    from tests.test_tools_registry_golden import _build_registry

    tool = _build_registry().registry.get("vql_write" if writer else "vql_query")

    def item(name):
        return dict(
            result_id=name,
            answer_token=f"[Result](result:{name})",
            row_count={"value": "1"},
            availability="available",
            coverage="complete",
            rows=[{"value": "10"}],
            scope={},
            relation={},
            grain=[],
            columns={"value": {}},
        )

    source = dict(
        protocol="vql/1",
        items={name: item(name) for name in ("one", "two")},
        proof_refs=["owned-proof"],
    )
    if writer:
        source["committed"] = True
    state = ToolRuntimeState()
    prepared = prepare_tool_result(
        call_id="batch",
        tool_name=tool.name,
        output=source,
        tool_def=tool,
        tool_result_store=FileToolResultStore(base_dir=tmp_path),
        tool_runtime_state=state,
        session_id="session",
        aggregate_budget_chars=0,
        summary="Batch",
    )
    assert prepared.event_output is source
    assert prepared.reference is None and state.reference_for_call("batch") is None
    assert not list(tmp_path.rglob("*.json"))
    model = prepared.model_output
    assert {name: item["result_id"] for name, item in model["items"].items()} == {
        "one": "one",
        "two": "two",
    }
    assert {name: item["table_token"] for name, item in model["items"].items()} == {
        name: item["answer_token"] for name, item in source["items"].items()
    }
    assert all("answer_token" not in table for table in model["items"].values())
    assert all(not value["rows"] for value in model["items"].values())
    assert "proof_refs" not in model
    if writer:
        assert model["committed"] is True


def test_preview_metrics_share_space_with_large_detail_without_losing_citations():
    from vestry.orchestrator.tools.vql import native_vql_preview

    def item(name, rows):
        return {
            "result_id": name,
            "table_token": f"[result:{name}]",
            "row_count": {"value": str(len(rows))},
            "availability": "available",
            "coverage": "complete",
            "scope": {"scope_kind": "named_metric", "inputs": ["x" * 9000]},
            "rows": rows,
            "relation": {},
            "grain": [],
            "columns": {"value": {}},
        }

    def cell(i):
        return {
            "value": {
                "value": str(i),
                "ref": f"v{i}",
                "datatype": "decimal",
                "answer_token": f"[{i}](value:v{i})",
            }
        }

    detail = item("detail", [cell(i) for i in range(20)])
    detail.update(
        scope={"operators": [{"limit": 20}]}, relation={"domain": "transaction"}
    )
    metrics = {f"metric{i}": item(f"metric{i}", [cell(i)]) for i in range(16)}
    output = {"protocol": "vql/1", "items": {"detail": detail, **metrics}}
    preview = native_vql_preview(output)
    for name, metric in metrics.items():
        assert preview["items"][name]["rows"] == metric["rows"]
    selected = preview["items"]["detail"]
    assert selected["scope"] == detail["scope"]
    assert selected["fields"] == ["value"]
    assert selected["rows"] == detail["rows"][: selected["rows_previewed"]]


@pytest.mark.asyncio
async def test_journal_seals_catalog_and_preview_and_stores_only_the_owned_proof():
    from vestry.orchestrator.tool_pool import ToolRegistry
    from vestry.orchestrator.tool_runtime_handlers import build_runtime_tool_handlers
    from vestry.runtime.durable_intent import NullDurableIntentCheckpointStore

    query_engine, _ = engine()
    runtime = NativeRuntime(query_engine)
    registry = ToolRegistry(tool_defs=make_vql_read_tools(query_engine, None))
    handlers = build_runtime_tool_handlers(
        custom_tool_handlers=registry.handlers,
        tool_defs=registry.tool_defs,
        registry=registry,
        attribution_run=runtime.run,
        intent_store=NullDurableIntentCheckpointStore(),
        intent_user_id="user",
        intent_session_id=runtime.run.session_id,
        intent_run_id=runtime.run.run_id,
        intent_lease_id="test-lease",
        snapshot_user_id="user",
        source_snapshot_sink=runtime.persist,
        source_snapshot_resolver=runtime.resolve,
    )
    schema = await handlers["vql_describe"](
        {"domain": "transaction", "view": "default"}, call_id="describe"
    )
    assert schema.succeeded
    assert "transaction.default" in schema.canonical_payload()["relations"]
    assert runtime.proofs == []

    reply = await handlers["vql_query"](
        {"domain": "transaction", "columns": ["amount"], "limit": 1}, call_id="read"
    )
    assert reply.succeeded
    output = reply.canonical_payload()
    assert len(output["items"]["selected"]["rows"]) == 1
    assert len(runtime.proofs) == 1
    proof = runtime.proofs[0]
    assert proof.tool_name == "vql"
    assert [ref["call_id"] for ref in output["proof_refs"]] == [proof.call_id]


@pytest.mark.asyncio
async def test_native_read_declaration_and_planner_agree_on_source_and_selection():
    from jsonschema import Draft202012Validator

    from vestry.application.services.vql import build_domain_engine
    from vestry.orchestrator.tool_contract import ExecutionMode
    from vestry.orchestrator.tool_invocation import (
        ToolInvocationResolutionError,
        validate_tool_arguments,
    )
    from vestry.orchestrator.tool_runtime_handlers import _tool_failure_outcome
    from vestry.orchestrator.vql_runtime import prepare_vql
    from vestry.runtime.provider_tool_projection import project_provider_tools

    service = build_domain_engine(None)
    tool = make_vql_read_tools(service, None)[0]
    (wire,) = project_provider_tools(
        "deepseek", [tool.render_tool()]
    ).mutable_declarations()
    validator = Draft202012Validator(wire["parameters"])
    fields = wire["parameters"]["properties"]["columns"]["description"]
    for domain in ("account", "transaction"):
        relation = service.catalog.resolve(domain)
        expected = dict.fromkeys((*relation.keys, *relation.default_columns))
        assert f"{domain}({', '.join(expected)})" in fields
    with pytest.raises(ToolInvocationResolutionError, match=r"\$\.domain"):
        validate_tool_arguments(tool, {"parameters": {"currency": "HKD"}})
    with pytest.raises(
        ToolInvocationResolutionError, match=r"\$\.deliver"
    ) as misplaced:
        validate_tool_arguments(
            tool,
            {
                "program": {"queries": [{"name": "tx", "domain": "transaction"}]},
                "deliver": {"fields": ["ending_cash"], "language": "zh"},
            },
        )
    assert "$.domain" not in str(misplaced.value)
    source = {"domain": "financial", "view": "expense_categories"}
    named = {"name": "data", **source}
    graph = {
        "queries": [named],
        "views": [{"name": "amounts", "source": "data", "columns": ["amount"]}],
    }
    for args in (
        {},
        {**source, "program": graph},
        {"program": source},
        {"program": {"queries": [{**named, "columns": ["amount"]}]}},
    ):
        assert not validator.is_valid({**args, "activity_title": "核对支出"})
        with pytest.raises(ToolInvocationResolutionError) as rejected:
            validate_tool_arguments(tool, args)
        diagnostic = rejected.value.outcome(tool.name).telemetry_preview(duration_ms=0)
        assert diagnostic["validation_keyword"] and diagnostic[
            "validation_path"
        ].startswith("$")

    for selection in (
        {"domain": "financial", "view": "projection"},
        {"revise": {"changes": [{"name": "home", "value": 50, "unit": "HKD/day"}]}},
        {"program": graph},
    ):
        args = {**selection, "final_answer": True}
        validator.validate({**args, "activity_title": "核对结余"})
        prepared = tool.runtime.prepare_arguments(
            validate_tool_arguments(tool, args), None
        )
        assert prepared.snapshot_arguments == args
        assert "final_answer" not in prepared.handler_arguments
        assert "final_answer" not in dict(prepared.handler_arguments["program"])

    for args in (source, {"program": graph}):
        assert validator.is_valid({**args, "activity_title": "核对支出"})
        prepared = tool.runtime.prepare_arguments(
            validate_tool_arguments(tool, args), None
        )
        await prepare_vql(prepared.handler_arguments["program"], None, engine=service)

    for args, loc, expected in (
        (
            {"parameters": {"private_merchant": "private value"}},
            "$.parameters",
            "accepted parameters",
        ),
        (
            {
                "where": [
                    {"field": "transaction_date", "op": "gte", "value": "2026-11-01"}
                ]
            },
            "$.where[0].field",
            "parameters.start_date",
        ),
    ):
        with pytest.raises(ToolInputRepairError, match=expected) as rejected:
            await prepare_vql({**source, **args}, None, engine=service)
        outcome = _tool_failure_outcome(
            tool.name, rejected.value, execution_mode=ExecutionMode.READ
        )
        diagnostic = outcome.telemetry_preview(duration_ms=1)
        assert diagnostic["validation_path"] == loc
        assert diagnostic["validation_keyword"] in {"unknown_field", "extra_forbidden"}
        assert "private" not in str(diagnostic) and "2026-11" not in str(diagnostic)
