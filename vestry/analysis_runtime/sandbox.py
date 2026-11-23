"""Shared launch contract for Vestry's native platform sandboxes."""

from __future__ import annotations

import os
import platform
import sys
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType

from vestry.runtime.native import bundled_node_bin


class AnalysisSandboxUnavailableError(RuntimeError):
    """The host cannot provide Vestry's required native sandbox."""


@dataclass(frozen=True, slots=True)
class SandboxLayout:
    work_dir: Path
    data_dir: Path
    outputs_dir: Path
    home_dir: Path
    tmp_dir: Path
    results_path: Path
    read_only_roots: tuple[Path, ...] = ()
    network: bool = False
    ledger_socket: Path | None = None


@dataclass(frozen=True, slots=True)
class SandboxCommand:
    shell: Path
    command: str
    login: bool
    workdir: Path
    tty: bool = False

    @property
    def argv(self) -> tuple[str, ...]:
        options = ("-o", "pipefail") if self.shell.name in {"bash", "zsh"} else ()
        return (str(self.shell), *options, "-lc" if self.login else "-c", self.command)


@dataclass(frozen=True, slots=True)
class SandboxLaunch:
    argv: tuple[str, ...]
    env: Mapping[str, str]
    sandbox_policy_sha256: str


SandboxBuilder = Callable[[SandboxLayout, SandboxCommand], SandboxLaunch]


@dataclass(frozen=True, slots=True)
class ResolvedNativeSandbox:
    """Startup-resolved native launcher injected into the process manager."""

    builder: SandboxBuilder


def resolve_native_analysis_sandbox() -> ResolvedNativeSandbox:
    """Resolve and validate the process-owned sandbox backend exactly once."""

    system = platform.system()
    if system == "Darwin":
        from vestry.analysis_runtime.seatbelt import (
            build_seatbelt_launch,
            resolve_seatbelt_executable,
        )

        sandbox_executable = resolve_seatbelt_executable()
        return ResolvedNativeSandbox(
            builder=lambda layout, command: build_seatbelt_launch(
                layout,
                command=command,
                sandbox_executable=sandbox_executable,
            ),
        )
    if system == "Linux":
        from vestry.analysis_runtime.linux import (
            build_bubblewrap_launch,
            resolve_bubblewrap,
        )

        bubblewrap = resolve_bubblewrap()
        return ResolvedNativeSandbox(
            builder=lambda layout, command: build_bubblewrap_launch(
                layout,
                command=command,
                bwrap_path=bubblewrap.executable,
                mount_proc=bubblewrap.mount_proc,
            ),
        )
    raise AnalysisSandboxUnavailableError(
        f"analysis has no native sandbox backend for {system or 'this platform'}"
    )


def sterile_environment(
    *,
    layout: SandboxLayout,
) -> Mapping[str, str]:
    """Return the complete environment for one generated-command process."""

    from vestry.analysis_runtime.native_runtime import native_environment, native_root

    pdf_root = native_root()
    node_bin = bundled_node_bin()
    path_entries = [
        *([str(node_bin)] if node_bin else []),
        *([str(pdf_root / "bin")] if pdf_root else []),
        str(Path(sys.executable).parent.resolve()),
        "/opt/homebrew/bin",
        "/usr/local/bin",
        "/usr/bin",
        "/bin",
        "/usr/sbin",
        "/sbin",
    ]
    values = {
        **native_environment(),
        **({"VESTRY_PDF_RUNTIME": str(pdf_root)} if pdf_root else {}),
        "HOME": str(layout.home_dir),
        "TMPDIR": str(layout.tmp_dir),
        "TMPPREFIX": str(layout.tmp_dir / "zsh"),
        "TMP": str(layout.tmp_dir),
        "TEMP": str(layout.tmp_dir),
        "XDG_CACHE_HOME": str(layout.home_dir / ".cache"),
        "MPLCONFIGDIR": str(layout.home_dir / ".config" / "matplotlib"),
        "NUMBA_CACHE_DIR": str(layout.home_dir / ".cache" / "numba"),
        "JOBLIB_TEMP_FOLDER": str(layout.tmp_dir),
        "MPLBACKEND": "Agg",
        "PATH": os.pathsep.join(path_entries),
        "VESTRY_WORKSPACE_DIR": str(layout.work_dir),
        "VESTRY_DATA_DIR": str(layout.data_dir),
        "VESTRY_OUTPUTS_DIR": str(layout.outputs_dir),
        "VESTRY_RESULTS_PATH": str(layout.results_path),
        "OMP_NUM_THREADS": "1",
        "OPENBLAS_NUM_THREADS": "1",
        "MKL_NUM_THREADS": "1",
        "NUMEXPR_NUM_THREADS": "1",
        "VECLIB_MAXIMUM_THREADS": "1",
        "LANG": "C.UTF-8",
        "LC_ALL": "C.UTF-8",
        "TZ": "UTC",
    }
    return MappingProxyType(values)


__all__ = [
    "AnalysisSandboxUnavailableError",
    "ResolvedNativeSandbox",
    "SandboxBuilder",
    "SandboxCommand",
    "SandboxLaunch",
    "SandboxLayout",
    "resolve_native_analysis_sandbox",
    "sterile_environment",
]
