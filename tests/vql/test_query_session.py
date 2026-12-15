import asyncio
from contextlib import nullcontext

import pytest

from tests.support.vql_results import result_contract
from tests.vql.test_domain_protocol import engine, materialize, restored_rows
from vestry.attribution.run import AttributionRun
from vestry.orchestrator.tool_contract import ExecutionMode, ToolDef, ToolRuntimeSpec
from vestry.orchestrator.tool_pool import ToolPoolRequest
from vestry.orchestrator.tool_runtime_handlers import build_runtime_tool_handlers
from vestry.query_session import QuerySession, query_session_scope, writing_scope


@pytest.mark.asyncio
async def test_different_plans_share_source_and_preserve_field_provenance():
    service, calls = engine()
    with query_session_scope(QuerySession(), ("actor", "ledger", "2026-10-15")):
        first = await service.execute(
            {"queries": [{"name": "first", "domain": "transaction"}]}
        )
        second = await service.execute(
            {
                "queries": [{"name": "again", "domain": "transaction"}],
                "views": [
                    {"name": "amounts", "source": "again", "columns": ["amount"]}
                ],
                "outputs": ["amounts"],
            }
        )
    assert len(calls) == 1
    assert first["reads"] == {"executed": 1, "reused": 0}
    assert second["reads"] == {"executed": 0, "reused": 1}
    assert first["sources"] == second["sources"]
    snapshot, projected = materialize(second)
    assert len(projected["items"]["amounts"]["rows"]) == 4
    assert len([e for e in snapshot.evidence if e.quantity]) >= 4


@pytest.mark.asyncio
async def test_scope_run_and_write_boundaries_do_not_reuse_stale_data():
    service, calls = engine()
    session = QuerySession()
    query = {"queries": [{"name": "tx", "domain": "transaction"}]}
    for scope in ("actor-a", "actor-b", "actor-a"):
        with query_session_scope(session, scope):
            await service.execute(query)
    assert len(calls) == 2
    with query_session_scope(session, "actor-a"):
        with writing_scope():
            await service.execute(query)
        await service.execute(query)
        await service.execute(query)
    assert len(calls) == 4
    with query_session_scope(QuerySession(), "actor-a"):
        await service.execute(query)
    assert len(calls) == 5


@pytest.mark.asyncio
async def test_concurrent_waiter_cancellation_keeps_other_read_alive():
    session = QuerySession()
    entered = asyncio.Event()
    complete = asyncio.Event()
    calls = 0

    async def source():
        nonlocal calls
        calls += 1
        entered.set()
        await complete.wait()
        return {"amount": "7.00"}

    first = asyncio.create_task(session.read("same", source))
    await entered.wait()
    second = asyncio.create_task(session.read("same", source))
    await asyncio.sleep(0)
    first.cancel()
    with pytest.raises(asyncio.CancelledError):
        await first
    complete.set()
    assert await second == ({"amount": "7.00"}, True)
    assert calls == 1


@pytest.mark.asyncio
async def test_failed_reads_are_not_retained():
    session = QuerySession()
    calls = 0

    async def fail():
        nonlocal calls
        calls += 1
        raise ValueError("unavailable")

    for _ in range(2):
        with pytest.raises(ValueError, match="unavailable"):
            await session.read("same", fail)
    assert calls == 2


@pytest.mark.asyncio
async def test_runtime_shares_reads_and_invalidates_both_reuse_layers_after_write():
    service, calls = engine()
    definition = result_contract(service)

    async def write(_):
        return {"committed": True}

    writer = ToolDef(
        name="write",
        handler=write,
        input_schema={"type": "object"},
        runtime=ToolRuntimeSpec(execution_mode=ExecutionMode.EXTERNAL_WRITE),
    )
    handlers = build_runtime_tool_handlers(
        custom_tool_handlers={definition.name: definition.handler, "write": write},
        tool_defs=(definition, writer),
        attribution_run=AttributionRun.open(run_id="session-reads", session_id="test"),
    )
    first = {"queries": [{"name": "tx", "domain": "transaction"}]}
    second = {"queries": [{"name": "different", "domain": "transaction"}]}
    for call, args in (("first", first), ("second", second)):
        outcome = await handlers[definition.name](args, call_id=call)
        assert outcome.kind.value == "succeeded"
    assert len(calls) == 1
    await handlers["write"]({}, call_id="write")
    await handlers[definition.name](first, call_id="after-write")
    assert len(calls) == 2


@pytest.mark.asyncio
async def test_coding_reads_share_capture_until_native_command_writes():
    from contextlib import asynccontextmanager

    from pydantic import BaseModel

    from vestry.vql.catalog import Command
    from vestry.vql.commands import CommandExecutor

    service, calls = engine()

    class Parameters(BaseModel):
        pass

    @asynccontextmanager
    async def insert(_):
        yield {"items": [{"id": "created"}]}

    commands = CommandExecutor(
        [
            Command(
                domain="account",
                action="insert",
                producer="account.insert",
                parameters=Parameters,
                execute=insert,
                extractors=(),
                rows="items",
                keys=("id",),
                meaning="Committed accounts",
                columns={"id": {"type": "string"}},
                default_columns=("id",),
            )
        ],
        transaction_scope=nullcontext,
    )

    async def coding(arguments):
        if arguments["cmd"] == "write":
            await commands.execute(
                {"commands": [{"domain": "account", "action": "insert", "parameters": {}}]}
            )
        else:
            await service.execute(
                {"queries": [{"name": "rows", "domain": "transaction"}]}
            )
        return {"status": "succeeded"}

    definition = ToolDef(
        name="analysis_exec",
        handler=coding,
        input_schema={"type": "object"},
        runtime=ToolRuntimeSpec(execution_mode=ExecutionMode.WORKSPACE_WRITE),
    )
    handlers = build_runtime_tool_handlers(
        custom_tool_handlers={definition.name: coding},
        tool_defs=(definition,),
        attribution_run=AttributionRun.open(run_id="coding", session_id="test"),
        request_ctx=ToolPoolRequest(unlimited=True),
    )
    for call in ("first", "second"):
        result = await handlers["analysis_exec"]({"cmd": "read"}, call_id=call)
        assert result.kind.value == "succeeded"
    assert len(calls) == 1
    result = await handlers["analysis_exec"]({"cmd": "write"}, call_id="write")
    assert result.kind.value == "succeeded"
    for call in ("after-write", "again"):
        result = await handlers["analysis_exec"]({"cmd": "read"}, call_id=call)
        assert result.kind.value == "succeeded"
    assert len(calls) == 2


@pytest.mark.asyncio
async def test_source_capture_and_field_binding_survive_plan_changes(monkeypatch):
    from dataclasses import replace

    import vestry.vql.results as results
    from vestry.attribution.source_locator import resolve_source_locator
    from vestry.vql.catalog import Catalog

    service, calls = engine(n=2000)
    original = service.catalog.resolve("transaction")
    extraction_calls = []
    binding_calls = []
    bind = results._bind_relation

    def extract(data):
        extraction_calls.append(data)
        return original.extractors[0](data)

    def bind_once(*args):
        binding_calls.append(args[0].domain)
        return bind(*args)

    monkeypatch.setattr(results, "_bind_relation", bind_once)
    service.catalog = Catalog(
        [
            replace(original, extractors=(extract,)),
            replace(original, domain="account", producer="accounts"),
        ]
    )
    session = QuerySession()
    with query_session_scope(session, "actor"):
        first = await service.execute(
            {"queries": [{"name": "tx", "domain": "transaction"}]}
        )
        first["items"]["tx"]["columns"]["amount"]["label"] = "caller label"
        second = await service.execute(
            {
                "queries": [
                    {"name": "accounts", "domain": "account"},
                    {"name": "renamed", "domain": "transaction"},
                ],
                "views": [
                    {"name": "values", "source": "renamed", "columns": ["amount"]}
                ],
                "outputs": ["accounts", "values"],
            }
        )
        assert len(calls) == 2
        assert len(extraction_calls) == 1
        assert binding_calls == ["transaction", "account"]
        assert second["items"]["values"]["columns"]["amount"]["label"] == "Amount"
        assert second["sources"][1] is first["sources"][0]
        for row in second["items"]["values"]["rows"]:
            path = row["cells"]["amount"]
            assert path.startswith("sources.1.data.")
            assert resolve_source_locator(second, path)[0] is not None
        snapshot, projected = materialize(second)
        assert len(projected["items"]["values"]["rows"]) == 2000
        assert sum(e.quantity is not None for e in snapshot.evidence) >= 2000
        with writing_scope():
            pass
        await service.execute(
            {"queries": [{"name": "after_write", "domain": "transaction"}]}
        )
    assert len(extraction_calls) == 2
    assert binding_calls == ["transaction", "account", "transaction"]


@pytest.mark.asyncio
async def test_repeated_native_reads_reuse_evidence_and_replay_original_proofs(
    monkeypatch,
):
    from vestry.attribution.compiler import AnswerAttributor
    from vestry.attribution.posthoc_verification import verify_answer_snapshot
    from vestry.attribution.source_snapshot import ToolResultSnapshot

    service, calls = engine(n=2000)
    from vestry.vql.native_plan import NativePlan

    computations = []
    aggregate = NativePlan.view

    def measured(self, operation):
        if operation.aggregates:
            computations.append(1)
        return aggregate(self, operation)

    monkeypatch.setattr(NativePlan, "view", measured)
    run = AttributionRun.open(run_id="vql-test", session_id="vql-session")
    session = QuerySession()
    proofs = []
    counts = []
    amount_refs = []
    with query_session_scope(session, "ledger"):
        for number in range(3):
            bundle = await service.execute(
                {
                    "queries": [{"name": "records", "domain": "transaction"}],
                    "views": [
                        {
                            "name": "total",
                            "source": "records",
                            "aggregates": [
                                {"name": "amount", "field": "amount", "op": "sum"}
                            ],
                        }
                    ],
                    "outputs": ["records", "total"],
                }
            )
            call = f"read-{number}"
            snapshot, projected = materialize(bundle, call_id=call, run=run)
            counts.append(len(snapshot.evidence))
            amount_refs.append(
                [row["amount"]["ref"] for row in restored_rows(projected, "records")]
            )
            proofs.append(
                ToolResultSnapshot.capture(
                    interaction_id="vql-test",
                    user_id="user",
                    session_id="vql-session",
                    run_id="vql-test",
                    call_id=call,
                    tool_name="vql",
                    arguments={},
                    payload=bundle,
                )
            )
            # Restore the run to prove reuse does not depend on transient aliases.
            run = AttributionRun.from_snapshot(snapshot)
    assert len(calls) == 1
    assert amount_refs[0] == amount_refs[1] == amount_refs[2]
    assert len(computations) == 1
    assert counts[0] == counts[1] == counts[2]
    answer = AnswerAttributor.compile_results(
        references=tuple(
            projected["items"][name]["ref"] for name in ("records", "total")
        ),
        evidence=snapshot,
    )
    replay = verify_answer_snapshot(
        answer, interaction_id="vql-test", source_snapshots=tuple(proofs)
    )
    assert replay.status == "passed", [
        (e.evidence_id, e.reason_codes) for e in replay.evidence if e.status != "passed"
    ]
    with query_session_scope(session, "ledger"):
        with writing_scope():
            pass
        refreshed = await service.execute(
            {
                "queries": [{"name": "records", "domain": "transaction"}],
                "outputs": ["records"],
            }
        )
    _, after_write = materialize(refreshed, call_id="after-write", run=run)
    assert len(calls) == 2
    assert (
        restored_rows(after_write, "records")[0]["amount"]["ref"] != amount_refs[0][0]
    )
