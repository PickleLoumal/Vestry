"""Process-local token accounting for in-flight chat runs.

Provider usage arrives at completed provider-turn boundaries, while a user can
cancel the surrounding Vestry turn before its normal terminal output exists.
This small bounded registry bridges that lifecycle gap so every terminal event
can report the usage already acknowledged by the provider.
"""

from __future__ import annotations

from collections import OrderedDict
from collections.abc import Mapping
from dataclasses import dataclass, field
from threading import RLock
from typing import Literal

from vestry.runtime.contracts import ProviderAttemptSummary, TokenUsage


@dataclass(frozen=True, slots=True)
class RunUsageSnapshot:
    usage: TokenUsage
    provider_model: str | None = None
    provider_attempts: ProviderAttemptSummary = field(
        default_factory=ProviderAttemptSummary
    )


class RunUsageRegistry:
    def __init__(self, *, max_entries: int = 2_048) -> None:
        self._max_entries = max(1, max_entries)
        self._entries: OrderedDict[str, RunUsageSnapshot] = OrderedDict()
        self._open_attempts: dict[str, set[int]] = {}
        self._sealed_attempts: dict[
            str, dict[int, Literal["completed", "failed", "cancelled"]]
        ] = {}
        self._next_attempt_ids: dict[str, int] = {}
        self._lock = RLock()

    @staticmethod
    def _empty_snapshot(*, provider_model: str | None = None) -> RunUsageSnapshot:
        return RunUsageSnapshot(
            usage=TokenUsage(),
            provider_model=provider_model,
        )

    @staticmethod
    def _attempt_summary(
        *,
        started: int,
        completed: int,
        failed: int,
        cancelled: int,
        retried: int,
        usage_reported_attempts: int,
        usage_missing_attempts: int,
        unknown_usage_attempts: int,
        usage: TokenUsage,
    ) -> ProviderAttemptSummary:
        terminal = completed + failed + cancelled
        in_flight = started - terminal
        provider_usage_evaluable = bool(
            started
            and in_flight == 0
            and completed == started
            and usage_reported_attempts == started
            and usage_missing_attempts == 0
            and unknown_usage_attempts == 0
            and failed == 0
            and cancelled == 0
            and retried == 0
        )
        return ProviderAttemptSummary(
            started=started,
            completed=completed,
            failed=failed,
            cancelled=cancelled,
            retried=retried,
            in_flight=in_flight,
            usage_reported_attempts=usage_reported_attempts,
            usage_missing_attempts=usage_missing_attempts,
            unknown_usage_attempts=unknown_usage_attempts,
            usage=usage,
            provider_usage_evaluable=provider_usage_evaluable,
        )

    @staticmethod
    def _token_usage(usage: Mapping[str, int] | None) -> TokenUsage:
        values = usage or {}
        return TokenUsage(
            input_tokens=max(0, int(values.get("input_tokens", 0) or 0)),
            cached_input_tokens=max(0, int(values.get("cached_input_tokens", 0) or 0)),
            output_tokens=max(0, int(values.get("output_tokens", 0) or 0)),
            reasoning_tokens=max(0, int(values.get("reasoning_tokens", 0) or 0)),
        )

    @staticmethod
    def _add_token_usage(left: TokenUsage, right: TokenUsage) -> TokenUsage:
        return TokenUsage(
            input_tokens=left.input_tokens + right.input_tokens,
            cached_input_tokens=(left.cached_input_tokens + right.cached_input_tokens),
            output_tokens=left.output_tokens + right.output_tokens,
            reasoning_tokens=left.reasoning_tokens + right.reasoning_tokens,
        )

    def _store_locked(self, run_id: str, snapshot: RunUsageSnapshot) -> None:
        self._entries[run_id] = snapshot
        self._entries.move_to_end(run_id)
        while len(self._entries) > self._max_entries:
            # Never discard accounting for a request that is still in flight,
            # nor the snapshot currently being published.  If every retained
            # run is active, temporarily exceeding the soft bound is safer
            # than manufacturing an unreconcilable terminal summary.
            evicted_run_id = next(
                (
                    candidate_run_id
                    for candidate_run_id, candidate in self._entries.items()
                    if candidate_run_id != run_id
                    and candidate.provider_attempts.in_flight == 0
                ),
                None,
            )
            if evicted_run_id is None:
                break
            self._entries.pop(evicted_run_id)
            self._open_attempts.pop(evicted_run_id, None)
            self._sealed_attempts.pop(evicted_run_id, None)
            self._next_attempt_ids.pop(evicted_run_id, None)

    def record(
        self,
        run_id: str,
        usage: Mapping[str, int],
        *,
        provider_model: str | None = None,
    ) -> RunUsageSnapshot:
        with self._lock:
            previous = self._entries.get(run_id)
            snapshot = RunUsageSnapshot(
                usage=self._token_usage(usage),
                provider_model=(
                    provider_model
                    if provider_model is not None
                    else (previous.provider_model if previous is not None else None)
                ),
                provider_attempts=(
                    previous.provider_attempts
                    if previous is not None
                    else ProviderAttemptSummary()
                ),
            )
            self._store_locked(run_id, snapshot)
        return snapshot

    def start_provider_attempt(
        self,
        run_id: str,
        *,
        provider_model: str | None = None,
        retry_of_attempt_id: int | None = None,
    ) -> int:
        """Open one physical provider request and return its run-local id."""

        with self._lock:
            previous = self._entries.get(run_id) or self._empty_snapshot(
                provider_model=provider_model
            )
            retry_status = (
                self._sealed_attempts.get(run_id, {}).get(retry_of_attempt_id)
                if retry_of_attempt_id is not None
                else None
            )
            if retry_of_attempt_id is not None and retry_status not in {
                "failed",
                "cancelled",
            }:
                raise ValueError(
                    "retry_of_attempt_id must reference a failed or cancelled "
                    "sealed attempt"
                )
            attempt_id = self._next_attempt_ids.get(run_id, 0) + 1
            self._next_attempt_ids[run_id] = attempt_id
            self._open_attempts.setdefault(run_id, set()).add(attempt_id)
            attempts = previous.provider_attempts
            summary = self._attempt_summary(
                started=attempts.started + 1,
                completed=attempts.completed,
                failed=attempts.failed,
                cancelled=attempts.cancelled,
                retried=attempts.retried + int(retry_of_attempt_id is not None),
                usage_reported_attempts=attempts.usage_reported_attempts,
                usage_missing_attempts=attempts.usage_missing_attempts,
                unknown_usage_attempts=attempts.unknown_usage_attempts,
                usage=attempts.usage,
            )
            self._store_locked(
                run_id,
                RunUsageSnapshot(
                    usage=previous.usage,
                    provider_model=provider_model or previous.provider_model,
                    provider_attempts=summary,
                ),
            )
            return attempt_id

    def finish_provider_attempt(
        self,
        run_id: str,
        attempt_id: int,
        *,
        status: Literal["completed", "failed", "cancelled"],
        usage_reported: bool = False,
        usage: Mapping[str, int] | None = None,
    ) -> RunUsageSnapshot | None:
        """Seal an attempt once and retain only explicit completed usage.

        A failed or cancelled physical request is conservatively classified as
        having unknown provider usage.  A completed request without an
        explicit provider usage payload is classified as usage-missing.  This
        keeps strict benchmark evaluation fail-closed without inferring token
        counts from local request or response text.
        """

        with self._lock:
            open_attempts = self._open_attempts.get(run_id)
            previous = self._entries.get(run_id)
            if (
                previous is None
                or open_attempts is None
                or attempt_id not in open_attempts
            ):
                return previous
            open_attempts.remove(attempt_id)
            self._sealed_attempts.setdefault(run_id, {})[attempt_id] = status
            attempts = previous.provider_attempts
            completed = attempts.completed + (status == "completed")
            failed = attempts.failed + (status == "failed")
            cancelled = attempts.cancelled + (status == "cancelled")
            completed_usage_reported = bool(
                status == "completed" and usage_reported and usage is not None
            )
            provider_usage = (
                self._token_usage(usage) if completed_usage_reported else TokenUsage()
            )
            summary = self._attempt_summary(
                started=attempts.started,
                completed=completed,
                failed=failed,
                cancelled=cancelled,
                retried=attempts.retried,
                usage_reported_attempts=(
                    attempts.usage_reported_attempts + int(completed_usage_reported)
                ),
                usage_missing_attempts=(
                    attempts.usage_missing_attempts
                    + int(status == "completed" and not completed_usage_reported)
                ),
                unknown_usage_attempts=(
                    attempts.unknown_usage_attempts + int(status != "completed")
                ),
                usage=self._add_token_usage(attempts.usage, provider_usage),
            )
            snapshot = RunUsageSnapshot(
                usage=previous.usage,
                provider_model=previous.provider_model,
                provider_attempts=summary,
            )
            self._store_locked(run_id, snapshot)
            return snapshot

    def get(self, run_id: str) -> RunUsageSnapshot | None:
        with self._lock:
            return self._entries.get(run_id)

    def discard(self, run_id: str) -> None:
        with self._lock:
            self._entries.pop(run_id, None)
            self._open_attempts.pop(run_id, None)
            self._sealed_attempts.pop(run_id, None)
            self._next_attempt_ids.pop(run_id, None)


run_usage_registry = RunUsageRegistry()


__all__ = ["RunUsageRegistry", "RunUsageSnapshot", "run_usage_registry"]
