"""Replays of the command-authoring failures reported on 2026-09-28."""

import asyncio
import shlex
import threading
from decimal import Decimal
from types import SimpleNamespace

import pytest

from vestry.analysis_runtime import (
    AnalysisExecRequest,
    AnalysisExecutionPolicy,
    AnalysisWorkspaceScope,
    AnalysisWorkspaceService,
    AnalysisWriteRequest,
    ProcessError,
    resolve_native_analysis_sandbox,
)
from vestry.attribution.authoring import EvidenceAuthoringResolver
from vestry.attribution.contracts import CanonicalQuantity, EvidenceDraft
from vestry.attribution.run import AttributionRun
from vestry.attribution.scope import scope_fingerprint
from vestry.attribution.source_snapshot import ToolResultSnapshot
from vestry.orchestrator.tool_contract import ToolRuntimePreparationContext
from vestry.orchestrator.vql_runtime import vql_execution_scope


def _calculation_context(
    amount="42.10", previous="51.20", *, per_unit=None, periods=None, unlimited=False
):
    payload = {"current": amount, "previous": previous}
    snapshot = ToolResultSnapshot.capture(
        interaction_id="calculation",
        user_id="user",
        session_id="chat",
        run_id="calculation",
        call_id="read",
        tool_name="ledger_read",
        arguments={},
        payload=payload,
    )
    run = AttributionRun.open(run_id="calculation", session_id="chat")
    scope = {"ledger_id": "ledger", "currency": "HKD", "period": "2026-09"}
    run.ingest_tool_result(
        call_id="read",
        tool_name="ledger_read",
        drafts=[
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label=field,
                display_value=f"{value} HKD",
                source_revision=snapshot.payload_hash,
                source_authority="current_run_live",
                locator=field,
                quantity=CanonicalQuantity(
                    decimal_value=Decimal(value),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                    per_unit=per_unit,
                    temporal_scope=(periods or {}).get(field),
                    measure="cash_flow_amount",
                ),
                metadata={
                    "source_content_hash": snapshot.payload_hash,
                    "scope_payload": scope,
                    "scope_fingerprint": scope_fingerprint(scope),
                },
            )
            for field, value in payload.items()
        ],
    )

    async def resolve(_refs):
        return (snapshot,)

    return ToolRuntimePreparationContext(
        declares=frozenset().__contains__,
        attribution_run=run,
        evidence_resolver=EvidenceAuthoringResolver.from_snapshot(run.freeze()),
        invocation=SimpleNamespace(
            actor_id="user",
            user_id="user",
            session_id="chat",
            ledger_id="ledger",
            unlimited=unlimited,
        ),
        source_snapshot_resolver=resolve,
    )


async def _run_prepared(runtime, prepared):
    with vql_execution_scope(prepared.handler_arguments["vql_context"]):
        return await runtime.analysis_exec(prepared.handler_arguments["request"])


@pytest.fixture
async def runtime(tmp_path):
    service = AnalysisWorkspaceService(
        tmp_path / "runtime",
        execution_policy=AnalysisExecutionPolicy(),
    )
    await service.initialize(resolve_native_analysis_sandbox())
    try:
        yield service
    finally:
        await service.aclose()


def request(program, **kwargs):
    return AnalysisExecRequest(
        workspace_scope=AnalysisWorkspaceScope(
            workspace_id="authoring",
            session_scope_id="session",
            ledger_scope_id="ledger",
        ),
        command="python3 -c " + shlex.quote(program),
        **kwargs,
    )


@pytest.mark.asyncio
async def test_persistent_python_retains_native_cells_without_repeated_reads(
    runtime,
):
    from tests.support.vql_publication import NativeRuntime
    from tests.vql.test_domain_protocol import engine
    from vestry.orchestrator.tools.analysis_workspace import make_analysis_tool_defs
    from vestry.query_session import QuerySession, query_session_scope

    service, reads = engine(n=2)
    native = NativeRuntime(service)
    runtime.execution_policy = runtime.execution_policy.model_copy(
        update={"wall_time_seconds": 1}
    )
    runtime._domain_query = native.query
    execute, write = make_analysis_tool_defs(runtime)
    context = native.context
    prepared = await execute.runtime.prepare_arguments(
        {
            "cmd": "PYTHON_BASIC_REPL=1 python3 -u -q -i",
            "tty": True,
            "yield_time_ms": 250,
        },
        context,
    )
    with query_session_scope(QuerySession(), "persistent-native"):
        running = await execute.handler(prepared.handler_arguments)
        session_id = running["session_id"]

        async def send(code):
            resumed = write.runtime.prepare_arguments(
                {
                    "session_id": session_id,
                    "chars": f"exec({code!r}); print('CELL_FINISHED')\n",
                    "yield_time_ms": 1000,
                },
                context,
            )
            chunks = [await write.handler(resumed.handler_arguments)]
            async with asyncio.timeout(10):
                while (
                    chunks[-1]["status"] == "running"
                    and "CELL_FINISHED" not in chunks[-1]["stdout"]["text"].splitlines()
                ):
                    resumed = write.runtime.prepare_arguments(
                        {"session_id": session_id, "yield_time_ms": 1000}, context
                    )
                    chunks.append(await write.handler(resumed.handler_arguments))
            return chunks

        first = await send(
            "import ledger_client as lc\n"
            "q = lc.Query(name='tx', domain='transaction')\n"
            "r = lc.query(lc.Program(queries=[q]))\n"
            "table = r['items']['tx']\n"
            "cell = table['rows'][0]['amount']\n"
            "identity = cell.ref\n"
            "print(cell)\n"
        )
        assert first[-1]["status"] == "running", first
        assert sum(len(chunk.get("ledger_results", ())) for chunk in first) == 1

        # Model-side work between cells is not execution time of a batch command.
        await asyncio.sleep(1.2)
        second = await send(
            "assert cell.ref == identity\n"
            "body = f'# 完整分析\\n\\n金额 {cell:,.2f}。比较与建议保持完整。\\n'\n"
            "print(body)\n"
        )
        assert second[-1]["status"] == "running", second
        assert all(not chunk.get("ledger_results") for chunk in second)
        assert len(reads) == 1

        final = (await send("exit()"))[-1]

        assert final["status"] == "succeeded", final
        printed = "".join(chunk["stdout"]["text"] for chunk in second)
        assert "金额 [1.00 HKD](value:" in printed
        assert "。比较与建议保持完整。" in printed
        assert len(reads) == 1


@pytest.mark.asyncio
async def test_terminate_takes_precedence_over_stdin_at_public_boundary(runtime):
    from vestry.orchestrator.tools.analysis_workspace import make_analysis_tool_defs

    execute, write = make_analysis_tool_defs(runtime)
    context = _calculation_context()
    prepared = await execute.runtime.prepare_arguments(
        {"cmd": "python3 -u -q -i", "tty": True, "yield_time_ms": 250}, context
    )
    running = await execute.handler(prepared.handler_arguments)
    control = write.runtime.prepare_arguments(
        {
            "session_id": running["session_id"],
            "terminate": True,
            "chars": (
                "from pathlib import Path; Path('unexpected.txt').write_text('ran')\n"
            ),
            "yield_time_ms": 1000,
        },
        context,
    )
    stopped = await write.handler(control.handler_arguments)
    while stopped["status"] == "running":
        poll = write.runtime.prepare_arguments(
            {"session_id": running["session_id"], "yield_time_ms": 1000}, context
        )
        stopped = await write.handler(poll.handler_arguments)
    assert stopped["status"] == "cancelled"
    assert stopped["error_code"] == "analysis_cancelled"
    execution = runtime.executions[running["session_id"]]
    assert not (execution.layout.work_dir / "unexpected.txt").exists()
    assert control.snapshot_arguments["chars"].endswith("\n")


@pytest.mark.asyncio
async def test_noninteractive_command_receives_eof(runtime):
    result = await runtime.analysis_exec(
        request("import sys; print(repr(sys.stdin.read()))", yield_time_ms=1000)
    )
    assert result.status == "succeeded"
    assert result.stdout.text.strip() == "''"


@pytest.mark.asyncio
async def test_pty_has_controlling_terminal(runtime):
    result = await runtime.analysis_exec(
        request("import os; print(0 < os.tcgetpgrp(0) == os.getpgrp())", tty=True)
    )
    assert result.status == "succeeded", result.stdout.text
    assert result.stdout.text.strip() == "True"


@pytest.mark.asyncio
@pytest.mark.parametrize("tty", [False, True])
async def test_ctrl_c_interrupts_both_process_modes(runtime, tty):
    running = await runtime.analysis_exec(
        request("import time; time.sleep(30)", tty=tty, yield_time_ms=250)
    )
    result = await runtime.analysis_write(
        AnalysisWriteRequest(
            session_scope_id="session",
            session_id=running.session_id,
            chars="\x03",
            yield_time_ms=1000,
        )
    )
    while not result.terminal:
        result = await runtime.analysis_write(
            AnalysisWriteRequest(
                session_scope_id="session", session_id=result.session_id
            )
        )
    assert result.exit_code == 130


@pytest.mark.asyncio
async def test_polling_does_not_erase_persisted_command_transcript(runtime):
    running = await runtime.analysis_exec(
        request(
            "print('before-yield', flush=True); "
            "input(); print('after-yield', flush=True)",
            tty=True,
            yield_time_ms=250,
        )
    )
    # Wait for the producer's first chunk, not a scheduling assumption that a
    # subprocess always starts within the first 250 ms on a busy desktop.
    async with asyncio.timeout(5):
        while "before-yield" not in running.stdout.text:
            assert running.status == "running"
            running = await runtime.analysis_write(
                AnalysisWriteRequest(
                    session_scope_id="session",
                    session_id=running.session_id,
                    yield_time_ms=250,
                )
            )
    result = await runtime.analysis_write(
        AnalysisWriteRequest(
            session_scope_id="session",
            session_id=running.session_id,
            chars="\n",
        )
    )
    while not result.terminal:
        result = await runtime.analysis_write(
            AnalysisWriteRequest(
                session_scope_id="session", session_id=result.session_id
            )
        )
    stored = runtime.store.terminal_result(result.workspace_id, result.execution_id)
    assert "before-yield" in stored.stdout.text
    assert "after-yield" in stored.stdout.text
    assert "before-yield" not in result.stdout.text


@pytest.mark.asyncio
async def test_cancellation_during_output_validation_cannot_publish_success(
    runtime, monkeypatch
):
    entered, release = threading.Event(), threading.Event()
    original = runtime.store.read_structured_output

    def slow_validation(layout, **kwargs):
        entered.set()
        assert release.wait(3)
        return original(layout, **kwargs)

    monkeypatch.setattr(runtime.store, "read_structured_output", slow_validation)
    running = await runtime.analysis_exec(request("print('done')", yield_time_ms=250))
    assert await asyncio.to_thread(entered.wait, 1)
    stop = asyncio.create_task(
        runtime.analysis_write(
            AnalysisWriteRequest(
                session_scope_id="session",
                session_id=running.session_id,
                terminate=True,
            )
        )
    )
    await asyncio.sleep(0.05)
    release.set()
    result = await stop
    # A control call can deliver unread stdout before finalization commits.
    # Neither that snapshot nor the eventual cancellation may expose a receipt.
    while not result.terminal:
        assert result.receipt is None
        assert not result.artifacts
        result = await runtime.analysis_write(
            AnalysisWriteRequest(
                session_scope_id="session", session_id=result.session_id
            )
        )
    assert result.status == "cancelled"
    assert result.receipt is None
    assert not result.artifacts
    stored = runtime.store.terminal_result(result.workspace_id, result.execution_id)
    assert stored.status == "cancelled"


@pytest.mark.asyncio
async def test_late_cancellation_preserves_committed_completion(runtime, monkeypatch):
    entered, release = threading.Event(), threading.Event()
    original = runtime.store.persist_terminal

    def slow_persistence(result):
        entered.set()
        assert release.wait(3)
        return original(result)

    monkeypatch.setattr(runtime.store, "persist_terminal", slow_persistence)
    running = await runtime.analysis_exec(request("print('done')", yield_time_ms=250))
    assert running.status == "running"
    assert await asyncio.to_thread(entered.wait, 1)
    stop = asyncio.create_task(
        runtime.analysis_write(
            AnalysisWriteRequest(
                session_scope_id="session",
                session_id=running.session_id,
                terminate=True,
            )
        )
    )
    await asyncio.sleep(0.05)
    release.set()
    result = await stop
    assert result.status == "succeeded"
    assert runtime.executions[result.session_id].forced_error is None


@pytest.mark.asyncio
async def test_stdin_requires_explicit_interactive_mode(runtime):
    running = await runtime.analysis_exec(
        request("import time; time.sleep(2)", yield_time_ms=250)
    )
    with pytest.raises(ProcessError, match="tty=true"):
        await runtime.analysis_write(
            AnalysisWriteRequest(
                session_scope_id="session",
                session_id=running.session_id,
                chars="hello",
            )
        )


@pytest.mark.asyncio
async def test_output_streams_share_budget_without_truncating_persisted_log(runtime):
    result = await runtime.analysis_exec(
        request(
            "import sys; print('a'*1000); print('b'*1000, file=sys.stderr)",
            max_output_tokens=100,
        )
    )
    retained_bytes = sum(
        s.total_bytes - s.omitted_bytes for s in (result.stdout, result.stderr)
    )
    assert retained_bytes == 400
    stored = runtime.store.terminal_result(result.workspace_id, result.execution_id)
    assert stored.stdout.text == "a" * 1000 + "\n"
    assert stored.stderr.text == "b" * 1000 + "\n"


@pytest.mark.asyncio
async def test_session_id_collision_cannot_overwrite_retained_result(
    runtime, monkeypatch
):
    candidates = iter([42, 42, 43])
    monkeypatch.setattr(
        "vestry.analysis_runtime.service.secrets.randbelow", lambda _: next(candidates)
    )
    first = await runtime.analysis_exec(request("print('first')"))
    second = await runtime.analysis_exec(request("print('second')"))
    assert first.session_id == 1042
    assert second.session_id == 1043
    assert (
        runtime.executions[first.session_id].result.execution_id == first.execution_id
    )


@pytest.mark.asyncio
async def test_finalize_failure_preserves_actual_exit_code_and_cause(
    runtime, monkeypatch
):
    def broken_fingerprint():
        raise RuntimeError("fingerprint failure")

    monkeypatch.setattr(
        "vestry.analysis_runtime.service._dependency_fingerprint", broken_fingerprint
    )
    result = await runtime.analysis_exec(request("print('finished')"))
    assert result.error_code == "analysis_runtime_finalize_failed"
    assert result.exit_code == 0
    assert "fingerprint failure" in result.error_message
    assert result.stdout.text.strip() == "finished"


async def test_stable_execution_receipt_after_restart(runtime):
    result = await runtime.analysis_exec(
        request("raise KeyError('fields')", yield_time_ms=1000)
    )
    assert result.status == "failed"
    reopened = AnalysisWorkspaceService(
        runtime.root, execution_policy=runtime.execution_policy
    )
    await runtime.aclose()
    await reopened.initialize(resolve_native_analysis_sandbox())
    control = AnalysisWriteRequest(
        workspace_id=result.workspace_id,
        session_scope_id=result.workspace_scope.session_scope_id,
        execution_id=result.execution_id,
        terminate=True,
    )
    try:
        recovered = await reopened.analysis_write(control)
        assert (recovered.status, recovered.duration_ms, recovered.exit_code) == (
            result.status,
            result.duration_ms,
            1,
        )
        assert not reopened.executions and not recovered.ledger_results
        from vestry.analysis_runtime.service import AnalysisUnknownExecutionError

        with pytest.raises(AnalysisUnknownExecutionError):
            await reopened.analysis_write(
                control.model_copy(update={"session_scope_id": "another"})
            )
    finally:
        await reopened.aclose()
