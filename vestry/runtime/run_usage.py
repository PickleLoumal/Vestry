"""Process-local token accounting for in-flight chat runs.

Provider usage arrives at completed provider-turn boundaries, while a user can
cancel the surrounding LangGraph run before its normal terminal output exists.
This small bounded registry bridges that lifecycle gap so every terminal event
can report the usage already acknowledged by the provider.
"""

from __future__ import annotations

from collections import OrderedDict
from collections.abc import Mapping
from dataclasses import dataclass
from threading import RLock

from vestry.runtime.contracts import TokenUsage


@dataclass(frozen=True, slots=True)
class RunUsageSnapshot:
    usage: TokenUsage
    provider_model: str | None = None


class RunUsageRegistry:
    def __init__(self, *, max_entries: int = 2_048) -> None:
        self._max_entries = max(1, max_entries)
        self._entries: OrderedDict[str, RunUsageSnapshot] = OrderedDict()
        self._lock = RLock()

    def record(
        self,
        run_id: str,
        usage: Mapping[str, int],
        *,
        provider_model: str | None = None,
    ) -> RunUsageSnapshot:
        snapshot = RunUsageSnapshot(
            usage=TokenUsage(
                input_tokens=max(0, int(usage.get("input_tokens", 0) or 0)),
                cached_input_tokens=max(
                    0, int(usage.get("cached_input_tokens", 0) or 0)
                ),
                output_tokens=max(0, int(usage.get("output_tokens", 0) or 0)),
                reasoning_tokens=max(
                    0, int(usage.get("reasoning_tokens", 0) or 0)
                ),
            ),
            provider_model=provider_model,
        )
        with self._lock:
            self._entries[run_id] = snapshot
            self._entries.move_to_end(run_id)
            while len(self._entries) > self._max_entries:
                self._entries.popitem(last=False)
        return snapshot

    def get(self, run_id: str) -> RunUsageSnapshot | None:
        with self._lock:
            return self._entries.get(run_id)

    def discard(self, run_id: str) -> None:
        with self._lock:
            self._entries.pop(run_id, None)


run_usage_registry = RunUsageRegistry()


__all__ = ["RunUsageRegistry", "RunUsageSnapshot", "run_usage_registry"]
