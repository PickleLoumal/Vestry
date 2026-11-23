"""Linux bubblewrap projection for generated analysis commands."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import site
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

from vestry.analysis_runtime.sandbox import (
    AnalysisSandboxUnavailableError,
    SandboxCommand,
    SandboxLaunch,
    SandboxLayout,
    sterile_environment,
)

_PLATFORM_READ_ROOTS = (
    "/bin",
    "/sbin",
    "/usr",
    "/etc",
    "/lib",
    "/lib64",
    "/nix/store",
    "/run/current-system/sw",
)


@dataclass(frozen=True, slots=True)
class ResolvedBubblewrap:
    """Host-validated bubblewrap executable and immutable proc policy."""

    executable: Path
    mount_proc: bool


def bubblewrap_policy_sha256(*, mount_proc: bool, network: bool = False) -> str:
    policy_document = {
        "capabilities": "drop all before generated command",
        "filesystem": "empty root with platform runtime roots read-only",
        "namespaces": ["user", "pid", "network", "ipc"],
        "parent_lifecycle": "die-with-parent",
        "proc": "private" if mount_proc else "not mounted",
        "version": "vestry-bubblewrap-v8",
        "writable": ["work", "outputs", "home", "tmp", "/tmp"],
    }
    if network:
        policy_document["namespaces"] = ["user", "pid", "ipc"]
    return hashlib.sha256(
        json.dumps(
            policy_document,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()


def find_bubblewrap() -> Path | None:
    value = shutil.which("bwrap")
    if value is None:
        return None
    try:
        path = Path(value).resolve(strict=True)
    except OSError:
        return None
    if not path.is_file() or not os.access(path, os.X_OK):
        return None
    return path


def _probe_launch(launch: SandboxLaunch) -> bool:
    try:
        result = subprocess.run(
            launch.argv,
            env=dict(launch.env),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
            timeout=5.0,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return result.returncode == 0


def resolve_bubblewrap() -> ResolvedBubblewrap:
    """Resolve bubblewrap and select one startup-proven production policy."""

    bwrap = find_bubblewrap()
    if bwrap is None:
        raise AnalysisSandboxUnavailableError(
            "analysis requires bubblewrap installed on the Linux host"
        )
    try:
        with tempfile.TemporaryDirectory(prefix="vestry-analysis-probe-") as temp:
            probe_root = Path(temp)
            directories = {
                name: probe_root / name
                for name in ("work", "data", "outputs", "home", "tmp", "meta")
            }
            for directory in directories.values():
                directory.mkdir()
            layout = SandboxLayout(
                work_dir=directories["work"],
                data_dir=directories["data"],
                outputs_dir=directories["outputs"],
                home_dir=directories["home"],
                tmp_dir=directories["tmp"],
                results_path=directories["outputs"] / "results.json",
            )
            command = SandboxCommand(
                shell=Path("/bin/sh"),
                command="true",
                login=False,
                workdir=directories["work"],
            )
            no_proc_launch = build_bubblewrap_launch(
                layout,
                command=command,
                bwrap_path=bwrap,
                mount_proc=False,
            )
            if not _probe_launch(no_proc_launch):
                raise AnalysisSandboxUnavailableError(
                    "bubblewrap cannot provide the namespace and process isolation "
                    "required by analysis"
                )
            proc_launch = build_bubblewrap_launch(
                layout,
                command=command,
                bwrap_path=bwrap,
                mount_proc=True,
            )
            mount_proc = _probe_launch(proc_launch)
    except OSError as exc:
        raise AnalysisSandboxUnavailableError(
            "bubblewrap generated-code policy probe could not run"
        ) from exc
    return ResolvedBubblewrap(executable=bwrap, mount_proc=mount_proc)


def _compact_roots(paths: tuple[Path, ...]) -> tuple[Path, ...]:
    roots: list[Path] = []
    for candidate in sorted(set(paths), key=lambda item: (len(item.parts), str(item))):
        if any(candidate == root or candidate.is_relative_to(root) for root in roots):
            continue
        roots.append(candidate)
    return tuple(roots)


def _read_only_roots(
    layout: SandboxLayout,
    *,
    shell: Path,
) -> tuple[Path, ...]:
    from vestry.runtime.native import bundled_node_bin

    node_bin = bundled_node_bin()
    candidates = [
        *([node_bin] if node_bin else []),
        *(Path(value) for value in _PLATFORM_READ_ROOTS),
        Path(sys.prefix),
        Path(sys.base_prefix),
        shell,
        *(Path(value) for value in site.getsitepackages()),
        layout.data_dir,
        *layout.read_only_roots,
    ]
    existing = tuple(path.resolve(strict=True) for path in candidates if path.exists())
    return _compact_roots(existing)


def build_bubblewrap_launch(
    layout: SandboxLayout,
    *,
    command: SandboxCommand,
    bwrap_path: Path,
    mount_proc: bool,
) -> SandboxLaunch:
    """Build the direct bwrap invocation used for one generated-code process."""

    read_only_roots = _read_only_roots(
        layout,
        shell=command.shell,
    )
    writable_roots = tuple(
        path.resolve(strict=True)
        for path in (
            layout.work_dir,
            layout.outputs_dir,
            layout.home_dir,
            layout.tmp_dir,
        )
    )
    argv = [
        str(bwrap_path),
        "--new-session",
        "--die-with-parent",
        "--cap-drop",
        "ALL",
        "--tmpfs",
        "/",
        "--dev",
        "/dev",
    ]
    # Mount the parent first: workspaces and the ledger socket may live under /tmp.
    argv.extend(("--bind", str(layout.tmp_dir.resolve(strict=True)), "/tmp"))
    for root in read_only_roots:
        argv.extend(("--ro-bind", str(root), str(root)))
    # Shebangs and ELF interpreters use these ABI paths on merged-/usr Linux.
    for platform_root in map(Path, _PLATFORM_READ_ROOTS):
        if platform_root.is_symlink() and platform_root.exists():
            argv.extend(("--symlink", str(platform_root.resolve()), str(platform_root)))
    for root in writable_roots:
        argv.extend(("--bind", str(root), str(root)))
    argv.extend(
        (
            "--unshare-user",
            "--unshare-pid",
            *(() if layout.network else ("--unshare-net",)),
            "--unshare-ipc",
        )
    )
    if mount_proc:
        argv.extend(("--proc", "/proc"))
    # The payload is a child of the namespace init. Attach its newly allocated
    # PTY in the payload session, so job control and signals reach its process group.
    terminal = ("setsid", "--ctty", "--") if command.tty else ()
    argv.extend(
        (
            "--chdir",
            str(command.workdir.resolve(strict=True)),
            "--",
            *terminal,
            *command.argv,
        )
    )
    return SandboxLaunch(
        argv=tuple(argv),
        env=sterile_environment(layout=layout),
        sandbox_policy_sha256=bubblewrap_policy_sha256(
            mount_proc=mount_proc, network=layout.network
        ),
    )


__all__ = [
    "ResolvedBubblewrap",
    "bubblewrap_policy_sha256",
    "build_bubblewrap_launch",
    "find_bubblewrap",
    "resolve_bubblewrap",
]
