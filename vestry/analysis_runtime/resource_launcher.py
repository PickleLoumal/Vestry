"""Apply process resource limits, then replace this process with the sandbox."""

from __future__ import annotations

import argparse
import fcntl
import os
import platform
import resource
import signal
import termios


def _limit(kind: int, value: int) -> None:
    _soft, hard = resource.getrlimit(kind)
    effective = value if hard == resource.RLIM_INFINITY else min(value, hard)
    resource.setrlimit(kind, (effective, effective))


def main() -> None:
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--cpu-seconds", type=int, required=True)
    parser.add_argument("--memory-bytes", type=int, required=True)
    parser.add_argument("--open-files", type=int, required=True)
    parser.add_argument("--file-bytes", type=int, required=True)
    parser.add_argument("command", nargs=argparse.REMAINDER)
    arguments = parser.parse_args()
    if not arguments.command or arguments.command[0] != "--":
        parser.error("sandbox command must follow --")

    if os.isatty(0):
        # Codex utils/pty::configure_child_terminal. Popen has already made
        # this process a session leader; finish PTY setup here, after exec,
        # rather than running Python in an unsafe preexec_fn callback.
        for signum in (
            signal.SIGCHLD,
            signal.SIGHUP,
            signal.SIGINT,
            signal.SIGQUIT,
            signal.SIGTERM,
            signal.SIGALRM,
        ):
            signal.signal(signum, signal.SIG_DFL)
        signal.pthread_sigmask(signal.SIG_SETMASK, set())
        # Bubblewrap creates a new session inside its PID namespace. Its
        # command attaches the private PTY there, after the session switch.
        if platform.system() != "Linux":
            fcntl.ioctl(0, termios.TIOCSCTTY, 0)

    _limit(resource.RLIMIT_CPU, arguments.cpu_seconds)
    if platform.system() == "Linux":
        _limit(resource.RLIMIT_AS, arguments.memory_bytes)
    _limit(resource.RLIMIT_NOFILE, arguments.open_files)
    _limit(resource.RLIMIT_FSIZE, arguments.file_bytes)
    command = arguments.command[1:]
    if not command:
        parser.error("sandbox command is required")
    os.execvpe(command[0], command, os.environ)


if __name__ == "__main__":
    main()
