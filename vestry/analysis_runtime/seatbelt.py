"""macOS Seatbelt launch projection following Codex's sandbox-exec shape."""

from __future__ import annotations

import hashlib
import os
import sys
from pathlib import Path

from vestry.analysis_runtime.sandbox import (
    AnalysisSandboxUnavailableError,
    SandboxCommand,
    SandboxLaunch,
    SandboxLayout,
    sterile_environment,
)
from vestry.runtime.native import bundled_node_bin

SANDBOX_EXEC = Path("/usr/bin/sandbox-exec")


_BASE_POLICY = r"""
(version 1)
(deny default)

(allow process-exec)
(allow process-fork)
(allow signal (target same-sandbox))
(allow process-info* (target same-sandbox))

(allow sysctl-read)
(allow system-mac-syscall (mac-policy-name "vnguard"))
(allow system-mac-syscall
  (require-all (mac-policy-name "Sandbox") (mac-syscall-number 67)))

(allow mach-lookup
  (global-name "com.apple.system.opendirectoryd.libinfo")
  (global-name "com.apple.PowerManagement.control")
  (global-name "com.apple.cfprefsd.daemon")
  (global-name "com.apple.cfprefsd.agent")
  (local-name "com.apple.cfprefsd.agent"))
(allow ipc-posix-sem)
(allow ipc-posix-shm-read* (ipc-posix-name-prefix "apple.cfprefs."))
(allow user-preference-read)

(allow file-read* file-test-existence (literal "/"))
(allow file-read-metadata file-test-existence
  (literal "/etc") (literal "/tmp") (literal "/var")
  (literal "/private/etc/localtime"))
; Node's bundled OpenSSL loads the platform configuration during startup.
(allow file-read* file-test-existence
  (subpath "/System/Library/OpenSSL"))
(allow file-read* file-test-existence file-map-executable
  (subpath "/Library/Apple")
  (subpath "/Library/Filesystems/NetFSPlugins")
  (subpath "/Library/Preferences/Logging")
  (subpath "/Library/Preferences")
  (subpath "/System/Library/Frameworks")
  (subpath "/System/Library/PrivateFrameworks")
  (subpath "/System/Library/SubFrameworks")
  (subpath "/usr/lib")
  (subpath "/usr/bin")
  (subpath "/usr/share")
  (subpath "/bin")
  (subpath "/usr/local")
  (subpath "/opt/homebrew")
  (subpath "/private/var/db/timezone")
  (literal "/private/var/select/sh")
  (literal "/dev/null") (literal "/dev/zero")
  (literal "/dev/random") (literal "/dev/urandom"))
(allow file-write-data (literal "/dev/null"))
; Calc's private-profile IPC lives inside the execution's existing scratch dir.
; This grants no TCP, external Unix socket, or shared /tmp access.
(allow network-bind network-inbound (local unix-socket (subpath (param "TMP_DIR"))))
(allow network-outbound (remote unix-socket (subpath (param "TMP_DIR"))))
; Match Codex's inherited-PTY ioctl permission. This does not grant permission
; to open or read other terminals.
(allow file-ioctl (regex #"^/dev/ttys[0-9]+"))

(allow file-read* file-test-existence file-map-executable
  (subpath (param "PYTHON_PREFIX"))
  (subpath (param "PYTHON_PREFIX_REAL"))
  (subpath (param "PYTHON_BASE_PREFIX"))
  (subpath (param "PYTHON_BASE_PREFIX_REAL"))
  (subpath (param "PYTHON_DISTRIBUTION_PREFIX"))
  (subpath (param "PYTHON_DISTRIBUTION_PREFIX_REAL"))
  (literal (param "SHELL_PATH"))
  (literal (param "SHELL_PATH_REAL"))
  (subpath (param "DATA_DIR")))
(allow file-read-metadata file-test-existence
  (path-ancestors (param "PYTHON_PREFIX"))
  (path-ancestors (param "PYTHON_PREFIX_REAL"))
  (path-ancestors (param "PYTHON_BASE_PREFIX"))
  (path-ancestors (param "PYTHON_BASE_PREFIX_REAL"))
  (path-ancestors (param "PYTHON_DISTRIBUTION_PREFIX"))
  (path-ancestors (param "PYTHON_DISTRIBUTION_PREFIX_REAL"))
  (path-ancestors (param "SHELL_PATH"))
  (path-ancestors (param "SHELL_PATH_REAL"))
  (path-ancestors (param "DATA_DIR"))
  (path-ancestors (param "WORK_DIR"))
  (path-ancestors (param "OUTPUTS_DIR"))
  (path-ancestors (param "HOME_DIR"))
  (path-ancestors (param "TMP_DIR")))
(allow file-read* file-test-existence file-write* file-ioctl
  (subpath (param "WORK_DIR"))
  (subpath (param "OUTPUTS_DIR"))
  (subpath (param "HOME_DIR"))
  (subpath (param "TMP_DIR")))
""".strip()
SEATBELT_POLICY_SHA256 = hashlib.sha256(_BASE_POLICY.encode("utf-8")).hexdigest()


def resolve_seatbelt_executable() -> Path:
    try:
        sandbox_executable = SANDBOX_EXEC.resolve(strict=True)
        stat = sandbox_executable.stat()
    except OSError as exc:
        raise AnalysisSandboxUnavailableError(
            "analysis requires /usr/bin/sandbox-exec"
        ) from exc
    if stat.st_uid != 0 or not os.access(sandbox_executable, os.X_OK):
        raise AnalysisSandboxUnavailableError(
            "sandbox-exec failed ownership validation"
        )
    return sandbox_executable


def build_seatbelt_launch(
    layout: SandboxLayout,
    *,
    command: SandboxCommand,
    sandbox_executable: Path,
) -> SandboxLaunch:
    python_prefix = Path(sys.prefix).absolute()
    python_prefix_real = python_prefix.resolve(strict=True)
    python_base_prefix = Path(sys.base_prefix).absolute()
    python_base_prefix_real = python_base_prefix.resolve(strict=True)
    python_distribution_prefix = _python_distribution_prefix(python_base_prefix)
    python_distribution_prefix_real = python_distribution_prefix.resolve(strict=True)
    parameters = {
        "PYTHON_PREFIX": python_prefix,
        "PYTHON_PREFIX_REAL": python_prefix_real,
        "PYTHON_BASE_PREFIX": python_base_prefix,
        "PYTHON_BASE_PREFIX_REAL": python_base_prefix_real,
        "PYTHON_DISTRIBUTION_PREFIX": python_distribution_prefix,
        "PYTHON_DISTRIBUTION_PREFIX_REAL": python_distribution_prefix_real,
        "SHELL_PATH": command.shell,
        "SHELL_PATH_REAL": command.shell.resolve(strict=True),
        "DATA_DIR": layout.data_dir.resolve(strict=True),
        "WORK_DIR": layout.work_dir.resolve(strict=True),
        "OUTPUTS_DIR": layout.outputs_dir.resolve(strict=True),
        "HOME_DIR": layout.home_dir.resolve(strict=True),
        "TMP_DIR": layout.tmp_dir.resolve(strict=True),
    }
    policy = _BASE_POLICY
    if node_bin := bundled_node_bin():
        parameters["NODE_BIN"] = node_bin
        policy += (
            "\n(allow file-read* file-test-existence file-map-executable "
            '(subpath (param "NODE_BIN")))'
            "\n(allow file-read-metadata file-test-existence "
            '(path-ancestors (param "NODE_BIN")))'
        )
    if layout.network:
        policy += "\n(allow network*)"
    elif layout.ledger_socket is not None:
        parameters["LEDGER_SOCKET"] = layout.ledger_socket
        policy += (
            "\n(allow network-outbound "
            '(remote unix-socket (literal (param "LEDGER_SOCKET"))))'
        )
    for index, root in enumerate(layout.read_only_roots):
        name = f"READ_ROOT_{index}"
        parameters[name] = root.resolve(strict=True)
        policy += f'\n(allow file-read* file-test-existence (subpath (param "{name}")))'
        policy += (
            "\n(allow file-read-metadata file-test-existence "
            f'(path-ancestors (param "{name}")))'
        )
    args = [str(sandbox_executable), "-p", policy]
    args.extend(f"-D{name}={path}" for name, path in parameters.items())
    args.extend(("--", *command.argv))
    return SandboxLaunch(
        argv=tuple(args),
        env=sterile_environment(layout=layout),
        sandbox_policy_sha256=hashlib.sha256(policy.encode()).hexdigest(),
    )


def _python_distribution_prefix(base_prefix: Path) -> Path:
    """Return the package root needed by macOS framework Python launchers."""

    try:
        frameworks_index = base_prefix.parts.index("Frameworks")
    except ValueError:
        return base_prefix
    return Path(*base_prefix.parts[:frameworks_index])


__all__ = [
    "SANDBOX_EXEC",
    "SEATBELT_POLICY_SHA256",
    "build_seatbelt_launch",
    "resolve_seatbelt_executable",
]
