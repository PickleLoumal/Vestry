"""Process-group ownership and sampled aggregate budgets for native analysis.

The group ID is captured at launch and remains valid after the leader exits,
as in Codex utils/pty/process_group.rs. Observed descendants retain their
creation identity even if they detach from the group. Per-process hard limits
are installed by resource_launcher; RSS and group size are sampled here.
"""

from __future__ import annotations

import contextlib
import os
import signal
import sys
import threading
from dataclasses import dataclass

import psutil


@dataclass(frozen=True, slots=True)
class ProcessUsage:
    processes: int
    memory_bytes: int
    cpu_seconds: float


class AnalysisProcessGroup:
    def __init__(self, pid: int) -> None:
        self.pgid = pid
        self._lock = threading.RLock()
        self._members: set[psutil.Process] = {psutil.Process(pid)}
        self._cpu: dict[psutil.Process, float] = {}

    def members(self) -> tuple[psutil.Process, ...]:
        with self._lock:
            # The leader can already be reaped while background children keep the
            # original group alive. Do not discover membership through the leader
            # alone, or infer a group ID again from a potentially reused leader PID.
            for process in psutil.process_iter():
                with contextlib.suppress(ProcessLookupError, psutil.NoSuchProcess):
                    if os.getpgid(process.pid) == self.pgid:
                        self._members.add(process)
            for process in tuple(self._members):
                with contextlib.suppress(psutil.NoSuchProcess):
                    self._members.update(process.children(recursive=True))
            live = []
            for process in self._members:
                with contextlib.suppress(psutil.NoSuchProcess):
                    if (
                        process.is_running()
                        and process.status() != psutil.STATUS_ZOMBIE
                    ):
                        live.append(process)
            self._members = set(live)
            return tuple(live)

    def usage(self) -> ProcessUsage:
        with self._lock:
            members = self.members()
            memory = 0
            for process in members:
                with contextlib.suppress(psutil.NoSuchProcess), process.oneshot():
                    memory += process.memory_info().rss
                    cpu = process.cpu_times()
                    self._cpu[process] = cpu.user + cpu.system
            return ProcessUsage(len(members), memory, sum(self._cpu.values()))

    def signal(self, requested: signal.Signals) -> None:
        with self._lock:
            try:
                os.killpg(self.pgid, requested)
            except ProcessLookupError:
                pass
            except PermissionError:
                # Darwin can reject a group signal after its leader exits. Codex
                # handles this by signalling the surviving members individually.
                if sys.platform != "darwin":
                    raise
                self.members()
            # The group signal covers current members. Sampled identities cover
            # descendants that detached; cleanup needs no second global scan.
            for process in tuple(self._members):
                # psutil checks the creation identity before signalling a PID.
                with contextlib.suppress(psutil.NoSuchProcess):
                    process.send_signal(requested)
