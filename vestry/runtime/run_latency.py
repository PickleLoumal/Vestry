from __future__ import annotations

import time
from collections import deque
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from math import isfinite
from threading import RLock
from typing import Any, Literal, cast

from vestry.logging import get_logger

logger = get_logger(__name__)

LatencyMilestone = Literal[
    "ws_received",
    "actor_dequeued",
    "run_started",
    "model_request_sent",
    "provider_headers",
    "first_provider_byte",
    "first_complete_tool_call",
    "tool_start",
    "first_visible_result",
    "first_commentary_after_result",
    "first_text_delta",
    "agent_message_broadcast",
    "browser_first_agent_message_paint",
    "final_answer",
]

LATENCY_MILESTONES: tuple[LatencyMilestone, ...] = (
    "ws_received",
    "actor_dequeued",
    "run_started",
    "model_request_sent",
    "provider_headers",
    "first_provider_byte",
    "first_complete_tool_call",
    "tool_start",
    "first_visible_result",
    "first_commentary_after_result",
    "first_text_delta",
    "agent_message_broadcast",
    "browser_first_agent_message_paint",
    "final_answer",
)

LATENCY_STAGE_PAIRS: tuple[tuple[LatencyMilestone, LatencyMilestone], ...] = (
    ("ws_received", "actor_dequeued"),
    ("actor_dequeued", "run_started"),
    ("run_started", "model_request_sent"),
    ("model_request_sent", "provider_headers"),
    ("provider_headers", "first_provider_byte"),
    # Kept as a provider-agnostic fallback and for backwards-compatible reports.
    ("run_started", "first_provider_byte"),
    ("first_provider_byte", "first_complete_tool_call"),
    ("first_complete_tool_call", "tool_start"),
    ("tool_start", "first_visible_result"),
    ("first_visible_result", "first_commentary_after_result"),
    ("first_provider_byte", "first_text_delta"),
    ("first_text_delta", "agent_message_broadcast"),
    ("agent_message_broadcast", "final_answer"),
    ("run_started", "final_answer"),
    ("ws_received", "final_answer"),
)


@dataclass(slots=True)
class RunLatencyTrace:
    run_id: str
    marks_ns: dict[LatencyMilestone, int]
    attributes: dict[str, Any] = field(default_factory=dict)
    observed_elapsed_ms: dict[LatencyMilestone, float] = field(default_factory=dict)

    def elapsed_ms(self) -> dict[str, float]:
        if not self.marks_ns:
            return dict(self.observed_elapsed_ms)
        started = self.marks_ns.get("ws_received", min(self.marks_ns.values()))
        elapsed = {
            milestone: round((timestamp - started) / 1_000_000, 3)
            for milestone, timestamp in self.marks_ns.items()
        }
        elapsed.update(self.observed_elapsed_ms)
        return elapsed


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
        max_active_runs: int = 2_000,
        active_ttl_seconds: float = 30 * 60,
    ) -> None:
        if max_active_runs < 1:
            raise ValueError("max_active_runs must be positive")
        if active_ttl_seconds <= 0:
            raise ValueError("active_ttl_seconds must be positive")
        self._clock_ns = clock_ns
        self._max_completed_runs = max_completed_runs
        self._max_active_runs = max_active_runs
        self._active_ttl_ns = int(active_ttl_seconds * 1_000_000_000)
        self._active: dict[str, RunLatencyTrace] = {}
        self._active_touched_ns: dict[str, int] = {}
        self._completed: deque[dict[str, float]] = deque(maxlen=max_completed_runs)
        self._recent_completed: dict[
            str, tuple[RunLatencyTrace, dict[str, float]]
        ] = {}
        self._lock = RLock()

    def start(
        self,
        run_id: str,
        *,
        milestone: LatencyMilestone = "run_started",
        at_ns: int | None = None,
        **attributes: Any,
    ) -> RunLatencyTrace:
        with self._lock:
            now_ns = self._clock_ns()
            self._prune_expired_active_locked(now_ns)
            trace = self._active.get(run_id)
            if trace is not None:
                self._active_touched_ns[run_id] = now_ns
                trace.attributes.update(
                    {
                        key: value
                        for key, value in attributes.items()
                        if value is not None
                    }
                )
                trace.marks_ns.setdefault(
                    milestone,
                    now_ns if at_ns is None else at_ns,
                )
                return trace
            if len(self._active) >= self._max_active_runs:
                oldest_run_id = min(
                    self._active_touched_ns,
                    key=self._active_touched_ns.__getitem__,
                )
                self._active.pop(oldest_run_id)
                self._active_touched_ns.pop(oldest_run_id, None)
                logger.info(
                    "chat_run_latency_abandoned",
                    run_id=oldest_run_id,
                    reason="active_capacity",
                )
            trace = RunLatencyTrace(
                run_id=run_id,
                marks_ns={milestone: now_ns if at_ns is None else at_ns},
                attributes={
                    key: value for key, value in attributes.items() if value is not None
                },
            )
            self._active[run_id] = trace
            self._active_touched_ns[run_id] = now_ns
            return trace

    def _prune_expired_active_locked(self, now_ns: int) -> None:
        cutoff_ns = now_ns - self._active_ttl_ns
        expired = [
            run_id
            for run_id, touched_ns in self._active_touched_ns.items()
            if touched_ns < cutoff_ns
        ]
        for run_id in expired:
            self._active.pop(run_id, None)
            self._active_touched_ns.pop(run_id, None)
            logger.info(
                "chat_run_latency_abandoned",
                run_id=run_id,
                reason="active_ttl",
            )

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
            now_ns = self._clock_ns()
            timestamp = now_ns if at_ns is None else at_ns
            trace.marks_ns[milestone] = timestamp
            self._active_touched_ns[run_id] = now_ns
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

    def observe_elapsed(
        self,
        run_id: str,
        milestone: LatencyMilestone,
        *,
        elapsed_ms: float,
        attributes: Mapping[str, Any] | None = None,
        required_attributes: Mapping[str, Any] | None = None,
    ) -> bool:
        """Record a duration measured by another monotonic clock.

        Browser paint timing is measured from the client's own send timestamp.
        Keeping it as an elapsed observation avoids subtracting wall clocks from
        different machines while still feeding the same per-run percentile report.
        """

        value = float(elapsed_ms)
        if value < 0 or not isfinite(value):
            return False
        with self._lock:
            trace = self._active.get(run_id)
            completed_sample: dict[str, float] | None = None
            if trace is None:
                completed = self._recent_completed.get(run_id)
                if completed is None:
                    return False
                trace, completed_sample = completed
            if required_attributes and any(
                trace.attributes.get(key) != expected
                for key, expected in required_attributes.items()
            ):
                return False
            if milestone in trace.marks_ns or milestone in trace.observed_elapsed_ms:
                return False
            trace.observed_elapsed_ms[milestone] = round(value, 3)
            if completed_sample is None:
                self._active_touched_ns[run_id] = self._clock_ns()
            if completed_sample is not None:
                completed_sample[milestone] = trace.observed_elapsed_ms[milestone]
            if attributes:
                trace.attributes.update(attributes)
            logger.info(
                "chat_run_latency_observation",
                run_id=run_id,
                milestone=milestone,
                elapsed_ms=trace.observed_elapsed_ms[milestone],
                clock_source="client_monotonic",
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
                observed_elapsed_ms=dict(trace.observed_elapsed_ms),
            )

    def abandon(self, run_id: str, *, reason: str) -> bool:
        """Forget a trace that cannot produce a terminal latency sample."""

        with self._lock:
            trace = self._active.pop(run_id, None)
            self._active_touched_ns.pop(run_id, None)
        if trace is None:
            return False
        attributes = {
            key: value
            for key, value in trace.attributes.items()
            if key not in {"run_id", "reason", "elapsed_ms"}
        }
        logger.info(
            "chat_run_latency_abandoned",
            run_id=run_id,
            reason=reason,
            elapsed_ms=trace.elapsed_ms(),
            **attributes,
        )
        return True

    def complete(self, run_id: str) -> dict[str, Any] | None:
        with self._lock:
            trace = self._active.pop(run_id, None)
            if trace is None:
                return None
            self._active_touched_ns.pop(run_id, None)
            elapsed = trace.elapsed_ms()
            self._completed.append(elapsed)
            self._recent_completed[run_id] = (trace, elapsed)
            while len(self._recent_completed) > self._max_completed_runs:
                self._recent_completed.pop(next(iter(self._recent_completed)))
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
        for previous, current in LATENCY_STAGE_PAIRS:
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
    "LATENCY_STAGE_PAIRS",
    "LatencyMilestone",
    "RunLatencyRegistry",
    "RunLatencyTrace",
    "run_id_from_metadata",
    "run_latency_registry",
]
