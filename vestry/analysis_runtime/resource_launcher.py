"""Apply process resource limits, then replace this process with the sandbox."""

from __future__ import annotations

import argparse
import os
import platform
import resource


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
