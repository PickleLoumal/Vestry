from __future__ import annotations

import asyncio
import json
import shlex
import signal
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
    return AnalysisWorkspaceScope(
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
async def test_steer_yields_exec_and_poll_without_restarting_the_command(tmp_path):
    from vestry.analysis_runtime.sandbox import ResolvedNativeSandbox, SandboxLaunch
    from vestry.runtime.command_process import command_input_scope

    release = tmp_path / "release"

    def held_process(_layout, _command):
        return SandboxLaunch(
            argv=(
                sys.executable,
                "-c",
                "import os, sys, time\n"
                "while not os.path.exists(sys.argv[1]): time.sleep(.01)\n"
                "print('once', end='')",
                str(release),
            ),
            env={},
            sandbox_policy_sha256="0" * 64,
        )

    service = AnalysisWorkspaceService(
        tmp_path / "store", execution_policy=AnalysisExecutionPolicy()
    )
    await service.initialize(ResolvedNativeSandbox(builder=held_process))
    steer = asyncio.Event()
    try:
        with command_input_scope(steer):
            command = asyncio.create_task(
                service.analysis_exec(
                    AnalysisExecRequest(
                        workspace_scope=scope(),
                        command="held process",
                        yield_time_ms=30_000,
                    )
                )
            )
            steer.set()
            first = await asyncio.wait_for(command, 3)
            assert first.status == "running"
            steer.clear()
            request = AnalysisWriteRequest(
                session_scope_id=scope().session_scope_id,
                workspace_id=scope().workspace_id,
                execution_id=first.execution_id,
                yield_time_ms=30_000,
            )
            poll = asyncio.create_task(service.analysis_write(request))
            await asyncio.sleep(0)
            assert not poll.done()
            steer.set()
            second = await asyncio.wait_for(poll, 1)
            assert (
                second.status == "running" and second.execution_id == first.execution_id
            )
            steer.clear()
            release.touch()
            final = await service.analysis_write(request)
            await asyncio.wait_for(service.executions[first.session_id].done.wait(), 3)
            remainder = await service.analysis_write(request)
            assert remainder.status == "succeeded"
            assert final.stdout.text + remainder.stdout.text == "once"
    finally:
        await service.aclose()


@pytest.mark.asyncio
async def test_scratch_program_persists_across_native_calls(service):
    async def run_script(command):
        snapshot = await execute(service, command)
        execution = service.executions[snapshot.session_id]
        await asyncio.wait_for(execution.done.wait(), 5)
        return execution.result

    first = await run_script(
        'cat > "$TMPDIR/scenario.py" <<\'PY\'\nprint(41)\nPY\n'
        'python3 "$TMPDIR/scenario.py"',
    )
    assert first.status == "succeeded", first.stderr.text
    assert first.stdout.text.strip() == "41"
    second = await run_script(
        'cd "$TMPDIR" && python3 - <<\'PY\'\n'
        "from pathlib import Path\n"
        "source = Path('scenario.py')\n"
        "source.write_text(source.read_text().replace('41', '42'))\n"
        "exec(source.read_text())\nPY",
    )
    assert second.status == "succeeded", second.stderr.text
    assert second.stdout.text.strip() == "42"
    first_layout = service.executions[first.session_id].layout
    second_layout = service.executions[second.session_id].layout
    assert first_layout.tmp_dir == second_layout.tmp_dir
    assert first_layout.outputs_dir != second_layout.outputs_dir


@pytest.mark.asyncio
@pytest.mark.parametrize("padding", [0, 65_536])
async def test_default_shell_runs_heredoc_from_readonly_data(service, padding):
    command = (
        "cd \"$VESTRY_DATA_DIR\" && python3 << 'PY'\n"
        "#" + "x" * padding + "\n"
        "import errno, tempfile\n"
        "with tempfile.TemporaryFile() as f:\n"
        "    f.write('多行分析'.encode())\n"
        "    f.seek(0)\n"
        "    print(f.read().decode())\n"
        "try:\n"
        "    open('must-stay-readonly', 'w')\n"
        "except OSError as exc:\n"
        "    if exc.errno not in (errno.EROFS, errno.EACCES, errno.EPERM): raise\n"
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
    assert not result.artifacts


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
        outside_script = Path(root) / "script.py"
        result = await execute(
            service, "printf 'print(42)' > " + shlex.quote(str(outside_script))
        )
        assert result.status == "failed"
        assert not outside_script.exists()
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
async def test_pty_backpressure_does_not_block_other_sessions(service):
    program = (
        "import sys,time; "
        "time.sleep(1.2); "
        "print(len(sys.stdin.buffer.read(300000)),flush=True)"
    )
    running = await service.analysis_exec(
        AnalysisExecRequest(
            workspace_scope=scope(),
            command="python -c " + shlex.quote(program),
            tty=True,
            yield_time_ms=250,
        )
    )
    assert running.status == "running"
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
async def test_native_group_budgets_stop_descendants(tmp_path, budget, monkeypatch):
    from vestry.analysis_runtime.service import _ManagedExecution

    stops = []
    terminate = _ManagedExecution.terminate

    async def count_stop(execution, grace_seconds):
        stops.append(execution.execution_id)
        await terminate(execution, grace_seconds)

    monkeypatch.setattr(_ManagedExecution, "terminate", count_stop)
    policy = AnalysisExecutionPolicy(
        wall_time_seconds=1 if budget == "timeout" else 5,
        memory_bytes=128 * 1024**2 if budget == "memory" else 2 * 1024**3,
        max_processes=3 if budget == "processes" else 64,
    )
    value = AnalysisWorkspaceService(tmp_path / "store", execution_policy=policy)
    await value.initialize(resolve_native_analysis_sandbox())
    programs = {
        # Each worker fits its own address-space limit. Their combined RSS
        # exceeds the process-group budget on both Linux and macOS.
        "memory": (
            "import subprocess,sys,time; "
            "workers=[subprocess.Popen([sys.executable,'-c',"
            "'import time; data=bytearray(56*1024**2); time.sleep(5)']) "
            "for _ in range(3)]; "
            "time.sleep(5)"
        ),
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
        assert stops == [execution.execution_id]
        assert all(task.done() for task in execution.readers)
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
async def test_terminate_bypasses_a_blocked_stdin_interaction(service, monkeypatch):
    import tty as terminal

    from vestry.analysis_runtime.service import ProcessError
    from vestry.runtime import command_process

    blocked = asyncio.Event()
    wait_io = command_process._wait_io
    stop_requested = False
    waits_after_stop = 0

    async def wait_for_io(fd, *, writing=False):
        nonlocal waits_after_stop
        if writing:
            blocked.set()
            if stop_requested:
                waits_after_stop += 1
        await wait_io(fd, writing=writing)

    monkeypatch.setattr(command_process, "_wait_io", wait_for_io)

    result = await service.analysis_exec(
        AnalysisExecRequest(
            workspace_scope=scope(),
            command="sleep 5",
            tty=True,
            yield_time_ms=250,
        )
    )
    terminal.setraw(service.executions[result.session_id].pty_master)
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
    await asyncio.wait_for(blocked.wait(), 2)
    stop_requested = True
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
    with pytest.raises(ProcessError, match="stdin"):
        await writer
    assert waits_after_stop == 0
    assert cancelled.status == "cancelled"


@pytest.mark.asyncio
async def test_cancel_session_reaps_yielded_process_and_preserves_other_owners(
    service, monkeypatch
):
    own_scope = AnalysisWorkspaceScope(
        workspace_id="cancel-own",
        session_scope_id=analysis_session_scope_id(owner_id="owner", session_id="chat"),
        ledger_scope_id="ledger",
    )
    other_scope = AnalysisWorkspaceScope(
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
    execution = service.executions[own.session_id]
    signals = []
    send = execution.process_group.signal

    def record_signal(signum):
        signals.append(signum)
        send(signum)

    monkeypatch.setattr(execution.process_group, "signal", record_signal)
    await asyncio.gather(
        service.cancel_session(owner_id="owner", session_id="chat"),
        service.cancel_session(owner_id="owner", session_id="chat"),
    )
    assert signals == [signal.SIGTERM, signal.SIGKILL]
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


@pytest.mark.asyncio
async def test_cleanup_error_keeps_original_failure_and_terminal_result(
    service, monkeypatch
):
    from vestry.analysis_runtime.process_group import AnalysisProcessGroup
    from vestry.analysis_runtime.service import _ManagedExecution

    def denied_usage(_self):
        raise PermissionError("process usage unavailable")

    original_terminate = _ManagedExecution.terminate

    async def failed_cleanup(self, grace_seconds):
        await original_terminate(self, grace_seconds)
        raise OSError("cleanup completion failed")

    monkeypatch.setattr(AnalysisProcessGroup, "usage", denied_usage)
    monkeypatch.setattr(_ManagedExecution, "terminate", failed_cleanup)
    result = await execute(service, "sleep 0.1")
    assert result.status == "failed"
    assert result.error_code == "analysis_runtime_finalize_failed"
    assert "process usage unavailable" in result.error_message
    assert "cleanup completion failed" in result.error_message
    execution = service.executions[result.session_id]
    await execution.monitor_task
    assert execution.done.is_set()
    assert execution.result == result
    assert execution.process.poll() is not None


@pytest.mark.asyncio
async def test_termination_still_kills_when_process_discovery_fails(
    tmp_path, monkeypatch
):
    import os
    import signal

    from vestry.runtime.command_process import ProcessSession

    process = ProcessSession.spawn(
        argv=(
            sys.executable,
            "-c",
            (
                "import signal,time; signal.signal(signal.SIGTERM, signal.SIG_IGN); "
                "print('ready',flush=True); time.sleep(60)"
            ),
        ),
        cwd=tmp_path,
        environment=dict(os.environ),
        tty=False,
        session_id=1,
        max_output_bytes=4096,
    )

    def denied_members():
        raise PermissionError("process discovery unavailable")

    try:
        await asyncio.wait_for(process.output_ready.wait(), 3)
        monkeypatch.setattr(process.process_group, "members", denied_members)
        with pytest.raises(PermissionError, match="process discovery unavailable"):
            await process.terminate(0.1)
        assert process.process.returncode == -signal.SIGKILL
    finally:
        if process.process.poll() is None:
            os.killpg(process.process.pid, signal.SIGKILL)
            await asyncio.to_thread(process.process.wait)
        await process.finish_output(0.1)
        process.close_streams()


@pytest.mark.asyncio
async def test_explicit_output_budget_can_expand_above_concise_default(service):
    command = "python3 -c 'print(" + '"HEAD" + "x" * 50000 + "TAIL"' + ")'"
    concise = await execute(service, command)
    expanded = await execute(service, command, max_output_tokens=15000)
    assert concise.status == expanded.status == "succeeded"
    assert concise.stdout.omitted_bytes > 0
    assert expanded.stdout.omitted_bytes == 0
    assert expanded.stdout.text == "HEAD" + "x" * 50000 + "TAIL\n"


@pytest.mark.asyncio
async def test_home_and_workdir_share_persistent_workspace_across_commands(service):
    first = await execute(service, "mkdir -p ~/project && echo saved > ~/project/state")
    assert first.status == "succeeded", first.stderr.text
    second = await execute(service, "cat ~/project/state && cat project/state")
    assert second.status == "succeeded", second.stderr.text
    assert second.stdout.text.splitlines() == ["saved", "saved"]
    selected = await execute(service, "cat state", workdir="project")
    assert selected.status == "succeeded", selected.stderr.text
    assert selected.stdout.text.strip() == "saved"
    fresh = await execute(service, "cat project/state")
    assert fresh.status == "succeeded", fresh.stderr.text
    assert fresh.stdout.text.strip() == "saved"
    other = await service.analysis_exec(
        AnalysisExecRequest(
            workspace_scope=AnalysisWorkspaceScope(
                workspace_id="other", session_scope_id="other", ledger_scope_id="other"
            ),
            command="test ! -e ~/project/state",
            yield_time_ms=1000,
        )
    )
    assert other.status == "succeeded"


@pytest.mark.asyncio
async def test_execution_can_read_persisted_stdout_from_prior_receipt(service):
    result = await execute(service, "printf 'full diagnostic output'")
    assert result.status == "succeeded"
    command = "python3 -c " + shlex.quote(
        "import json; "
        f"receipt = json.load(open('../receipts/{result.execution_id}.json')); "
        "print(receipt['stdout']['text'])"
    )
    readback = await execute(service, command)
    assert readback.status == "succeeded", readback.error_message
    assert readback.stdout.text == "full diagnostic output\n"
