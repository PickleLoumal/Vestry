from __future__ import annotations

import asyncio
import json
import os
import struct
from contextlib import nullcontext

import pytest

from tests.support.vql_database import relational_session
from tests.support.vql_publication import NativeRuntime
from vestry.analysis_runtime.ledger_bridge import LedgerExecutionBridge
from vestry.vql.observation_storage import observation_records


async def exchange(bridge, payload):
    """Exercise the real framed request handler without a network socket."""
    reader = asyncio.StreamReader()
    request = json.dumps(payload).encode()
    reader.feed_data(struct.pack("!Q", len(request)) + request)
    reader.feed_eof()

    class Writer:
        def __init__(self):
            self.data = b""

        def write(self, data):
            self.data += data

        async def drain(self):
            pass

        def close(self):
            pass

        async def wait_closed(self):
            pass

    writer = Writer()
    await bridge._handle(reader, writer)
    return json.loads(writer.data[8:])


async def test_python_client_retains_error_details_without_printing_them(monkeypatch):
    from vestry.orchestrator.tool_contract import ToolInputRepairError
    from vestry.vql.sdk.ledger_client import VQLError, query

    details = {
        "errors": [
            {"loc": ["queries", 0, "parameters", "period"], "type": "string_type"}
        ]
    }

    async def execute(_program):
        raise ToolInputRepairError("period must be a string", details=details)

    bridge = LedgerExecutionBridge(domain_query=execute)
    monkeypatch.setenv("VESTRY_LEDGER_SOCKET", await bridge.start())
    try:
        with pytest.raises(VQLError) as raised:
            await asyncio.to_thread(
                query, {"queries": [{"domain": "transaction", "view": "default"}]}
            )
        assert str(raised.value) == "period must be a string"
        assert raised.value.error_type == "ToolInputRepairError"
        assert raised.value.details == details
        assert bridge.activity[0].targets == ("transaction.default",)
        assert bridge.activity[0].completed is False
        assert bridge.activity[0].queries == ()
        assert bridge.results == []
        assert bridge.errors == [
            {
                "type": "ToolInputRepairError",
                "message": "period must be a string",
                "details": details,
            }
        ]
    finally:
        await bridge.close()


@pytest.mark.asyncio
async def test_database_failure_returns_driver_diagnostic_and_logs_complete_exception(
    monkeypatch,
):
    from sqlalchemy.exc import ProgrammingError

    from vestry.analysis_runtime import ledger_bridge

    failure = ProgrammingError(
        "SELECT large_native_relation",
        {"rows": ["original source"] * 2000},
        ValueError("could not identify an equality operator for type json"),
    )
    recorded = []

    class Log:
        def exception(self, event):
            import sys

            recorded.append((event, sys.exception()))

    monkeypatch.setattr(ledger_bridge, "logger", Log())

    async def execute(_program):
        raise failure

    bridge = LedgerExecutionBridge(domain_query=execute)
    response = await exchange(bridge, {"operation": "vql", "program": {}})
    assert response["error"]["message"] == str(failure.orig)
    assert response["error"]["type"] == "ProgrammingError"
    assert "rows" not in json.dumps(response)
    assert recorded == [("vql_database_execution_failed", failure)]
    assert recorded[0][1].params["rows"] == ["original source"] * 2000


@pytest.mark.asyncio
async def test_vql_returns_complete_typed_cells_and_retains_host_proofs():
    from tests.vql.test_domain_protocol import engine

    service, calls = engine(n=2000)
    runtime = NativeRuntime(service)
    bridge = LedgerExecutionBridge(domain_query=runtime.query)
    response = await exchange(
        bridge,
        {
            "operation": "vql",
            "program": {"queries": [{"name": "tx", "domain": "transaction"}]},
        },
    )
    assert len(calls) == 1
    assert len(response["items"]["tx"]["rows"]) == 2000
    exported = await runtime.result(response["items"]["tx"]["result_id"])
    assert len(exported["rows"]) == 2000
    assert exported["rows"][-1]["amount"]["value"] == "2000"
    assert len(calls) == 1
    from pydantic import TypeAdapter

    from vestry.vql.sdk.ledger_client import RuntimeResult, _decode_result

    TypeAdapter(RuntimeResult).validate_python(
        _decode_result(json.loads(json.dumps(response)))
    )
    assert response["items"]["tx"]["row_count"]["value"] == "2000"
    assert "source_paths" not in response["items"]["tx"]
    assert runtime.proofs[0].canonical_payload["items"]["tx"]["source_paths"]
    assert "bundle" not in bridge.results[0]
    assert len(bridge.results) == 1
    assert bridge.activity[0].completed is True
    observations = runtime.run.freeze().evidence
    root = next(o for o in observations if o.metadata.get("vql_result"))
    count = next(o for o in observations if o.locator.endswith(".row_count"))
    assert count.metadata["count_source_locator"] == "items.tx.rows"
    assert all(
        p.startswith("sources.")
        for row in root.metadata["vql_result"]["rows"]
        for p in row["cells"].values()
    )


async def test_runtime_field_definitions_survive_real_bridge_factoring_and_reuse():
    from dataclasses import replace

    from tests.vql.test_domain_protocol import engine, extractor, restored_rows
    from vestry.query_session import QuerySession, query_session_scope
    from vestry.vql.catalog import Catalog
    from vestry.vql.engine import DomainQueryEngine

    service, calls = engine(n=2000, currencies=["HKD", "USD"])

    def extract(data):
        return [
            observation.model_copy(
                update={
                    "calculation_method": "Posted cash flow; transfers excluded",
                    "temporal_scope": "2026-10",
                    "semantic_role": "observation",
                    "metadata": {"respect_ei_exclusion": True},
                }
            )
            for observation in extractor(data)
        ]

    relation = replace(
        service.catalog.resolve("transaction", "default"), extractors=(extract,)
    )
    runtime = NativeRuntime(
        DomainQueryEngine(Catalog([relation]), session_scope=relational_session)
    )
    bridge = LedgerExecutionBridge(domain_query=runtime.query)
    request = {
        "operation": "vql",
        "program": {"queries": [{"name": "tx", "domain": "transaction"}]},
    }
    with query_session_scope(QuerySession(), "ledger"):
        first = await exchange(bridge, request)
        second = await exchange(bridge, request)
        exported = await runtime.result(first["items"]["tx"]["result_id"])
    assert len(calls) == 1
    assert first["items"] == second["items"]
    dataset = exported
    assert dataset["columns"]["amount"]["evidence"]["definition"] == (
        "Posted cash flow; transfers excluded"
    )
    for index, row in enumerate(restored_rows({"items": {"tx": exported}}, "tx")):
        context = row["amount"]
        assert context["definition"] == "Posted cash flow; transfers excluded"
        assert context["temporal_scope"] == "2026-10"
        assert context["respect_ei_exclusion"] is True
        assert context["unit"] == ("HKD" if index % 2 == 0 else "USD")
        assert "definition" not in row["description"]
    assert len(observation_records(runtime.proofs[0].canonical_payload)) > 2000


async def test_code_reuses_owned_result_before_tool_receipt_without_another_read():
    from decimal import Decimal

    from tests.vql.test_domain_protocol import engine
    from vestry.query_session import QuerySession, query_session_scope

    service, calls = engine()
    runtime = NativeRuntime(service)
    bridge = LedgerExecutionBridge(domain_query=runtime.query)
    session = QuerySession()
    with query_session_scope(session, "owner-ledger"):
        first = await exchange(
            bridge,
            {
                "operation": "vql",
                "program": {"queries": [{"name": "tx", "domain": "transaction"}]},
            },
        )
        request = {
            "operation": "vql",
            "program": {
                "reuse": [
                    {
                        "name": "saved",
                        "result_id": first["items"]["tx"]["result_id"],
                    }
                ],
                "views": [
                    {
                        "name": "total",
                        "source": "saved",
                        "aggregates": [
                            {"name": "amount", "op": "sum", "field": "amount"},
                        ],
                    }
                ],
            },
        }
        second = await exchange(bridge, request)
        exported = await runtime.result(
            next(iter(second["items"].values()))["result_id"]
        )
    assert Decimal(exported["rows"][0]["amount"]["value"]) == Decimal("10")
    assert len(calls) == 1
    assert (
        first["items"]["tx"]["result_id"]
        == runtime.bundles[0]["items"]["tx"]["result_id"]
    )
    assert first["items"]["tx"]["row_count"]["value"] == "4"
    with query_session_scope(session, "another-ledger"):
        rejected = await exchange(bridge, request)
    assert "Unknown VQL result_id" in rejected["error"]["message"]
    assert len(calls) == 1


@pytest.mark.parametrize("writable", [False, True])
async def test_native_catalog_describes_executable_contracts_without_financial_reads(
    writable,
):
    from vestry.presentation.dependencies.providers import (
        get_analysis_workspace_service,
    )

    bridge = LedgerExecutionBridge(
        domain_write=object() if writable else None,
        domain_catalog=get_analysis_workspace_service()._domain_catalog,
    )
    index = await exchange(bridge, {"operation": "vql_catalog"})
    assert index["protocol"] == "vql/1"
    unknown = await exchange(
        bridge, {"operation": "vql_catalog", "domain": "subscriptions"}
    )
    domains = {
        op["domain"]
        for op in (*index["relations"].values(), *index["commands"].values())
    }
    assert unknown["error"]["message"] == (
        "Unknown VQL domain 'subscriptions'. Available domains: "
        + ", ".join(sorted(domains))
    )
    if not writable:
        assert "account.insert" not in index["commands"]
        assert index["relations"]
        for domain, action in [("subscription", "change"), ("transaction", "insert")]:
            described = await exchange(
                bridge,
                {
                    "operation": "vql_catalog",
                    "domain": domain,
                    "action": action,
                },
            )
            command = described["commands"][f"{domain}.{action}"]
            assert command["execution"] == "proposal"
            assert command["tool"] == "vql_propose"
            assert command["parameters"]["properties"]
            rejected = await exchange(
                bridge,
                {
                    "operation": "vql_write",
                    "program": {"domain": domain, "action": action},
                },
            )
            assert (
                rejected["error"]["message"] == "Direct writes require Unlimited mode"
            )
        assert bridge.results == []

        return
    assert {
        "account",
        "category",
        "goal",
        "installment",
        "subscription",
        "transaction",
    } <= {entry["domain"] for entry in index["commands"].values()}
    assert [
        entry["action"]
        for entry in index["commands"].values()
        if entry["domain"] == "account"
    ] == ["insert", "reconcile", "change"]
    described = await exchange(
        bridge, {"operation": "vql_catalog", "domain": "account"}
    )
    assert {entry["domain"] for entry in described["relations"].values()} == {"account"}
    assert "account.default" in described["relations"]
    assert set(described["commands"]) == {
        "account.insert",
        "account.reconcile",
        "account.change",
    }
    insert = await exchange(
        bridge, {"operation": "vql_catalog", "domain": "account", "action": "insert"}
    )
    insert = insert["commands"]["account.insert"]
    assert insert["parameters"]["required"] == ["rows"]
    assert insert["parameters"]["properties"]["rows"]["type"] == "array"
    row_ref = insert["parameters"]["properties"]["rows"]["items"]["$ref"]
    row = insert["parameters"]["$defs"][row_ref.removeprefix("#/$defs/")]
    assert "name" in row["properties"]
    assert insert["meaning"]
    schema = await exchange(bridge, {"operation": "vql_catalog", "schema": "result"})
    assert schema["error"]["type"] == "TypeError"
    assert "schema" in schema["error"]["message"]
    assert "returns" not in insert
    assert bridge.results == []


@pytest.mark.asyncio
async def test_coding_bridge_reuses_read_sources_until_a_native_write():
    from contextlib import asynccontextmanager

    from tests.vql.test_domain_protocol import engine
    from vestry.query_session import QuerySession, query_session_scope
    from vestry.vql.catalog import Command
    from vestry.vql.commands import CommandExecutor
    from vestry.vql.engine import DomainQueryEngine
    from vestry.vql.parameters import Parameters

    service, calls = engine()
    coding_engine = DomainQueryEngine(service.catalog, session_scope=relational_session)

    @asynccontextmanager
    async def commit(_args):
        yield {"items": [], "query_scope": {"ledger_id": "L1"}}

    commands = CommandExecutor(
        [
            Command(
                domain="transaction",
                action="insert",
                producer="transaction.insert",
                parameters=Parameters,
                execute=commit,
                extractors=(),
                rows="items",
                keys=("id",),
                meaning="committed rows",
                columns={},
                default_columns=(),
            )
        ],
        transaction_scope=nullcontext,
    )
    runtime = NativeRuntime(coding_engine)

    async def write(program):
        return await runtime.publish(await commands.execute(program), program)

    bridge = LedgerExecutionBridge(domain_query=runtime.query, domain_write=write)
    plan = {"queries": [{"name": "tx", "domain": "transaction"}]}
    with query_session_scope(QuerySession(), "actor-ledger"):
        await service.execute(plan)
        response = await exchange(bridge, {"operation": "vql", "program": plan})
        assert "error" not in response
        assert len(calls) == 1
        assert runtime.bundles[0]["reads"]["reused"] == 1
        response = await exchange(
            bridge,
            {
                "operation": "vql_write",
                "program": {
                    "domain": "transaction",
                    "action": "insert",
                    "parameters": {},
                },
            },
        )
        assert response["committed"] is True
        await service.execute(plan)
        assert len(calls) == 2


@pytest.mark.asyncio
async def test_failed_command_is_not_retried_or_published():
    calls = []

    async def fail(program):
        calls.append(program)
        raise ValueError("transaction rolled back")

    bridge = LedgerExecutionBridge(domain_write=fail)
    response = await exchange(bridge, {"operation": "vql_write", "program": {}})
    assert response == {
        "error": {
            "type": "ValueError",
            "message": "transaction rolled back",
            "details": {},
        }
    }
    assert calls == [{}]
    assert not bridge.results


@pytest.mark.asyncio
async def test_native_catalog_query_is_metadata_not_a_financial_result():
    from tests.vql.test_domain_protocol import engine
    from vestry.vql.catalog import describe_catalog

    service, calls = engine()
    runtime = NativeRuntime(service)
    bridge = LedgerExecutionBridge(
        domain_query=runtime.query,
        domain_catalog=lambda *, writable, **kwargs: describe_catalog(  # noqa: ARG005
            service.catalog, (), **kwargs
        ),
    )
    result = await exchange(bridge, {"operation": "vql_catalog"})
    assert result["relations"]
    assert "result_index" not in result
    assert not bridge.results
    assert not calls
    result = await exchange(
        bridge,
        {
            "operation": "vql",
            "program": {"queries": [{"name": "t", "domain": "transaction"}]},
        },
    )
    assert result["items"]["t"]["row_count"]["value"] == "4"
    assert len(bridge.results) == 1


@pytest.mark.asyncio
async def test_coding_calls_share_evidence_identity_with_independent_source_replay():
    from tests.vql.test_domain_protocol import engine
    from vestry.attribution.compiler import AnswerAttributor
    from vestry.attribution.posthoc_verification import verify_answer_snapshot
    from vestry.query_session import QuerySession, query_session_scope

    service, calls = engine()
    runtime = NativeRuntime(service, run_id="bridge-reuse")
    refs = []
    with query_session_scope(QuerySession(), "ledger"):
        for _ in range(2):
            bridge = LedgerExecutionBridge(domain_query=runtime.query)
            for _ in range(2):
                data = await exchange(
                    bridge,
                    {
                        "operation": "vql",
                        "program": {
                            "queries": [{"name": "records", "domain": "transaction"}]
                        },
                    },
                )
                table = data["items"]["records"]
                exported = await runtime.result(table["result_id"])
                refs.append([row["amount"]["ref"] for row in exported["rows"]])
            assert all("bundle" not in receipt for receipt in bridge.results)
    assert len(calls) == len(runtime.proofs) == 1
    assert len(refs) == 4
    assert all(ref == refs[0] for ref in refs)
    answer = AnswerAttributor.compile_results(
        references=(table["ref"],), evidence=runtime.run.freeze()
    )
    replay = verify_answer_snapshot(
        answer, interaction_id="bridge-reuse", source_snapshots=tuple(runtime.proofs)
    )
    assert replay.status == "passed", [
        (e.evidence_id, e.reason_codes) for e in replay.evidence if e.status != "passed"
    ]


async def test_failed_e1_export_path_is_removed():
    from vestry.vql.sdk import ledger_client

    assert not hasattr(ledger_client, "materialize")
    response = await exchange(
        LedgerExecutionBridge(), {"operation": "vql_export", "result_id": "retired"}
    )
    assert "error" in response


async def test_invalid_plan_reports_native_error_without_publishing_raw_query_labels():
    from vestry.orchestrator.vql_runtime import prepare_vql

    async def execute(program):
        return await prepare_vql(program, None, engine=None)

    bridge = LedgerExecutionBridge(domain_query=execute)
    for malformed in ({"queries": [{"view": {"name": "cards"}}]}, {"queries": 23}):
        response = await exchange(bridge, {"operation": "vql", "program": malformed})
        assert response["error"]["message"].startswith("Invalid VQL plan: queries")
    operations = [(entry.operation, entry.queries) for entry in bridge.activity]
    assert operations == [("query", ())]


async def test_detail_schema_sample_and_explicit_export(monkeypatch):
    """The SDK must select sample members before native capture or proof publication."""
    from dataclasses import replace
    from decimal import Decimal

    from sqlalchemy import Integer, func, literal_column, select

    from tests.vql.test_domain_protocol import engine
    from vestry.attribution.tool_evidence import EvidenceObservation
    from vestry.vql.catalog import Catalog, describe_catalog
    from vestry.vql.native_plan import NativeSource
    from vestry.vql.sdk.ledger_client import VQLError, describe, query, read, sample

    def ids(payload):
        return [
            EvidenceObservation(
                source="ledger",
                kind="metric",
                label="Row ID",
                display_value=str(row["id"]),
                numeric_value=Decimal(row["id"]),
                unit="count",
                locator=f"items.{i}.id",
            )
            for i, row in enumerate(payload["items"])
        ]

    engine_, _ = engine()
    source_calls = []
    captures = []

    def capture(rows):
        captures.append(len(rows))
        return {"items": rows}

    async def source(_parameters):
        source_calls.append(True)
        number = literal_column("n", Integer)
        statement = select(number.label("id")).select_from(
            func.generate_series(1, 4074).alias("n")
        )
        return NativeSource(statement, ("id",), capture)

    engine_.catalog = Catalog(
        [
            replace(
                engine_.catalog.resolve("transaction"),
                execute=source,
                detail_output=True,
                keys=("id",),
                columns={"id": {"type": "integer"}},
                default_columns=("id",),
                extractors=(ids,),
            )
        ]
    )
    runtime = NativeRuntime(engine_)
    bridge = LedgerExecutionBridge(
        domain_query=runtime.query,
        domain_catalog=lambda **kw: describe_catalog(
            engine_.catalog, (), **{k: v for k, v in kw.items() if k != "writable"}
        ),
    )
    monkeypatch.setenv("VESTRY_LEDGER_SOCKET", await bridge.start())
    raw = {"queries": [{"name": "t", "domain": "transaction"}], "outputs": ["t"]}
    try:
        schema = await asyncio.to_thread(describe, "transaction", "default")
        assert "id" in schema["relations"]["transaction.default"]["columns"]
        with pytest.raises(VQLError, match="sample"):
            await asyncio.to_thread(query, raw)
        with pytest.raises(VQLError, match="Unbounded detail"):
            await asyncio.to_thread(read, "transaction", columns=["id"])
        assert source_calls == [] and runtime.proofs == []
        table = await asyncio.to_thread(sample, "transaction", limit=2, columns=["id"])
        assert table["row_count"].value == len(table["rows"]) == 2
        assert captures == [2]
        assert all(row["id"].ref for row in table["rows"])
        assert len(observation_records(runtime.bundles[-1])) < 12
        selected = await asyncio.to_thread(
            sample,
            "transaction",
            limit=2,
            columns=["id"],
            where=[{"field": "id", "op": "le", "value": 20}],
            order_by=[{"field": "id", "descending": True}],
        )
        assert [row["id"].value for row in selected["rows"]] == [20, 19]
        assert captures[-1] == 2
        empty = await asyncio.to_thread(sample, "transaction", limit=0)
        assert empty["row_count"].value == 0 and captures[-1] == 0
        count = await asyncio.to_thread(
            query,
            {
                **raw,
                "views": [
                    {
                        "name": "counted",
                        "source": "t",
                        "aggregates": [{"name": "n", "op": "count"}],
                    }
                ],
                "outputs": ["counted"],
            },
        )
        assert count["items"]["counted"]["rows"][0]["n"].value == 4074
        complete = await asyncio.to_thread(
            query,
            {"queries": [{**raw["queries"][0], "all_rows": True}], "outputs": ["t"]},
        )
        assert complete["items"]["t"]["row_count"].value == 4074
    finally:
        await bridge.close()


@pytest.mark.skipif(
    not os.getenv("VESTRY_TEST_POSTGRES_DSN"), reason="Requires isolated PostgreSQL"
)
async def test_closing_bridge_cancels_active_database_request_before_waiting_for_client():
    """A socket waiting for its query cannot close before that query is cancelled."""
    from sqlalchemy import text

    backend_pid = asyncio.get_running_loop().create_future()
    cancelled = asyncio.Event()

    async def execute(program):
        async with relational_session() as db:
            backend_pid.set_result(await db.scalar(text("SELECT pg_backend_pid()")))
            try:
                await db.execute(text("SELECT pg_sleep(30)"))
            except asyncio.CancelledError:
                cancelled.set()
                raise

    bridge = LedgerExecutionBridge(domain_query=execute)
    socket = await bridge.start()
    reader, writer = await asyncio.open_unix_connection(socket)
    message = json.dumps({"operation": "vql", "program": {}}).encode()
    writer.write(struct.pack("!Q", len(message)) + message)
    await writer.drain()
    try:
        async with asyncio.timeout(5):
            pid = await backend_pid
            async with relational_session() as observer:
                while not await observer.scalar(
                    text(
                        "SELECT EXISTS (SELECT 1 FROM pg_stat_activity WHERE pid=:pid "
                        "AND state='active' AND query='SELECT pg_sleep(30)')"
                    ),
                    {"pid": pid},
                ):
                    await observer.rollback()
                    await asyncio.sleep(0.01)
        await asyncio.wait_for(bridge.close(), 2)
        assert cancelled.is_set() and not bridge.tasks
        assert await reader.read() == b""
    finally:
        writer.close()
        await writer.wait_closed()
        await bridge.close()
