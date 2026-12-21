"""The acceptance harness must observe failures hidden by successful shells."""

import asyncio
from dataclasses import replace
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, text

from scripts.vql_runtime_capture import capture_runtime, summarize_trace
from tests.analysis_runtime.test_ledger_bridge import exchange
from tests.support.vql_publication import NativeRuntime
from tests.vql.test_domain_protocol import engine
from vestry.analysis_runtime.ledger_bridge import LedgerExecutionBridge
from vestry.query_session import QuerySession, query_session_scope
from vestry.vql.catalog import Catalog
from vestry.vql.engine import DomainQueryEngine
from vestry.vql.observation_storage import pack_observations
from vestry.vql.receipts import PublishedResult


@pytest.mark.asyncio
async def test_native_trace_captures_swallowed_errors_reuse_and_failed_sql(tmp_path):
    service, reads = engine()
    original_init = LedgerExecutionBridge.__init__
    original_capture = DomainQueryEngine._capture
    database = create_engine("sqlite://")
    producer = service.catalog.resolve("transaction")

    async def read(parameters):
        with database.connect() as connection:
            connection.execute(text("select :private"), {"private": "never-in-trace"})
        return await producer.execute(parameters)

    service.catalog = Catalog([replace(producer, execute=read)])
    program = {"queries": [{"name": "tx", "domain": "transaction"}]}
    with capture_runtime(tmp_path), query_session_scope(QuerySession(), "ledger"):
        runtime = NativeRuntime(service)
        bridge = LedgerExecutionBridge(domain_query=runtime.query)
        for _ in range(2):
            result = await exchange(bridge, {"operation": "vql", "program": program})
            count = result["items"]["tx"]["row_count"]
            assert Decimal(count["value"]) == 4
            assert (
                runtime.run.reference_index()
                .evidence_for_reference(count["ref"])
                .quantity.decimal_value
                == 4
            )
        bad = await exchange(
            bridge,
            {
                "operation": "vql",
                "program": {
                    "queries": [
                        {"name": "tx", "domain": "transaction", "view": "unknown"}
                    ]
                },
            },
        )
        # The framed bridge catches this exception; its caller can still exit0.
        assert "Unknown VQL relation" in bad["error"]["message"]

        async def sql_failure(_):
            with database.connect() as connection:
                connection.execute(text("select * from missing_table"))

        failing = LedgerExecutionBridge(domain_query=sql_failure)
        assert "error" in await exchange(failing, {"operation": "vql", "program": {}})

    assert LedgerExecutionBridge.__init__ is original_init
    assert DomainQueryEngine._capture is original_capture
    report = summarize_trace(tmp_path / "unscoped.jsonl")
    assert report["stages"]["query"] == {"success": 2, "error": 2}
    assert report["stages"]["source"] == {"success": 1}
    assert report["stages"]["sql"] == {"success": 1, "error": 1}
    assert summarize_trace(tmp_path / "native-test.jsonl")["stages"][
        "evidence_extract"
    ] == {"success": 1}
    assert len(reads) == 1
    assert "never-in-trace" not in (tmp_path / "unscoped.jsonl").read_text()
    # Listener cleanup is real: ordinary SQL cannot extend the saved trace.
    before = (tmp_path / "unscoped.jsonl").read_bytes()
    with database.connect() as connection:
        connection.execute(text("select 1"))
    assert (tmp_path / "unscoped.jsonl").read_bytes() == before
    database.dispose()


@pytest.mark.asyncio
async def test_sql_audit_distinguishes_bound_values_without_recording_them(tmp_path):
    database = create_engine("sqlite://")

    async def execute(_):
        with database.connect() as connection:
            for value in (
                "first-private-value",
                "second-private-value",
                "first-private-value",
            ):
                connection.execute(text("select :value"), {"value": value})
        return PublishedResult(
            bundle={"items": {}, "outputs": [], "observations": pack_observations([])},
            references={},
            proof_refs=(),
        )

    with capture_runtime(tmp_path):
        bridge = LedgerExecutionBridge(domain_query=execute)
        assert "error" not in await exchange(
            bridge, {"operation": "vql", "program": {}}
        )
    report = summarize_trace(tmp_path / "unscoped.jsonl")
    assert report["repeated_sql"]["observed_executions"] == 3
    assert report["repeated_sql"]["distinct_bound_statements"] == 2
    assert report["repeated_sql"]["repeated_executions"] == 1
    assert "private-value" not in (tmp_path / "unscoped.jsonl").read_text()
    database.dispose()


@pytest.mark.asyncio
async def test_cancelled_native_operation_is_not_reported_as_success(tmp_path):
    entered = asyncio.Event()

    async def blocked(_program):
        entered.set()
        await asyncio.Event().wait()

    with capture_runtime(tmp_path):
        bridge = LedgerExecutionBridge(domain_query=blocked)
        task = asyncio.create_task(
            exchange(bridge, {"operation": "vql", "program": {}})
        )
        await entered.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    report = summarize_trace(tmp_path / "unscoped.jsonl")
    assert report["stages"] == {"query": {"cancelled": 1}}
    assert report["failures"][0]["error_type"] == "CancelledError"
