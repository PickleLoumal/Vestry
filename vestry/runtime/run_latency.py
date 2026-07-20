from __future__ import annotations

import time
from collections import deque
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from itertools import pairwise
from threading import RLock
from typing import Any, Literal, cast

from vestry.logging import get_logger

logger = get_logger(__name__)

LatencyMilestone = Literal[
    "run_started",
    "first_provider_byte",
    "first_complete_tool_call",
    "tool_start",
    "first_visible_result",
    "first_commentary_after_result",
    "final_answer",
]

LATENCY_MILESTONES: tuple[LatencyMilestone, ...] = (
    "run_started",
    "first_provider_byte",
    "first_complete_tool_call",
    "tool_start",
    "first_visible_result",
    "first_commentary_after_result",
    "final_answer",
)


@dataclass(slots=True)
class RunLatencyTrace:
    run_id: str
    marks_ns: dict[LatencyMilestone, int]
    attributes: dict[str, Any] = field(default_factory=dict)

    def elapsed_ms(self) -> dict[str, float]:
        started = self.marks_ns["run_started"]
        return {
            milestone: round((timestamp - started) / 1_000_000, 3)
            for milestone, timestamp in self.marks_ns.items()
        }


def _percentile(values: list[float], percentile: float) -> float:
    if not values:
        raise ValueError("cannot calculate a percentile without values")
    ordered = sorted(values)
    position = (len(ordered) - 1) * percentile
    lower = int(position)
    upper = min(lower + 1, len(ordered) - 1)
    weight = position - lower
    return ordered[lower] * (1 - weight) + ordered[upper] * weight


class RunLatencyRegistry:
    """Process-local recorder for the native interleaving latency contract.

    Every milestone is first-write-wins. Completed traces feed rolling P50/P90
    telemetry; structured per-run marks remain in logs so production collectors
    can aggregate across processes and longer windows.
    """

    def __init__(
        self,
        *,
        clock_ns: Callable[[], int] = time.monotonic_ns,
        max_completed_runs: int = 2_000,
    ) -> None:
        self._clock_ns = clock_ns
        self._active: dict[str, RunLatencyTrace] = {}
        self._completed: deque[dict[str, float]] = deque(maxlen=max_completed_runs)
        self._lock = RLock()

    def start(
        self,
        run_id: str,
        *,
        at_ns: int | None = None,
        **attributes: Any,
    ) -> RunLatencyTrace:
        with self._lock:
            trace = self._active.get(run_id)
            if trace is not None:
                trace.attributes.update(
                    {
                        key: value
                        for key, value in attributes.items()
                        if value is not None
                    }
                )
                return trace
            trace = RunLatencyTrace(
                run_id=run_id,
                marks_ns={"run_started": self._clock_ns() if at_ns is None else at_ns},
                attributes={
                    key: value for key, value in attributes.items() if value is not None
                },
            )
            self._active[run_id] = trace
            return trace

    def mark(
        self,
        run_id: str,
        milestone: LatencyMilestone,
        *,
        at_ns: int | None = None,
        attributes: Mapping[str, Any] | None = None,
    ) -> bool:
        with self._lock:
            trace = self._active.get(run_id)
            if trace is None:
                return False
            if milestone in trace.marks_ns:
                return False
            timestamp = self._clock_ns() if at_ns is None else at_ns
            trace.marks_ns[milestone] = timestamp
            if attributes:
                trace.attributes.update(attributes)
            logger.info(
                "chat_run_latency_mark",
                run_id=run_id,
                milestone=milestone,
                elapsed_ms=trace.elapsed_ms()[milestone],
                **trace.attributes,
            )
            return True

    def mark_commentary_after_result(
        self, run_id: str, *, at_ns: int | None = None
    ) -> bool:
        with self._lock:
            trace = self._active.get(run_id)
            if trace is None or "first_visible_result" not in trace.marks_ns:
                return False
        return self.mark(run_id, "first_commentary_after_result", at_ns=at_ns)

    def snapshot(self, run_id: str) -> RunLatencyTrace:
        with self._lock:
            trace = self._active[run_id]
            return RunLatencyTrace(
                run_id=trace.run_id,
                marks_ns=dict(trace.marks_ns),
                attributes=dict(trace.attributes),
            )

    def complete(self, run_id: str) -> dict[str, Any] | None:
        with self._lock:
            trace = self._active.pop(run_id, None)
            if trace is None:
                return None
            elapsed = trace.elapsed_ms()
            self._completed.append(elapsed)
            report = self.percentiles()
            stage_report = self.stage_percentiles()
            missing = [
                milestone
                for milestone in LATENCY_MILESTONES
                if milestone not in elapsed
            ]
        logger.info(
            "chat_run_latency_contract_completed",
            run_id=run_id,
            elapsed_ms=elapsed,
            missing_milestones=missing,
            rolling_percentiles=report,
            rolling_stage_percentiles=stage_report,
            sample_count=len(self._completed),
            **trace.attributes,
        )
        return {
            "run_id": run_id,
            "elapsed_ms": elapsed,
            "missing_milestones": missing,
            "rolling_percentiles": report,
            "rolling_stage_percentiles": stage_report,
        }

    def percentiles(self) -> dict[str, dict[str, float | int]]:
        with self._lock:
            samples = list(self._completed)
        report: dict[str, dict[str, float | int]] = {}
        for milestone in LATENCY_MILESTONES:
            values = [sample[milestone] for sample in samples if milestone in sample]
            if not values:
                continue
            report[milestone] = {
                "count": len(values),
                "p50_ms": round(_percentile(values, 0.5), 3),
                "p90_ms": round(_percentile(values, 0.9), 3),
            }
        return report

    def stage_percentiles(self) -> dict[str, dict[str, float | int]]:
        with self._lock:
            samples = list(self._completed)
        report: dict[str, dict[str, float | int]] = {}
        for previous, current in pairwise(LATENCY_MILESTONES):
            values = [
                sample[current] - sample[previous]
                for sample in samples
                if previous in sample and current in sample
            ]
            if not values:
                continue
            report[f"{previous}->{current}"] = {
                "count": len(values),
                "p50_ms": round(_percentile(values, 0.5), 3),
                "p90_ms": round(_percentile(values, 0.9), 3),
            }
        return report


run_latency_registry = RunLatencyRegistry()


def run_id_from_metadata(metadata: Mapping[str, Any] | None) -> str | None:
    if not isinstance(metadata, Mapping):
        return None
    value = metadata.get("run_id")
    return cast(str, value) if isinstance(value, str) and value else None


__all__ = [
    "LATENCY_MILESTONES",
    "LatencyMilestone",
    "RunLatencyRegistry",
    "RunLatencyTrace",
    "run_id_from_metadata",
    "run_latency_registry",
]
