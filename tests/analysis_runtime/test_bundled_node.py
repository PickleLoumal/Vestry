"""Resolve the shipped JavaScript runtime independently of the host installation."""

import shutil
import subprocess
from pathlib import Path

import pytest

import vestry.runtime.native as native
from vestry.analysis_runtime.linux import build_bubblewrap_launch
from vestry.analysis_runtime.sandbox import (
    SandboxCommand,
    SandboxLayout,
    sterile_environment,
)
from vestry.analysis_runtime.seatbelt import build_seatbelt_launch


@pytest.fixture
def bundled_node(tmp_path, monkeypatch):
    resources = tmp_path / "Relocated App.app" / "Contents" / "Resources"
    module = resources / "backend/vestry/runtime/native.py"
    module.parent.mkdir(parents=True)
    module.touch()
    binary = resources / "node/bin/node"
    binary.parent.mkdir(parents=True)
    binary.write_text('#!/bin/sh\ntest "$1" = -e || exit 32\nprintf "42\\n"\n')
    binary.chmod(0o755)
    monkeypatch.setattr(native, "__file__", str(module))
    return binary


@pytest.fixture
def layout(tmp_path):
    paths = {
        name: tmp_path / name for name in ("work", "data", "outputs", "home", "tmp")
    }
    for path in paths.values():
        path.mkdir()
    return SandboxLayout(
        work_dir=paths["work"],
        data_dir=paths["data"],
        outputs_dir=paths["outputs"],
        home_dir=paths["home"],
        tmp_dir=paths["tmp"],
        results_path=paths["outputs"] / "results.json",
    )


@pytest.mark.parametrize("host_node", [False, True])
def test_packaged_command_uses_relocated_node_with_missing_or_broken_host(
    bundled_node,
    layout,
    tmp_path,
    monkeypatch,
    host_node,
):
    host = tmp_path / "host/bin"
    host.mkdir(parents=True)
    if host_node:
        binary = host / "node"
        binary.write_text("#!/bin/sh\nexit 134\n")
        binary.chmod(0o755)
    monkeypatch.setenv("PATH", str(host))
    # The old sterile PATH selected this interpreter directory before Homebrew.
    monkeypatch.setattr("sys.executable", str(host / "python"))
    env = sterile_environment(layout=layout)
    assert shutil.which("node", path=env["PATH"]) == str(bundled_node)
    result = subprocess.run(
        ["/bin/sh", "-c", "node -e 'console.log(6 * 7)'"],
        env=env,
        cwd=layout.work_dir,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "42"


def test_native_launchers_grant_only_the_owned_node_directory(bundled_node, layout):
    command = SandboxCommand(
        Path("/bin/sh"), "node -e 'console.log(42)'", False, layout.work_dir
    )
    seatbelt = build_seatbelt_launch(
        layout, command=command, sandbox_executable=Path("/usr/bin/sandbox-exec")
    )
    assert f"-DNODE_BIN={bundled_node.parent}" in seatbelt.argv
    policy = seatbelt.argv[seatbelt.argv.index("-p") + 1]
    assert (
        '(allow file-read* file-test-existence file-map-executable '
        '(subpath (param "NODE_BIN")))'
        in policy
    )
    assert '(allow file-write* (subpath (param "NODE_BIN")))' not in policy
    linux = build_bubblewrap_launch(
        layout, command=command, bwrap_path=Path("/usr/bin/bwrap"), mount_proc=True
    )
    position = linux.argv.index(str(bundled_node.parent))
    assert linux.argv[position - 1 : position + 2] == (
        "--ro-bind",
        str(bundled_node.parent),
        str(bundled_node.parent),
    )
    assert (
        seatbelt.env["PATH"].split(":")[0]
        == linux.env["PATH"].split(":")[0]
        == str(bundled_node.parent)
    )


@pytest.mark.asyncio
async def test_genui_uses_the_same_bundled_runtime(bundled_node, monkeypatch):
    from vestry.genui import composer

    class SpawnObserved(Exception):
        pass

    observed = []

    async def spawn(*args, **_kwargs):
        observed.append(args)
        raise SpawnObserved

    monkeypatch.setattr(composer.asyncio, "create_subprocess_exec", spawn)
    monkeypatch.setattr(composer.shutil, "which", lambda _: "/broken/host/node")
    with pytest.raises(SpawnObserved):
        await anext(composer.compose_events({}))
    assert observed[0][0] == str(bundled_node)


def test_development_without_a_bundle_keeps_host_resolution(
    tmp_path, monkeypatch, layout
):
    module = tmp_path / "source/vestry/runtime/native.py"
    module.parent.mkdir(parents=True)
    module.touch()
    monkeypatch.setattr(native, "__file__", str(module))
    assert native.bundled_node_bin() is None
    assert str(tmp_path / "node/bin") not in sterile_environment(layout=layout)[
        "PATH"
    ].split(":")
