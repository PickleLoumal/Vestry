from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

import vestry.analysis_runtime.linux as linux_module
from vestry.analysis_runtime import AnalysisExecutionPolicy, AnalysisWorkspaceService
from vestry.analysis_runtime.linux import (
    bubblewrap_policy_sha256,
    build_bubblewrap_launch,
    resolve_bubblewrap,
)
from vestry.analysis_runtime.sandbox import (
    ResolvedNativeSandbox,
    SandboxCommand,
    SandboxLayout,
)
from vestry.analysis_runtime.seatbelt import build_seatbelt_launch
from vestry.analysis_runtime.service import AnalysisServiceClosedError


@pytest.mark.parametrize("shell", ["/bin/bash", "/bin/zsh"])
def test_generated_pipeline_preserves_upstream_failure(shell, tmp_path):
    if not Path(shell).exists():
        pytest.skip("shell is unavailable")
    command = SandboxCommand(
        shell=Path(shell), command="(exit 37) | cat", login=False, workdir=tmp_path
    )
    completed = subprocess.run(command.argv, cwd=tmp_path, capture_output=True)
    assert completed.returncode == 37


def _layout(tmp_path) -> SandboxLayout:
    directories = {
        name: tmp_path / name for name in ("work", "data", "outputs", "home", "tmp")
    }
    for directory in directories.values():
        directory.mkdir()
    return SandboxLayout(
        work_dir=directories["work"],
        data_dir=directories["data"],
        outputs_dir=directories["outputs"],
        home_dir=directories["home"],
        tmp_dir=directories["tmp"],
        results_path=directories["outputs"] / "results.json",
    )


@pytest.mark.asyncio
async def test_workspace_service_owns_one_injected_sandbox(tmp_path) -> None:
    native = ResolvedNativeSandbox(
        builder=lambda _layout, _command: (_ for _ in ()).throw(
            AssertionError("initialization must not launch")
        )
    )
    service = AnalysisWorkspaceService(
        tmp_path,
        execution_policy=AnalysisExecutionPolicy(),
    )
    await service.initialize(native)
    await service.initialize(native)
    assert service.sandbox is native
    await service.aclose()
    with pytest.raises(AnalysisServiceClosedError):
        await service.initialize(native)


def test_bubblewrap_projects_the_unified_exec_workspace(tmp_path) -> None:
    layout = _layout(tmp_path)
    bwrap = tmp_path / "bwrap"
    bwrap.write_text("#!/bin/sh\nexit 0\n")
    bwrap.chmod(0o755)
    command = SandboxCommand(
        shell=Path("/bin/sh"),
        command="node -e 'console.log(42)'",
        login=False,
        workdir=layout.work_dir,
    )
    launch = build_bubblewrap_launch(
        layout,
        command=command,
        bwrap_path=bwrap,
        mount_proc=True,
    )
    assert launch.argv[-3:] == ("/bin/sh", "-c", command.command)
    assert "--unshare-net" in launch.argv
    tmp_bind = launch.argv.index("/tmp")
    assert tmp_bind < launch.argv.index(str(layout.work_dir))
    assert tmp_bind < launch.argv.index(str(layout.data_dir))
    assert launch.argv[tmp_bind - 2 : tmp_bind + 1] == (
        "--bind",
        str(layout.tmp_dir.resolve(strict=True)),
        "/tmp",
    )
    assert launch.env["VESTRY_DATA_DIR"] == str(layout.data_dir)
    assert launch.env["VESTRY_RESULTS_PATH"] == str(layout.results_path)
    assert launch.sandbox_policy_sha256 == bubblewrap_policy_sha256(mount_proc=True)


def test_seatbelt_process_profile_excludes_shared_scratch_directories(tmp_path) -> None:
    layout = _layout(tmp_path)
    sandbox_exec = tmp_path / "sandbox-exec"
    sandbox_exec.write_text("#!/bin/sh\nexit 0\n")
    sandbox_exec.chmod(0o755)
    command = SandboxCommand(
        shell=Path("/bin/sh"),
        command="printf ok > /tmp/analysis.txt",
        login=False,
        workdir=layout.work_dir,
    )

    launch = build_seatbelt_launch(
        layout,
        command=command,
        sandbox_executable=sandbox_exec,
    )
    policy = launch.argv[launch.argv.index("-p") + 1]

    for scratch_root in ("/tmp", "/private/tmp", "/var/tmp", "/private/var/tmp"):
        assert f'(subpath "{scratch_root}")' not in policy
    assert '(subpath (param "TMP_DIR"))' in policy


@pytest.mark.skipif(sys.platform != "darwin", reason="requires macOS Seatbelt")
def test_seatbelt_reads_system_openssl_without_reading_unowned_files(tmp_path):
    import json
    import shlex

    layout = _layout(tmp_path)
    private_file = tmp_path / "unowned.txt"
    private_file.write_text("not projected into the workspace")
    script = (
        "import json\nfrom pathlib import Path\n"
        "try:\n"
        "    value = Path('/System/Library/OpenSSL/openssl.cnf').read_text()\n"
        "except FileNotFoundError:\n"
        "    value = None\n"
        "print(json.dumps(value))\n"
    )
    # Some macOS releases omit this optional file. ENOENT must retain its
    # normal meaning; a sandbox denial makes OpenSSL fail before Node starts.
    expected = subprocess.run(
        [sys.executable, "-c", script], capture_output=True, text=True, check=True
    )
    command = SandboxCommand(
        Path("/bin/sh"),
        shlex.join([sys.executable, "-c", script]),
        False,
        layout.work_dir,
    )
    launch = build_seatbelt_launch(
        layout, command=command, sandbox_executable=Path("/usr/bin/sandbox-exec")
    )
    actual = subprocess.run(
        launch.argv,
        env=launch.env,
        cwd=layout.work_dir,
        capture_output=True,
        text=True,
    )
    assert actual.returncode == 0, actual.stderr
    assert json.loads(actual.stdout) == json.loads(expected.stdout)

    command = SandboxCommand(
        Path("/bin/sh"),
        shlex.join(["/bin/cat", str(private_file)]),
        False,
        layout.work_dir,
    )
    launch = build_seatbelt_launch(
        layout, command=command, sandbox_executable=Path("/usr/bin/sandbox-exec")
    )
    denied = subprocess.run(
        launch.argv,
        env=launch.env,
        cwd=layout.work_dir,
        capture_output=True,
        text=True,
    )
    assert denied.returncode != 0
    assert private_file.read_text() not in denied.stdout


@pytest.mark.parametrize(
    ("proc_returncode", "expected_mount_proc"),
    ((0, True), (1, False)),
)
def test_bubblewrap_startup_selects_working_proc_policy(
    tmp_path,
    monkeypatch,
    proc_returncode: int,
    expected_mount_proc: bool,
) -> None:
    bwrap = tmp_path / "bwrap"
    bwrap.write_text("#!/bin/sh\nexit 0\n")
    bwrap.chmod(0o755)

    def run_probe(argv, **_kwargs):
        invocation = tuple(argv)
        return SimpleNamespace(
            returncode=proc_returncode if "--proc" in invocation else 0
        )

    monkeypatch.setattr(linux_module, "find_bubblewrap", lambda: bwrap)
    monkeypatch.setattr(linux_module.subprocess, "run", run_probe)
    resolved = resolve_bubblewrap()
    assert resolved.executable == bwrap
    assert resolved.mount_proc is expected_mount_proc
