"""Benchmark-only accounting observer for the frozen LangGraph runtime.

The observer has two deliberately separate halves:

* :class:`RunAccountingBarrierStore` implements the same payload-free durable
  contract as the Vestry Loop runtime;
* :class:`OldArmAccountingObserver` buffers the frozen runtime's already
  scheduled title/memory job states and publishes them only after the client
  terminal has been persisted and yielded.

No prompt, provider request, model response, tool argument/result, exception
message, credential, or DSN enters these records.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Final, Literal

from vestry.ledger.tenancy import ledger_owner_scope
from vestry.logging import get_logger

logger = get_logger(__name__)

AccountingTerminalEvent = Literal["run_completed", "run_failed"]
AccountingTerminalJobStatus = Literal["completed", "failed", "cancelled"]

ACCOUNTING_BARRIER_CONTRACT_VERSION: Final = "vestry.run-accounting-barrier.v1"
_CONTRACT_DESCRIPTOR: Final[dict[str, Any]] = {
    "version": ACCOUNTING_BARRIER_CONTRACT_VERSION,
    "terminal_events": ["run_completed", "run_failed"],
    "job_states": [
        "expected",
        "registered",
        "running",
        "completed",
        "failed",
        "cancelled",
    ],
    "job_transitions": {
        "expected": ["registered"],
        "registered": ["running", "completed", "failed", "cancelled"],
        "running": ["completed", "failed", "cancelled"],
        "completed": [],
        "failed": [],
        "cancelled": [],
    },
    "events": [
        "terminal_observed",
        "job_expected",
        "job_registered",
        "job_started",
        "job_completed",
        "job_failed",
        "job_cancelled",
        "barrier_sealed",
    ],
    "seal_rule": (
        "terminal_observed && expected_jobs == registered_jobs && "
        "late_registration_rejected"
    ),
    "quiescence_rule": (
        "sealed && expected_jobs == registered_jobs == terminal_jobs && "
        "failed_jobs == 0 && cancelled_jobs == 0"
    ),
    "privacy_rule": "counts_and_identifiers_only; no provider_or_tool_payloads",
}


def _canonical_sha256(value: Any) -> str:
    encoded = json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return f"sha256:{hashlib.sha256(encoded).hexdigest()}"


ACCOUNTING_BARRIER_CONTRACT_FINGERPRINT: Final = _canonical_sha256(
    _CONTRACT_DESCRIPTOR
)

_IDENTIFIER_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,191}$")
_JOB_KIND_PATTERN = re.compile(r"^[a-z][a-z0-9_]{0,95}$")
_TERMINAL_STATES = frozenset({"completed", "failed", "cancelled"})


class AccountingBarrierError(RuntimeError):
    """Base class for durable accounting contract failures."""


class AccountingBarrierNotFound(AccountingBarrierError):
    """No owner-scoped barrier exists for the run."""


class AccountingTerminalNotObserved(AccountingBarrierError):
    """The run terminal has not reached the durable event log."""


class AccountingBarrierConflict(AccountingBarrierError):
    """An immutable stored fact conflicts with the requested operation."""


class AccountingBarrierNotReady(AccountingBarrierError):
    """The manifest cannot yet be sealed."""


class AccountingJobTransitionError(AccountingBarrierError):
    """A job transition violates the monotonic state machine."""


def _validate_identifier(value: str, *, field: str) -> str:
    normalized = value.strip()
    if not _IDENTIFIER_PATTERN.fullmatch(normalized):
        raise ValueError(f"invalid accounting {field}")
    return normalized


def _validate_job_kind(value: str) -> str:
    normalized = value.strip()
    if not _JOB_KIND_PATTERN.fullmatch(normalized):
        raise ValueError("invalid accounting job_kind")
    return normalized


@dataclass(frozen=True, slots=True)
class AccountingJobSpec:
    job_id: str
    job_kind: str

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "job_id",
            _validate_identifier(self.job_id, field="job_id"),
        )
        object.__setattr__(self, "job_kind", _validate_job_kind(self.job_kind))


@dataclass(frozen=True, slots=True)
class AccountingJobKindSummary:
    expected_jobs: int
    registered_jobs: int
    terminal_jobs: int
    failed_jobs: int
    cancelled_jobs: int

    def to_public_dict(self) -> dict[str, int]:
        return {
            "expected_jobs": self.expected_jobs,
            "registered_jobs": self.registered_jobs,
            "terminal_jobs": self.terminal_jobs,
            "failed_jobs": self.failed_jobs,
            "cancelled_jobs": self.cancelled_jobs,
        }


@dataclass(frozen=True, slots=True)
class RunAccountingBarrierSnapshot:
    run_id: str
    session_id: str
    terminal_event: AccountingTerminalEvent
    sealed: bool
    expected_jobs: int
    registered_jobs: int
    terminal_jobs: int
    failed_jobs: int
    cancelled_jobs: int
    manifest_fingerprint: str
    job_kind_summaries: Mapping[str, AccountingJobKindSummary]
    updated_at: datetime

    @property
    def quiescent(self) -> bool:
        return (
            self.sealed
            and self.expected_jobs == self.registered_jobs == self.terminal_jobs
            and self.failed_jobs == 0
            and self.cancelled_jobs == 0
        )

    def to_public_dict(self) -> dict[str, object]:
        """Project the exact public v1 response without business payloads."""

        return {
            "contract_version": ACCOUNTING_BARRIER_CONTRACT_VERSION,
            "contract_fingerprint": ACCOUNTING_BARRIER_CONTRACT_FINGERPRINT,
            "run_id": self.run_id,
            "session_id": self.session_id,
            "terminal_event": self.terminal_event,
            "sealed": self.sealed,
            "quiescent": self.quiescent,
            "expected_jobs": self.expected_jobs,
            "registered_jobs": self.registered_jobs,
            "terminal_jobs": self.terminal_jobs,
            "failed_jobs": self.failed_jobs,
            "cancelled_jobs": self.cancelled_jobs,
            "manifest_fingerprint": self.manifest_fingerprint,
            "job_kind_summaries": {
                kind: summary.to_public_dict()
                for kind, summary in self.job_kind_summaries.items()
            },
            "updated_at": self.updated_at,
        }


def _canonical_jobs(
    jobs: Sequence[AccountingJobSpec],
) -> tuple[AccountingJobSpec, ...]:
    by_id: dict[str, AccountingJobSpec] = {}
    for job in jobs:
        if job.job_id in by_id:
            raise ValueError(f"duplicate accounting job_id {job.job_id!r}")
        by_id[job.job_id] = job
    return tuple(sorted(by_id.values(), key=lambda item: (item.job_id, item.job_kind)))


def accounting_manifest_fingerprint(jobs: Sequence[AccountingJobSpec]) -> str:
    canonical = _canonical_jobs(jobs)
    return _canonical_sha256(
        [{"job_id": job.job_id, "job_kind": job.job_kind} for job in canonical]
    )


class RunAccountingBarrierStore:
    """Old-arm implementation of the shared PostgreSQL v1 state machine.

    The benchmark setup applies the checked-in
    ``20260722060000_run_accounting_barrier.sql`` migration to each isolated
    RAG database.  Missing schema is intentionally not repaired here: it must
    remain visible as an unevaluable performance arm.
    """

    def __init__(self, *, memory_service: Any) -> None:
        self._memory = memory_service

    async def open_after_terminal(
        self,
        *,
        user_id: str,
        session_id: str,
        run_id: str,
        terminal_event: AccountingTerminalEvent,
        expected_jobs: Sequence[AccountingJobSpec],
    ) -> RunAccountingBarrierSnapshot:
        owner = _validate_identifier(user_id, field="user_id")
        session = _validate_identifier(session_id, field="session_id")
        run = _validate_identifier(run_id, field="run_id")
        if terminal_event not in {"run_completed", "run_failed"}:
            raise ValueError("invalid accounting terminal_event")
        jobs = _canonical_jobs(expected_jobs)
        fingerprint = accounting_manifest_fingerprint(jobs)

        with ledger_owner_scope(owner):
            async with self._memory._connection() as conn, conn.transaction():
                terminal = await conn.fetchrow(
                    """
                    SELECT global_seq
                    FROM chat_run_events
                    WHERE user_id = $1 AND session_id = $2 AND run_id = $3
                      AND item_kind = 'emitted_event'
                      AND event->>'event' = $4
                    ORDER BY global_seq DESC
                    LIMIT 1
                    """,
                    owner,
                    session,
                    run,
                    terminal_event,
                )
                if terminal is None:
                    raise AccountingTerminalNotObserved(
                        "run terminal is not durable for this owner and session"
                    )
                barrier = await conn.fetchrow(
                    """
                    SELECT session_id, terminal_event, expected_job_count,
                           manifest_fingerprint
                    FROM rag_run_accounting_barriers
                    WHERE user_id = $1 AND run_id = $2
                    FOR UPDATE
                    """,
                    owner,
                    run,
                )
                if barrier is not None:
                    stored = (
                        str(barrier["session_id"]),
                        str(barrier["terminal_event"]),
                        int(barrier["expected_job_count"]),
                        str(barrier["manifest_fingerprint"]),
                    )
                    wanted = (session, terminal_event, len(jobs), fingerprint)
                    if stored != wanted:
                        raise AccountingBarrierConflict(
                            "run accounting barrier has a different manifest"
                        )
                    return await self._fetch_snapshot(conn, owner, run)

                inserted = await conn.fetchrow(
                    """
                    INSERT INTO rag_run_accounting_barriers (
                        user_id, run_id, session_id, terminal_event,
                        terminal_global_seq, expected_job_count,
                        manifest_fingerprint
                    ) VALUES ($1, $2, $3, $4, $5, $6, $7)
                    ON CONFLICT (user_id, run_id) DO NOTHING
                    RETURNING run_id
                    """,
                    owner,
                    run,
                    session,
                    terminal_event,
                    int(terminal["global_seq"]),
                    len(jobs),
                    fingerprint,
                )
                if inserted is None:
                    concurrent = await conn.fetchrow(
                        """
                        SELECT session_id, terminal_event, expected_job_count,
                               manifest_fingerprint
                        FROM rag_run_accounting_barriers
                        WHERE user_id = $1 AND run_id = $2
                        FOR UPDATE
                        """,
                        owner,
                        run,
                    )
                    if concurrent is None:
                        raise AccountingBarrierConflict(
                            "concurrent accounting barrier disappeared"
                        )
                    stored = (
                        str(concurrent["session_id"]),
                        str(concurrent["terminal_event"]),
                        int(concurrent["expected_job_count"]),
                        str(concurrent["manifest_fingerprint"]),
                    )
                    wanted = (session, terminal_event, len(jobs), fingerprint)
                    if stored != wanted:
                        raise AccountingBarrierConflict(
                            "run accounting barrier has a different manifest"
                        )
                    return await self._fetch_snapshot(conn, owner, run)
                await conn.execute(
                    """
                    INSERT INTO rag_run_accounting_events (
                        user_id, run_id, session_id, event_type
                    ) VALUES ($1, $2, $3, 'terminal_observed')
                    """,
                    owner,
                    run,
                    session,
                )
                for job in jobs:
                    await conn.execute(
                        """
                        INSERT INTO rag_run_accounting_jobs (
                            user_id, run_id, job_id, job_kind, status
                        ) VALUES ($1, $2, $3, $4, 'expected')
                        """,
                        owner,
                        run,
                        job.job_id,
                        job.job_kind,
                    )
                    await conn.execute(
                        """
                        INSERT INTO rag_run_accounting_events (
                            user_id, run_id, session_id, event_type,
                            job_id, job_kind
                        ) VALUES ($1, $2, $3, 'job_expected', $4, $5)
                        """,
                        owner,
                        run,
                        session,
                        job.job_id,
                        job.job_kind,
                    )
                return await self._fetch_snapshot(conn, owner, run)

    async def register_job(
        self, *, user_id: str, run_id: str, job: AccountingJobSpec
    ) -> RunAccountingBarrierSnapshot:
        return await self._transition_job(
            user_id=user_id, run_id=run_id, job=job, target="registered"
        )

    async def mark_job_running(
        self, *, user_id: str, run_id: str, job: AccountingJobSpec
    ) -> RunAccountingBarrierSnapshot:
        return await self._transition_job(
            user_id=user_id, run_id=run_id, job=job, target="running"
        )

    async def complete_job(
        self, *, user_id: str, run_id: str, job: AccountingJobSpec
    ) -> RunAccountingBarrierSnapshot:
        return await self._transition_job(
            user_id=user_id, run_id=run_id, job=job, target="completed"
        )

    async def fail_job(
        self, *, user_id: str, run_id: str, job: AccountingJobSpec
    ) -> RunAccountingBarrierSnapshot:
        return await self._transition_job(
            user_id=user_id, run_id=run_id, job=job, target="failed"
        )

    async def cancel_job(
        self, *, user_id: str, run_id: str, job: AccountingJobSpec
    ) -> RunAccountingBarrierSnapshot:
        return await self._transition_job(
            user_id=user_id, run_id=run_id, job=job, target="cancelled"
        )

    async def _transition_job(
        self,
        *,
        user_id: str,
        run_id: str,
        job: AccountingJobSpec,
        target: Literal["registered", "running", "completed", "failed", "cancelled"],
    ) -> RunAccountingBarrierSnapshot:
        owner = _validate_identifier(user_id, field="user_id")
        run = _validate_identifier(run_id, field="run_id")
        event_type = {
            "registered": "job_registered",
            "running": "job_started",
            "completed": "job_completed",
            "failed": "job_failed",
            "cancelled": "job_cancelled",
        }[target]
        with ledger_owner_scope(owner):
            async with self._memory._connection() as conn, conn.transaction():
                barrier = await conn.fetchrow(
                    """
                    SELECT session_id, sealed_at
                    FROM rag_run_accounting_barriers
                    WHERE user_id = $1 AND run_id = $2
                    FOR UPDATE
                    """,
                    owner,
                    run,
                )
                if barrier is None:
                    raise AccountingBarrierNotFound(
                        "run accounting barrier not found"
                    )
                row = await conn.fetchrow(
                    """
                    SELECT job_kind, status
                    FROM rag_run_accounting_jobs
                    WHERE user_id = $1 AND run_id = $2 AND job_id = $3
                    FOR UPDATE
                    """,
                    owner,
                    run,
                    job.job_id,
                )
                if row is None or str(row["job_kind"]) != job.job_kind:
                    raise AccountingBarrierConflict(
                        "job is not in the frozen accounting manifest"
                    )
                current = str(row["status"])
                if current == target:
                    return await self._fetch_snapshot(conn, owner, run)
                if target == "registered":
                    allowed = current == "expected" and barrier["sealed_at"] is None
                elif target == "running":
                    allowed = current == "registered"
                else:
                    allowed = current in {"registered", "running"}
                if not allowed:
                    raise AccountingJobTransitionError(
                        f"invalid accounting job transition {current!r} -> {target!r}"
                    )
                timestamp = {
                    "registered": "registered_at = NOW()",
                    "running": "started_at = NOW()",
                    "completed": "terminal_at = NOW()",
                    "failed": "terminal_at = NOW()",
                    "cancelled": "terminal_at = NOW()",
                }[target]
                await conn.execute(
                    f"""
                    UPDATE rag_run_accounting_jobs
                    SET status = $4, {timestamp}, updated_at = NOW()
                    WHERE user_id = $1 AND run_id = $2 AND job_id = $3
                    """,
                    owner,
                    run,
                    job.job_id,
                    target,
                )
                await conn.execute(
                    """
                    INSERT INTO rag_run_accounting_events (
                        user_id, run_id, session_id, event_type,
                        job_id, job_kind
                    ) VALUES ($1, $2, $3, $4, $5, $6)
                    """,
                    owner,
                    run,
                    str(barrier["session_id"]),
                    event_type,
                    job.job_id,
                    job.job_kind,
                )
                await conn.execute(
                    """
                    UPDATE rag_run_accounting_barriers
                    SET updated_at = NOW()
                    WHERE user_id = $1 AND run_id = $2
                    """,
                    owner,
                    run,
                )
                return await self._fetch_snapshot(conn, owner, run)

    async def seal(
        self, *, user_id: str, run_id: str
    ) -> RunAccountingBarrierSnapshot:
        owner = _validate_identifier(user_id, field="user_id")
        run = _validate_identifier(run_id, field="run_id")
        with ledger_owner_scope(owner):
            async with self._memory._connection() as conn, conn.transaction():
                barrier = await conn.fetchrow(
                    """
                    SELECT session_id, expected_job_count, sealed_at
                    FROM rag_run_accounting_barriers
                    WHERE user_id = $1 AND run_id = $2
                    FOR UPDATE
                    """,
                    owner,
                    run,
                )
                if barrier is None:
                    raise AccountingBarrierNotFound(
                        "run accounting barrier not found"
                    )
                if barrier["sealed_at"] is not None:
                    return await self._fetch_snapshot(conn, owner, run)
                counts = await conn.fetchrow(
                    """
                    SELECT COUNT(*) AS actual_jobs,
                           COUNT(*) FILTER (
                               WHERE status <> 'expected'
                           ) AS registered_jobs
                    FROM rag_run_accounting_jobs
                    WHERE user_id = $1 AND run_id = $2
                    """,
                    owner,
                    run,
                )
                expected = int(barrier["expected_job_count"])
                if (
                    int(counts["actual_jobs"]) != expected
                    or int(counts["registered_jobs"]) != expected
                ):
                    raise AccountingBarrierNotReady(
                        "every expected job must register before seal"
                    )
                await conn.execute(
                    """
                    UPDATE rag_run_accounting_barriers
                    SET sealed_at = NOW(), updated_at = NOW()
                    WHERE user_id = $1 AND run_id = $2
                    """,
                    owner,
                    run,
                )
                await conn.execute(
                    """
                    INSERT INTO rag_run_accounting_events (
                        user_id, run_id, session_id, event_type
                    ) VALUES ($1, $2, $3, 'barrier_sealed')
                    """,
                    owner,
                    run,
                    str(barrier["session_id"]),
                )
                return await self._fetch_snapshot(conn, owner, run)

    async def get(
        self, *, user_id: str, run_id: str
    ) -> RunAccountingBarrierSnapshot:
        owner = _validate_identifier(user_id, field="user_id")
        run = _validate_identifier(run_id, field="run_id")
        with ledger_owner_scope(owner):
            async with self._memory._connection() as conn:
                return await self._fetch_snapshot(conn, owner, run)

    async def get_snapshot(
        self, *, user_id: str, run_id: str
    ) -> RunAccountingBarrierSnapshot | None:
        """Compatibility-free endpoint helper: absent owner/run returns None."""

        try:
            return await self.get(user_id=user_id, run_id=run_id)
        except AccountingBarrierNotFound:
            return None

    @staticmethod
    async def _fetch_snapshot(
        conn: Any,
        user_id: str,
        run_id: str,
    ) -> RunAccountingBarrierSnapshot:
        barrier = await conn.fetchrow(
            """
            SELECT run_id, session_id, terminal_event, sealed_at,
                   expected_job_count, manifest_fingerprint, updated_at
            FROM rag_run_accounting_barriers
            WHERE user_id = $1 AND run_id = $2
            """,
            user_id,
            run_id,
        )
        if barrier is None:
            raise AccountingBarrierNotFound("run accounting barrier not found")
        rows = await conn.fetch(
            """
            SELECT job_kind,
                   COUNT(*) AS expected_jobs,
                   COUNT(*) FILTER (
                       WHERE status <> 'expected'
                   ) AS registered_jobs,
                   COUNT(*) FILTER (
                       WHERE status IN ('completed', 'failed', 'cancelled')
                   ) AS terminal_jobs,
                   COUNT(*) FILTER (WHERE status = 'failed') AS failed_jobs,
                   COUNT(*) FILTER (WHERE status = 'cancelled') AS cancelled_jobs
            FROM rag_run_accounting_jobs
            WHERE user_id = $1 AND run_id = $2
            GROUP BY job_kind
            ORDER BY job_kind
            """,
            user_id,
            run_id,
        )
        summaries = {
            str(row["job_kind"]): AccountingJobKindSummary(
                expected_jobs=int(row["expected_jobs"]),
                registered_jobs=int(row["registered_jobs"]),
                terminal_jobs=int(row["terminal_jobs"]),
                failed_jobs=int(row["failed_jobs"]),
                cancelled_jobs=int(row["cancelled_jobs"]),
            )
            for row in rows
        }
        return RunAccountingBarrierSnapshot(
            run_id=str(barrier["run_id"]),
            session_id=str(barrier["session_id"]),
            terminal_event=str(barrier["terminal_event"]),  # type: ignore[arg-type]
            sealed=barrier["sealed_at"] is not None,
            expected_jobs=int(barrier["expected_job_count"]),
            registered_jobs=sum(item.registered_jobs for item in summaries.values()),
            terminal_jobs=sum(item.terminal_jobs for item in summaries.values()),
            failed_jobs=sum(item.failed_jobs for item in summaries.values()),
            cancelled_jobs=sum(item.cancelled_jobs for item in summaries.values()),
            manifest_fingerprint=str(barrier["manifest_fingerprint"]),
            job_kind_summaries=summaries,
            updated_at=barrier["updated_at"],
        )


class OldArmAccountingJob:
    """One fail-open local job whose durable transitions activate post-terminal."""

    def __init__(self, *, ledger: LocalJobLedger, spec: AccountingJobSpec) -> None:
        self._ledger = ledger
        self.spec = spec
        self._states: list[str] = []
        self._flushed = 0
        self._store: RunAccountingBarrierStore | None = None
        self._user_id: str | None = None
        self._lock = asyncio.Lock()
        self.observer_failed = False

    @property
    def job_id(self) -> str:
        return self.spec.job_id

    @property
    def job_kind(self) -> str:
        return self.spec.job_kind

    def mark_running_local(self) -> None:
        if not self._states:
            self._states.append("running")

    def _mark_terminal_local(self, target: AccountingTerminalJobStatus) -> None:
        if any(state in _TERMINAL_STATES for state in self._states):
            return
        if not self._states:
            self._states.append("running")
        self._states.append(target)

    def mark_completed_local(self) -> None:
        self._mark_terminal_local("completed")

    def _mark_glm_usage_terminal_local(self, scenario: str) -> None:
        if any(
            state in _TERMINAL_STATES or state.startswith("verify_glm_usage:")
            for state in self._states
        ):
            return
        if not self._states:
            self._states.append("running")
        self._states.append(f"verify_glm_usage:{scenario}")

    async def mark_running(self) -> None:
        self.mark_running_local()
        await self._flush_fail_open()

    async def mark_completed(self) -> None:
        self.mark_completed_local()
        await self._flush_fail_open()

    async def mark_completed_after_glm_usage(self, *, scenario: str) -> None:
        """Complete only after provider-returned GLM tokens are durable.

        Before terminal activation this is a local marker only, so the frozen
        title task adds no ledger query to the user-visible critical path.
        """

        self._mark_glm_usage_terminal_local(scenario)
        await self._flush_fail_open()

    async def mark_failed(self) -> None:
        self._mark_terminal_local("failed")
        await self._flush_fail_open()

    async def mark_cancelled(self) -> None:
        self._mark_terminal_local("cancelled")
        await self._flush_fail_open()

    async def activate(
        self,
        *,
        store: RunAccountingBarrierStore,
        user_id: str,
    ) -> None:
        self._store = store
        self._user_id = user_id
        await self._flush_fail_open()

    async def _flush_fail_open(self) -> None:
        if self._store is None or self._user_id is None or self.observer_failed:
            return
        try:
            async with self._lock:
                while self._flushed < len(self._states):
                    state = self._states[self._flushed]
                    if state.startswith("verify_glm_usage:"):
                        scenario = state.partition(":")[2]
                        durable = await self._glm_usage_is_durable(
                            scenario=scenario
                        )
                        operation = (
                            self._store.complete_job
                            if durable
                            else self._store.fail_job
                        )
                        await operation(
                            user_id=self._user_id,
                            run_id=self._ledger.run_id,
                            job=self.spec,
                        )
                        self._flushed += 1
                        continue
                    operation = {
                        "running": self._store.mark_job_running,
                        "completed": self._store.complete_job,
                        "failed": self._store.fail_job,
                        "cancelled": self._store.cancel_job,
                    }[state]
                    await operation(
                        user_id=self._user_id,
                        run_id=self._ledger.run_id,
                        job=self.spec,
                    )
                    self._flushed += 1
        except asyncio.CancelledError:
            # Preserve task cancellation. The local state remains unflushed, so
            # the barrier is observably incomplete rather than falsely green.
            raise
        except Exception as exc:
            self.observer_failed = True
            self._ledger.observer_failed = True
            logger.warning(
                "old_arm_accounting_job_observation_failed",
                run_id=self._ledger.run_id,
                job_id=self.spec.job_id,
                job_kind=self.spec.job_kind,
                error_type=exc.__class__.__name__,
            )

    async def _glm_usage_is_durable(self, *, scenario: str) -> bool:
        """Verify a corresponding provider-returned GLM token row.

        Cost-source and monetary fields are intentionally ignored. The live
        harness applies its frozen GLM rate card to these token facts and emits
        ``calculated_cost``; this observer never relabels estimates as actual.
        """

        from sqlalchemy import text

        from vestry.ledger.db import session_scope

        with ledger_owner_scope(self._ledger.user_id):
            async with session_scope() as session:
                result = await session.execute(
                    text(
                        """
                        SELECT COUNT(*)
                        FROM ai_usage_events
                        WHERE user_id = :user_id
                          AND run_id = :run_id
                          AND session_id = :session_id
                          AND scenario = :scenario
                          AND provider = 'glm'
                          AND model IS NOT NULL
                          AND BTRIM(model) <> ''
                          AND input_tokens > 0
                          AND output_tokens > 0
                        """
                    ),
                    {
                        "user_id": self._ledger.user_id,
                        "run_id": self._ledger.run_id,
                        "session_id": self._ledger.session_id,
                        "scenario": scenario,
                    },
                )
                count = int(result.scalar_one() or 0)
        ordinal = int(self.spec.job_id.rsplit(":", 1)[-1])
        return count >= ordinal


class LocalJobLedger:
    """Run-owned, payload-free buffer used before the durable terminal."""

    def __init__(self, *, user_id: str, session_id: str, run_id: str) -> None:
        self.user_id = user_id
        self.session_id = session_id
        self.run_id = run_id
        self.jobs: list[OldArmAccountingJob] = []
        self._kind_counts: dict[str, int] = {}
        self.observer_failed = False
        self.seal_attempted = False

    @classmethod
    def for_calibration(cls, *, run_id: str) -> LocalJobLedger:
        return cls(user_id="calibration", session_id="calibration", run_id=run_id)

    def declare(self, *, job_kind: str) -> OldArmAccountingJob:
        kind = _validate_job_kind(job_kind)
        ordinal = self._kind_counts.get(kind, 0) + 1
        self._kind_counts[kind] = ordinal
        job = OldArmAccountingJob(
            ledger=self,
            spec=AccountingJobSpec(
                job_id=f"{self.run_id}:{kind}:{ordinal:04d}",
                job_kind=kind,
            ),
        )
        self.jobs.append(job)
        return job


def _terminal_event_from(events: Iterable[Any]) -> AccountingTerminalEvent | None:
    terminal: AccountingTerminalEvent | None = None
    for event in events:
        name = getattr(event, "event", None)
        if name in {"run_completed", "run_failed"}:
            terminal = name
    return terminal


class OldArmAccountingObserver:
    """Attach accounting-only observation without altering old run semantics."""

    def __init__(self, *, memory_service: Any | None) -> None:
        self._memory = memory_service
        self._runs: dict[str, LocalJobLedger] = {}

    def ensure_run(self, *, user_id: str, session_id: str, run_id: str) -> None:
        """Declare local identity only; this performs no I/O before terminal."""

        try:
            identity = (
                _validate_identifier(user_id, field="user_id"),
                _validate_identifier(session_id, field="session_id"),
                _validate_identifier(run_id, field="run_id"),
            )
        except Exception as exc:
            logger.warning(
                "old_arm_accounting_run_identity_invalid",
                error_type=exc.__class__.__name__,
            )
            return
        existing = self._runs.get(identity[2])
        if existing is not None:
            if (existing.user_id, existing.session_id) != identity[:2]:
                existing.observer_failed = True
            return
        self._runs[identity[2]] = LocalJobLedger(
            user_id=identity[0],
            session_id=identity[1],
            run_id=identity[2],
        )

    def declare_job(self, *, run_id: str, job_kind: str) -> OldArmAccountingJob:
        ledger = self._runs.get(run_id)
        if ledger is None:
            # The no-op ledger prevents observer setup from changing the old
            # task's execution. Its absent durable barrier fails acceptance.
            ledger = LocalJobLedger.for_calibration(run_id=run_id or "missing-run")
            ledger.observer_failed = True
        try:
            return ledger.declare(job_kind=job_kind)
        except Exception:
            ledger.observer_failed = True
            return ledger.declare(job_kind="observer_invalid")

    async def after_client_terminal(
        self,
        *,
        user_id: str,
        session_id: str,
        run_id: str,
        events: Iterable[Any],
    ) -> None:
        """Publish manifest only after the caller resumes past terminal yield."""

        terminal_event = _terminal_event_from(events)
        if terminal_event is None:
            return
        ledger = self._runs.get(run_id)
        if self._memory is None or ledger is None or ledger.seal_attempted:
            return
        ledger.seal_attempted = True
        if (ledger.user_id, ledger.session_id) != (user_id, session_id):
            ledger.observer_failed = True
            return
        store = RunAccountingBarrierStore(memory_service=self._memory)
        try:
            await store.open_after_terminal(
                user_id=user_id,
                session_id=session_id,
                run_id=run_id,
                terminal_event=terminal_event,
                expected_jobs=tuple(job.spec for job in ledger.jobs),
            )
            for job in ledger.jobs:
                await store.register_job(
                    user_id=user_id,
                    run_id=run_id,
                    job=job.spec,
                )
            # Seal precedes status replay. This preserves the contract's
            # complete-manifest frontier even when the frozen title task had
            # already started or finished before its client terminal.
            await store.seal(user_id=user_id, run_id=run_id)
            for job in ledger.jobs:
                await job.activate(store=store, user_id=user_id)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            ledger.observer_failed = True
            logger.warning(
                "old_arm_accounting_barrier_observation_failed",
                run_id=run_id,
                error_type=exc.__class__.__name__,
            )


__all__ = [
    "ACCOUNTING_BARRIER_CONTRACT_FINGERPRINT",
    "ACCOUNTING_BARRIER_CONTRACT_VERSION",
    "AccountingBarrierNotFound",
    "AccountingJobSpec",
    "LocalJobLedger",
    "OldArmAccountingJob",
    "OldArmAccountingObserver",
    "RunAccountingBarrierSnapshot",
    "RunAccountingBarrierStore",
    "accounting_manifest_fingerprint",
]
