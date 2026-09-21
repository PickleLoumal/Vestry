from __future__ import annotations

import asyncio
import json
import shlex
import sys
import tempfile
import time
from io import BytesIO
from pathlib import Path

import pytest

from vestry.analysis_runtime import (
    AnalysisExecRequest,
    AnalysisExecutionPolicy,
    AnalysisWorkspaceScope,
    AnalysisWorkspaceService,
    AnalysisWriteRequest,
    analysis_session_scope_id,
    resolve_native_analysis_sandbox,
)
from vestry.analysis_runtime.workspace_store import AnalysisWorkspaceStore


def scope():
    return AnalysisWorkspaceScope.create(
        workspace_id="review", session_scope_id="session", ledger_scope_id="ledger"
    )


@pytest.fixture
async def service(tmp_path):
    value = AnalysisWorkspaceService(
        tmp_path / "store",
        execution_policy=AnalysisExecutionPolicy(wall_time_seconds=5),
    )
    await value.initialize(resolve_native_analysis_sandbox())
    try:
        yield value
    finally:
        await value.aclose()


async def execute(service, command, **kwargs):
    return await service.analysis_exec(
        AnalysisExecRequest(
            workspace_scope=scope(), command=command, yield_time_ms=1000, **kwargs
        )
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("padding", [0, 65_536])
async def test_default_shell_runs_heredoc_from_readonly_data(service, padding):
    command = (
        'cd "$VESTRY_DATA_DIR" && python3 << \'PY\'\n'
        "#" + "x" * padding + "\n"
        "import os, tempfile\n"
        "with tempfile.TemporaryFile() as f:\n"
        "    f.write('多行分析'.encode())\n"
        "    f.seek(0)\n"
        "    print(f.read().decode())\n"
        "try:\n"
        "    open('must-stay-readonly', 'w')\n"
        "except PermissionError:\n"
        "    print('data-is-readonly')\n"
        "PY"
    )
    result = await execute(service, command)
    assert result.status == "succeeded", result.stderr.text
    assert result.stdout.text.splitlines() == ["多行分析", "data-is-readonly"]


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["symlink", "fifo", "directory"])
async def test_result_reader_rejects_generated_nonregular_files(
    service, tmp_path, kind
):
    private = tmp_path / "host-only.json"
    private.write_text(
        json.dumps(
            {
                "values": [
                    {
                        "key": "secret",
                        "value": "4242",
                        "unit": "count",
                        "measure": "canary",
                        "calculation_method": "test",
                    }
                ]
            }
        )
    )
    command = {
        "symlink": "ln -s " + shlex.quote(str(private)) + ' "$VESTRY_RESULTS_PATH"',
        "fifo": 'mkfifo "$VESTRY_RESULTS_PATH"',
        "directory": 'mkdir "$VESTRY_RESULTS_PATH"',
    }[kind]
    result = await asyncio.wait_for(execute(service, command), 3)
    assert result.status == "failed"
    assert result.error_code == "analysis_result_invalid"
    assert not result.values


@pytest.mark.asyncio
@pytest.mark.skipif(
    sys.platform != "darwin", reason="macOS shared temporary directories"
)
async def test_native_sandbox_cannot_read_shared_tmp(service):
    with tempfile.TemporaryDirectory(
        dir="/private/tmp", prefix="vestry-isolation-"
    ) as root:
        canary = Path(root) / "canary"
        canary.write_text("outside-session")
        result = await execute(service, "cat " + shlex.quote(str(canary)))
        assert result.status == "failed"
        assert "outside-session" not in result.stdout.text
        result = await execute(
            service, 'echo private > "$TMPDIR/canary"; cat "$TMPDIR/canary"'
        )
        assert result.status == "succeeded"
        assert result.stdout.text.strip() == "private"


@pytest.mark.asyncio
@pytest.mark.parametrize("tty", [False, True])
async def test_leader_exit_releases_background_pipe_owners(service, tty):
    start = time.monotonic()
    result = await execute(service, "sleep 3 & exit 0", tty=tty)
    if not result.terminal:
        result = await service.analysis_write(
            AnalysisWriteRequest(
                session_scope_id="session",
                session_id=result.session_id,
                terminate=True,
                yield_time_ms=1000,
            )
        )
    assert result.terminal
    assert time.monotonic() - start < 2.5
    execution = service.executions[result.session_id]
    assert not execution.process_group.members()
    assert all(task.done() for task in execution.readers)


@pytest.mark.asyncio
async def test_generated_program_cannot_raise_file_limit(service):
    program = (
        "import resource; "
        "s,h=resource.getrlimit(resource.RLIMIT_FSIZE); "
        "assert s == h == 256*1024**2; "
        "resource.setrlimit(resource.RLIMIT_FSIZE,(h+1,h+1))"
    )
    result = await execute(service, "python -c " + shlex.quote(program))
    assert result.status == "failed"
    assert "not allowed" in result.stderr.text.lower()


@pytest.mark.asyncio
@pytest.mark.parametrize("tty", [False, True])
async def test_pipe_backpressure_does_not_block_other_sessions(service, tty):
    program = (
        "import sys,time; "
        "time.sleep(1.2); "
        "print(len(sys.stdin.buffer.read(300000)),flush=True)"
    )
    running = await service.analysis_exec(
        AnalysisExecRequest(
            workspace_scope=scope(),
            command="python -c " + shlex.quote(program),
            tty=tty,
            yield_time_ms=250,
        )
    )
    assert running.status == "running"
    if tty:
        import tty as terminal

        # Configure the owner's PTY to exercise large partial writes without
        # granting generated programs host terminal ioctl permissions.
        terminal.setraw(service.executions[running.session_id].pty_master)
    start = time.monotonic()

    async def heartbeat():
        await asyncio.sleep(0.05)
        assert time.monotonic() - start < 0.5

    _, result = await asyncio.gather(
        heartbeat(),
        service.analysis_write(
            AnalysisWriteRequest(
                session_scope_id="session",
                session_id=running.session_id,
                chars="x" * 300000,
                yield_time_ms=1000,
            )
        ),
    )
    assert "300000" in result.stdout.text


def test_attachment_recommit_does_not_rollback_preexisting_sources(tmp_path):
    store = AnalysisWorkspaceStore(tmp_path, policy=AnalysisExecutionPolicy())

    def stage(source):
        store.stage_session_data_file(
            "session",
            source_id=source,
            relative_path=source + ".txt",
            media_type="text/plain",
            handle=BytesIO(b"canary"),
            metadata={},
        )

    stage("old")
    assert store.commit_staged_session_data_files(
        "session", source_ids=frozenset({"old"})
    ) == ("old",)
    assert (
        store.commit_staged_session_data_files("session", source_ids=frozenset({"old"}))
        == ()
    )
    stage("new")
    committed = store.commit_staged_session_data_files(
        "session", source_ids=frozenset({"old", "new"})
    )
    assert committed == ("new",)
    store.rollback_session_data_files("session", source_ids=frozenset(committed))
    assert {
        binding.source_id
        for binding in store._data_bindings_from_directory(
            tmp_path / "session" / "data"
        )
    } == {"old"}


def test_fork_copies_only_selected_sources(tmp_path):
    store = AnalysisWorkspaceStore(tmp_path, policy=AnalysisExecutionPolicy())
    for source in ("early", "late"):
        store.stage_session_data_file(
            "source",
            source_id=source,
            relative_path=source + ".txt",
            media_type="text/plain",
            handle=BytesIO(source.encode()),
            metadata={},
        )
        store.commit_staged_session_data_files("source", source_ids=frozenset({source}))
    result = store.clone_session_data_files(
        source_session_scope_id="source",
        target_session_scope_id="target",
        source_ids=frozenset({"early"}),
    )
    assert {entry.source_id for entry in result} == {"early"}
    assert not (tmp_path / "target" / "data" / "late.txt").exists()


@pytest.mark.asyncio
@pytest.mark.parametrize("budget", ["memory", "processes", "timeout"])
async def test_native_group_budgets_stop_descendants(tmp_path, budget):
    policy = AnalysisExecutionPolicy(
        wall_time_seconds=1 if budget == "timeout" else 5,
        memory_bytes=128 * 1024**2 if budget == "memory" else 2 * 1024**3,
        max_processes=3 if budget == "processes" else 64,
    )
    value = AnalysisWorkspaceService(tmp_path / "store", execution_policy=policy)
    await value.initialize(resolve_native_analysis_sandbox())
    programs = {
        "memory": 'import time; x=bytearray(b"x"*(160*1024**2)); time.sleep(5)',
        "processes": (
            "import subprocess,time; "
            "children=[subprocess.Popen(['sleep','5']) for _ in range(5)]; "
            "time.sleep(5)"
        ),
        "timeout": (
            "import signal,time; "
            "signal.signal(signal.SIGTERM, signal.SIG_IGN); "
            "time.sleep(5)"
        ),
    }
    try:
        result = await execute(value, "python -c " + shlex.quote(programs[budget]))
        execution = value.executions[result.session_id]
        await asyncio.wait_for(execution.done.wait(), 3)
        result = execution.result
        assert result.status == "failed"
        assert result.error_code == (
            "analysis_timeout" if budget == "timeout" else "analysis_resource_limit"
        )
        assert not execution.process_group.members()
        assert all(task.done() for task in execution.readers)
    finally:
        await value.aclose()


@pytest.mark.asyncio
async def test_timeout_unblocks_pending_stdin(tmp_path):
    value = AnalysisWorkspaceService(
        tmp_path / "store",
        execution_policy=AnalysisExecutionPolicy(wall_time_seconds=1),
    )
    await value.initialize(resolve_native_analysis_sandbox())
    try:
        result = await value.analysis_exec(
            AnalysisExecRequest(
                workspace_scope=scope(), command="sleep 5", yield_time_ms=250
            )
        )
        from vestry.analysis_runtime.service import AnalysisProcessError

        with pytest.raises(AnalysisProcessError, match="stdin"):
            await asyncio.wait_for(
                value.analysis_write(
                    AnalysisWriteRequest(
                        session_scope_id="session",
                        session_id=result.session_id,
                        chars="x" * 300000,
                        yield_time_ms=1000,
                    )
                ),
                3,
            )
        execution = value.executions[result.session_id]
        await asyncio.wait_for(execution.done.wait(), 2)
        assert execution.result.error_code == "analysis_timeout"
    finally:
        await value.aclose()


def test_generated_artifact_cannot_follow_symlink_parent(tmp_path):
    store = AnalysisWorkspaceStore(tmp_path / "store", policy=AnalysisExecutionPolicy())
    output = tmp_path / "output"
    output.mkdir()
    private = tmp_path / "private"
    private.mkdir()
    (private / "canary").write_text("secret")
    (output / "parent").symlink_to(private, target_is_directory=True)
    with pytest.raises(OSError):
        store.open_generated_file(output, "parent/canary")


@pytest.mark.asyncio
async def test_terminate_bypasses_a_blocked_stdin_interaction(service):
    from vestry.analysis_runtime.service import AnalysisProcessError

    result = await service.analysis_exec(
        AnalysisExecRequest(
            workspace_scope=scope(),
            command="sleep 5",
            yield_time_ms=250,
        )
    )
    writer = asyncio.create_task(
        service.analysis_write(
            AnalysisWriteRequest(
                session_scope_id="session",
                session_id=result.session_id,
                chars="x" * 300000,
                yield_time_ms=1000,
            )
        )
    )
    await asyncio.sleep(0.05)
    cancelled = await asyncio.wait_for(
        service.analysis_write(
            AnalysisWriteRequest(
                session_scope_id="session",
                session_id=result.session_id,
                terminate=True,
                yield_time_ms=1000,
            )
        ),
        2,
    )
    with pytest.raises(AnalysisProcessError, match="stdin"):
        await writer
    assert cancelled.status == "cancelled"


@pytest.mark.asyncio
async def test_cancel_session_reaps_yielded_process_and_preserves_other_owners(service):
    own_scope = AnalysisWorkspaceScope.create(
        workspace_id="cancel-own",
        session_scope_id=analysis_session_scope_id(owner_id="owner", session_id="chat"),
        ledger_scope_id="ledger",
    )
    other_scope = AnalysisWorkspaceScope.create(
        workspace_id="cancel-other",
        session_scope_id=analysis_session_scope_id(owner_id="other", session_id="chat"),
        ledger_scope_id="ledger",
    )
    own, other = await asyncio.gather(
        *(
            service.analysis_exec(
                AnalysisExecRequest(
                    workspace_scope=workspace,
                    command="echo preserved > saved.txt; sleep 60",
                    yield_time_ms=250,
                )
            )
            for workspace in (own_scope, other_scope)
        )
    )
    assert own.status == other.status == "running"
    await service.cancel_session(owner_id="owner", session_id="chat")
    execution = service.executions[own.session_id]
    assert execution.done.is_set()
    assert not execution.process_group.members()
    assert execution.result.status == "cancelled"
    assert not service.executions[other.session_id].done.is_set()
    resumed = await service.analysis_exec(
        AnalysisExecRequest(
            workspace_scope=own_scope, command="cat saved.txt", yield_time_ms=1000
        )
    )
    assert resumed.status == "succeeded"
    assert resumed.stdout.text == "preserved\n"
