"""Durable quiescence accounting for work scheduled after a chat terminal.

The live runtime publishes its terminal event before it schedules memory,
evaluation, and usage-persistence work.  A quiet database poll cannot
otherwise distinguish "no work was scheduled" from "the scheduler has not run
yet".  This store makes that boundary explicit:

1. observe an already-persisted run terminal and freeze the expected job
   manifest;
2. register every expected job before dispatch;
3. seal the manifest, rejecting any late registration;
4. advance every job through a monotonic terminal state.

The mutable tables are state projections.  ``rag_run_accounting_events`` is
the append-only audit source and deliberately stores no prompts, arguments,
outputs, or error messages.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
from collections.abc import Awaitable, Callable, Mapping, Sequence
from contextlib import suppress
from dataclasses import dataclass
from datetime import datetime
from functools import lru_cache
from typing import Any, Final, Literal

import asyncpg

AccountingTerminalEvent = Literal["run_completed", "run_interrupted", "run_failed"]
AccountingJobStatus = Literal[
    "expected",
    "registered",
    "running",
    "completed",
    "failed",
    "cancelled",
]
AccountingTerminalJobStatus = Literal["completed", "failed", "cancelled"]

ACCOUNTING_BARRIER_CONTRACT_VERSION: Final = "vestry.run-accounting-barrier.v1"

_CONTRACT_DESCRIPTOR: Final[dict[str, Any]] = {
    "version": ACCOUNTING_BARRIER_CONTRACT_VERSION,
    "terminal_events": ["run_completed", "run_interrupted", "run_failed"],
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


ACCOUNTING_BARRIER_CONTRACT_FINGERPRINT: Final = _canonical_sha256(_CONTRACT_DESCRIPTOR)

_IDENTIFIER_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,191}$")
_JOB_KIND_PATTERN = re.compile(r"^[a-z][a-z0-9_]{0,95}$")


class AccountingBarrierError(RuntimeError):
    """Base class for durable accounting contract failures."""


class AccountingBarrierNotFound(AccountingBarrierError):
    """No owner-scoped barrier has been created for the run."""


class AccountingTerminalNotObserved(AccountingBarrierError):
    """The run terminal has not yet reached the durable event log."""


class AccountingBarrierConflict(AccountingBarrierError):
    """An idempotent operation conflicts with an immutable stored fact."""


class AccountingBarrierNotReady(AccountingBarrierError):
    """The expected manifest cannot yet be sealed."""


class AccountingJobTransitionError(AccountingBarrierError):
    """A job transition would violate the monotonic state machine."""


class AccountingJobExecutionError(AccountingBarrierError):
    """A registered post-terminal job did not complete successfully."""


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
    """One payload-free unit that must become visible before manifest seal."""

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
    """Aggregate state for one job kind; safe for the read-only API."""

    expected_jobs: int
    registered_jobs: int
    terminal_jobs: int
    failed_jobs: int
    cancelled_jobs: int


@dataclass(frozen=True, slots=True)
class RunAccountingBarrierSnapshot:
    """Owner-scoped projection consumed by operations and acceptance gates."""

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
        """Return the strict success predicate frozen into the contract."""

        return (
            self.sealed
            and self.expected_jobs == self.registered_jobs == self.terminal_jobs
            and self.failed_jobs == 0
            and self.cancelled_jobs == 0
        )


_ACCOUNTING_SCHEMA_SQL: Final = """
CREATE UNIQUE INDEX IF NOT EXISTS idx_session_meta_owner_session_unique
ON rag_session_meta (user_id, session_id);

CREATE TABLE IF NOT EXISTS rag_run_accounting_barriers (
    user_id TEXT NOT NULL,
    run_id TEXT NOT NULL,
    session_id TEXT NOT NULL,
    terminal_event TEXT NOT NULL
        CHECK (terminal_event IN ('run_completed', 'run_interrupted', 'run_failed')),
    terminal_global_seq BIGINT NOT NULL,
    expected_job_count INTEGER NOT NULL CHECK (expected_job_count >= 0),
    manifest_fingerprint TEXT NOT NULL
        CHECK (manifest_fingerprint ~ '^sha256:[0-9a-f]{64}$'),
    sealed_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (user_id, run_id),
    UNIQUE (user_id, session_id, run_id),
    CONSTRAINT rag_run_accounting_session_fkey
        FOREIGN KEY (user_id, session_id)
        REFERENCES rag_session_meta (user_id, session_id)
        ON DELETE CASCADE,
    CONSTRAINT rag_run_accounting_terminal_fkey
        FOREIGN KEY (terminal_global_seq)
        REFERENCES chat_run_events (global_seq)
        ON DELETE RESTRICT
);

CREATE TABLE IF NOT EXISTS rag_run_accounting_jobs (
    user_id TEXT NOT NULL,
    run_id TEXT NOT NULL,
    job_id TEXT NOT NULL CHECK (
        job_id ~ '^[A-Za-z0-9][A-Za-z0-9._:-]{0,191}$'
    ),
    job_kind TEXT NOT NULL CHECK (job_kind ~ '^[a-z][a-z0-9_]{0,95}$'),
    status TEXT NOT NULL DEFAULT 'expected' CHECK (status IN (
        'expected', 'registered', 'running',
        'completed', 'failed', 'cancelled'
    )),
    registered_at TIMESTAMPTZ,
    started_at TIMESTAMPTZ,
    terminal_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (user_id, run_id, job_id),
    CONSTRAINT rag_run_accounting_jobs_barrier_fkey
        FOREIGN KEY (user_id, run_id)
        REFERENCES rag_run_accounting_barriers (user_id, run_id)
        ON DELETE CASCADE,
    CONSTRAINT rag_run_accounting_jobs_timestamps CHECK (
        (status = 'expected'
            AND registered_at IS NULL
            AND started_at IS NULL
            AND terminal_at IS NULL)
        OR (status = 'registered'
            AND registered_at IS NOT NULL
            AND started_at IS NULL
            AND terminal_at IS NULL)
        OR (status = 'running'
            AND registered_at IS NOT NULL
            AND started_at IS NOT NULL
            AND terminal_at IS NULL)
        OR (status IN ('completed', 'failed', 'cancelled')
            AND registered_at IS NOT NULL
            AND terminal_at IS NOT NULL)
    )
);

CREATE INDEX IF NOT EXISTS idx_run_accounting_jobs_state
ON rag_run_accounting_jobs (user_id, run_id, status, job_kind);

CREATE TABLE IF NOT EXISTS rag_run_accounting_events (
    event_seq BIGSERIAL PRIMARY KEY,
    user_id TEXT NOT NULL,
    run_id TEXT NOT NULL,
    session_id TEXT NOT NULL,
    event_type TEXT NOT NULL CHECK (event_type IN (
        'terminal_observed', 'job_expected', 'job_registered', 'job_started',
        'job_completed', 'job_failed', 'job_cancelled', 'barrier_sealed'
    )),
    job_id TEXT,
    job_kind TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT rag_run_accounting_events_barrier_fkey
        FOREIGN KEY (user_id, session_id, run_id)
        REFERENCES rag_run_accounting_barriers (user_id, session_id, run_id)
        ON DELETE CASCADE,
    CONSTRAINT rag_run_accounting_events_job_fkey
        FOREIGN KEY (user_id, run_id, job_id)
        REFERENCES rag_run_accounting_jobs (user_id, run_id, job_id)
        ON DELETE CASCADE,
    CONSTRAINT rag_run_accounting_events_shape CHECK (
        (event_type IN ('terminal_observed', 'barrier_sealed')
            AND job_id IS NULL AND job_kind IS NULL)
        OR (event_type IN (
                'job_expected', 'job_registered', 'job_started',
                'job_completed', 'job_failed', 'job_cancelled'
            ) AND job_id IS NOT NULL AND job_kind IS NOT NULL)
    )
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_run_accounting_events_run_fact
ON rag_run_accounting_events (user_id, run_id, event_type)
WHERE job_id IS NULL;

CREATE UNIQUE INDEX IF NOT EXISTS idx_run_accounting_events_job_fact
ON rag_run_accounting_events (user_id, run_id, job_id, event_type)
WHERE job_id IS NOT NULL;

CREATE INDEX IF NOT EXISTS idx_run_accounting_events_run_time
ON rag_run_accounting_events (user_id, run_id, event_seq);

DO $$
DECLARE
    delete_action "char";
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'rag_run_accounting_session_fkey'
          AND conrelid = 'rag_run_accounting_barriers'::regclass
    ) THEN
        ALTER TABLE rag_run_accounting_barriers
        ADD CONSTRAINT rag_run_accounting_session_fkey
        FOREIGN KEY (user_id, session_id)
        REFERENCES rag_session_meta (user_id, session_id)
        ON DELETE CASCADE;
    END IF;

    SELECT confdeltype INTO delete_action
    FROM pg_constraint
    WHERE conname = 'rag_run_accounting_jobs_barrier_fkey'
      AND conrelid = 'rag_run_accounting_jobs'::regclass;
    IF delete_action IS DISTINCT FROM 'c' THEN
        ALTER TABLE rag_run_accounting_jobs
            DROP CONSTRAINT IF EXISTS rag_run_accounting_jobs_barrier_fkey;
        ALTER TABLE rag_run_accounting_jobs
            ADD CONSTRAINT rag_run_accounting_jobs_barrier_fkey
            FOREIGN KEY (user_id, run_id)
            REFERENCES rag_run_accounting_barriers (user_id, run_id)
            ON DELETE CASCADE;
    END IF;

    SELECT confdeltype INTO delete_action
    FROM pg_constraint
    WHERE conname = 'rag_run_accounting_events_barrier_fkey'
      AND conrelid = 'rag_run_accounting_events'::regclass;
    IF delete_action IS DISTINCT FROM 'c' THEN
        ALTER TABLE rag_run_accounting_events
            DROP CONSTRAINT IF EXISTS rag_run_accounting_events_barrier_fkey;
        ALTER TABLE rag_run_accounting_events
            ADD CONSTRAINT rag_run_accounting_events_barrier_fkey
            FOREIGN KEY (user_id, session_id, run_id)
            REFERENCES rag_run_accounting_barriers (user_id, session_id, run_id)
            ON DELETE CASCADE;
    END IF;

    SELECT confdeltype INTO delete_action
    FROM pg_constraint
    WHERE conname = 'rag_run_accounting_events_job_fkey'
      AND conrelid = 'rag_run_accounting_events'::regclass;
    IF delete_action IS DISTINCT FROM 'c' THEN
        ALTER TABLE rag_run_accounting_events
            DROP CONSTRAINT IF EXISTS rag_run_accounting_events_job_fkey;
        ALTER TABLE rag_run_accounting_events
            ADD CONSTRAINT rag_run_accounting_events_job_fkey
            FOREIGN KEY (user_id, run_id, job_id)
            REFERENCES rag_run_accounting_jobs (user_id, run_id, job_id)
            ON DELETE CASCADE;
    END IF;
END
$$;

CREATE OR REPLACE FUNCTION enforce_run_accounting_barrier_state()
RETURNS trigger
LANGUAGE plpgsql
AS $$
DECLARE
    terminal_matches BOOLEAN;
    actual_jobs INTEGER;
    unregistered_jobs INTEGER;
BEGIN
    IF TG_OP = 'DELETE' THEN
        IF pg_trigger_depth() > 1 THEN
            RETURN OLD;
        END IF;
        RAISE EXCEPTION 'run accounting barriers are durable';
    END IF;
    IF TG_OP = 'INSERT' THEN
        SELECT EXISTS (
            SELECT 1
            FROM chat_run_events AS event
            WHERE event.global_seq = NEW.terminal_global_seq
              AND event.user_id = NEW.user_id
              AND event.session_id = NEW.session_id
              AND event.run_id = NEW.run_id
              AND event.item_kind = 'emitted_event'
              AND event.event->>'event' = NEW.terminal_event
        ) INTO terminal_matches;
        IF NOT terminal_matches THEN
            RAISE EXCEPTION 'run accounting terminal is not durable';
        END IF;
        RETURN NEW;
    END IF;
    IF (NEW.user_id, NEW.run_id, NEW.session_id, NEW.terminal_event,
        NEW.terminal_global_seq, NEW.expected_job_count,
        NEW.manifest_fingerprint, NEW.created_at)
       IS DISTINCT FROM
       (OLD.user_id, OLD.run_id, OLD.session_id, OLD.terminal_event,
        OLD.terminal_global_seq, OLD.expected_job_count,
        OLD.manifest_fingerprint, OLD.created_at) THEN
        RAISE EXCEPTION 'run accounting barrier identity is immutable';
    END IF;
    IF OLD.sealed_at IS NOT NULL AND NEW.sealed_at IS DISTINCT FROM OLD.sealed_at THEN
        RAISE EXCEPTION 'run accounting barrier seal is immutable';
    END IF;
    IF OLD.sealed_at IS NULL AND NEW.sealed_at IS NOT NULL THEN
        SELECT COUNT(*), COUNT(*) FILTER (WHERE status = 'expected')
        INTO actual_jobs, unregistered_jobs
        FROM rag_run_accounting_jobs
        WHERE user_id = NEW.user_id AND run_id = NEW.run_id;
        IF actual_jobs <> NEW.expected_job_count OR unregistered_jobs <> 0 THEN
            RAISE EXCEPTION 'run accounting manifest is not ready to seal';
        END IF;
    END IF;
    RETURN NEW;
END
$$;

DROP TRIGGER IF EXISTS trg_run_accounting_barrier_state
ON rag_run_accounting_barriers;
CREATE TRIGGER trg_run_accounting_barrier_state
BEFORE INSERT OR UPDATE OR DELETE ON rag_run_accounting_barriers
FOR EACH ROW EXECUTE FUNCTION enforce_run_accounting_barrier_state();

CREATE OR REPLACE FUNCTION enforce_run_accounting_job_state()
RETURNS trigger
LANGUAGE plpgsql
AS $$
DECLARE
    barrier_sealed TIMESTAMPTZ;
BEGIN
    IF TG_OP = 'DELETE' THEN
        IF pg_trigger_depth() > 1 THEN
            RETURN OLD;
        END IF;
        RAISE EXCEPTION 'run accounting jobs are durable';
    END IF;
    SELECT sealed_at INTO barrier_sealed
    FROM rag_run_accounting_barriers
    WHERE user_id = NEW.user_id AND run_id = NEW.run_id;
    IF TG_OP = 'INSERT' THEN
        IF NEW.status <> 'expected' OR barrier_sealed IS NOT NULL THEN
            RAISE EXCEPTION 'accounting jobs must enter as expected before seal';
        END IF;
        RETURN NEW;
    END IF;
    IF (NEW.user_id, NEW.run_id, NEW.job_id, NEW.job_kind, NEW.created_at)
       IS DISTINCT FROM
       (OLD.user_id, OLD.run_id, OLD.job_id, OLD.job_kind, OLD.created_at) THEN
        RAISE EXCEPTION 'run accounting job identity is immutable';
    END IF;
    IF OLD.status = NEW.status THEN
        RETURN NEW;
    END IF;
    IF OLD.status = 'expected' THEN
        IF NEW.status <> 'registered' OR barrier_sealed IS NOT NULL THEN
            RAISE EXCEPTION 'invalid accounting job registration';
        END IF;
    ELSIF OLD.status = 'registered' THEN
        IF NEW.status NOT IN ('running', 'completed', 'failed', 'cancelled') THEN
            RAISE EXCEPTION 'invalid registered accounting job transition';
        END IF;
    ELSIF OLD.status = 'running' THEN
        IF NEW.status NOT IN ('completed', 'failed', 'cancelled') THEN
            RAISE EXCEPTION 'invalid running accounting job transition';
        END IF;
    ELSE
        RAISE EXCEPTION 'terminal accounting job is immutable';
    END IF;
    RETURN NEW;
END
$$;

DROP TRIGGER IF EXISTS trg_run_accounting_job_state
ON rag_run_accounting_jobs;
CREATE TRIGGER trg_run_accounting_job_state
BEFORE INSERT OR UPDATE OR DELETE ON rag_run_accounting_jobs
FOR EACH ROW EXECUTE FUNCTION enforce_run_accounting_job_state();

CREATE OR REPLACE FUNCTION enforce_run_accounting_event_append_only()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    IF TG_OP = 'DELETE' AND pg_trigger_depth() > 1 THEN
        RETURN OLD;
    END IF;
    RAISE EXCEPTION 'run accounting events are append-only';
END
$$;

DROP TRIGGER IF EXISTS trg_run_accounting_event_append_only
ON rag_run_accounting_events;
CREATE TRIGGER trg_run_accounting_event_append_only
BEFORE UPDATE OR DELETE ON rag_run_accounting_events
FOR EACH ROW EXECUTE FUNCTION enforce_run_accounting_event_append_only();
"""


async def ensure_accounting_barrier_schema(conn: asyncpg.Connection) -> None:
    """Install the local/desktop schema; cloud uses the checked-in migration."""

    await conn.execute(_ACCOUNTING_SCHEMA_SQL)


def _canonical_jobs(jobs: Sequence[AccountingJobSpec]) -> tuple[AccountingJobSpec, ...]:
    by_id: dict[str, AccountingJobSpec] = {}
    for job in jobs:
        existing = by_id.get(job.job_id)
        if existing is not None and existing != job:
            raise ValueError(f"job_id {job.job_id!r} has conflicting kinds")
        if existing is not None:
            raise ValueError(f"duplicate accounting job_id {job.job_id!r}")
        by_id[job.job_id] = job
    return tuple(sorted(by_id.values(), key=lambda item: (item.job_id, item.job_kind)))


def accounting_manifest_fingerprint(jobs: Sequence[AccountingJobSpec]) -> str:
    """Digest the exact expected manifest without exposing provider payloads."""

    canonical = _canonical_jobs(jobs)
    return _canonical_sha256(
        [{"job_id": job.job_id, "job_kind": job.job_kind} for job in canonical]
    )


class RunAccountingBarrierStore:
    """Owner-scoped PostgreSQL state machine for post-terminal work.

    ``open_after_terminal``, every ``register_job`` call, and ``seal`` must be
    invoked only after the terminal has been yielded through the transport.
    The database independently verifies that the same terminal is durable;
    transport visibility remains the caller's sequencing responsibility.
    """

    def __init__(self, *, memory: Any) -> None:
        self._memory = memory
        self._schema_ensured = False
        self._schema_lock = asyncio.Lock()

    async def _ensure_schema(self) -> None:
        if self._schema_ensured or getattr(
            self._memory, "_accounting_barrier_schema_ensured", False
        ):
            self._schema_ensured = True
            return
        async with self._schema_lock:
            if self._schema_ensured:
                return
            # Managed/cloud deployments run checked-in migrations and must not
            # grant the application role DDL authority.  Local MemoryService
            # keeps its established first-use bootstrap behaviour.
            if not getattr(self._memory, "_schema_bootstrap_enabled", True):
                self._schema_ensured = True
                return
            async with self._memory._connection() as conn:
                await ensure_accounting_barrier_schema(conn)
            with suppress(AttributeError, TypeError):
                self._memory._accounting_barrier_schema_ensured = True
            self._schema_ensured = True

    async def open_after_terminal(
        self,
        *,
        user_id: str,
        session_id: str,
        run_id: str,
        terminal_event: AccountingTerminalEvent,
        expected_jobs: Sequence[AccountingJobSpec],
    ) -> RunAccountingBarrierSnapshot:
        """Freeze the job manifest after the exact durable terminal exists."""

        await self._ensure_schema()
        owner = _validate_identifier(user_id, field="user_id")
        session = _validate_identifier(session_id, field="session_id")
        run = _validate_identifier(run_id, field="run_id")
        if terminal_event not in {
            "run_completed",
            "run_interrupted",
            "run_failed",
        }:
            raise ValueError("invalid accounting terminal_event")
        jobs = _canonical_jobs(expected_jobs)
        manifest_fingerprint = accounting_manifest_fingerprint(jobs)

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
                SELECT session_id, terminal_event, terminal_global_seq,
                       expected_job_count, manifest_fingerprint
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
                wanted = (
                    session,
                    terminal_event,
                    len(jobs),
                    manifest_fingerprint,
                )
                if stored != wanted:
                    raise AccountingBarrierConflict(
                        "run accounting barrier already has a different manifest"
                    )
                return await self._fetch_snapshot(conn, user_id=owner, run_id=run)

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
                manifest_fingerprint,
            )
            if inserted is None:
                # A concurrent observer won the insert after our initial read.
                # Its transaction has committed before ON CONFLICT returns, so
                # the full manifest is now safe to compare as one immutable fact.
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
                wanted = (
                    session,
                    terminal_event,
                    len(jobs),
                    manifest_fingerprint,
                )
                if stored != wanted:
                    raise AccountingBarrierConflict(
                        "run accounting barrier already has a different manifest"
                    )
                return await self._fetch_snapshot(conn, user_id=owner, run_id=run)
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
            return await self._fetch_snapshot(conn, user_id=owner, run_id=run)

    async def register_job(
        self,
        *,
        user_id: str,
        run_id: str,
        job: AccountingJobSpec,
    ) -> RunAccountingBarrierSnapshot:
        """Register one frozen manifest member before dispatching its task."""

        return await self._transition_job(
            user_id=user_id,
            run_id=run_id,
            job=job,
            target="registered",
        )

    async def mark_job_running(
        self,
        *,
        user_id: str,
        run_id: str,
        job: AccountingJobSpec,
    ) -> RunAccountingBarrierSnapshot:
        """Record physical task admission; repeated starts are idempotent."""

        return await self._transition_job(
            user_id=user_id,
            run_id=run_id,
            job=job,
            target="running",
        )

    async def complete_job(
        self,
        *,
        user_id: str,
        run_id: str,
        job: AccountingJobSpec,
    ) -> RunAccountingBarrierSnapshot:
        return await self._transition_job(
            user_id=user_id,
            run_id=run_id,
            job=job,
            target="completed",
        )

    async def fail_job(
        self,
        *,
        user_id: str,
        run_id: str,
        job: AccountingJobSpec,
    ) -> RunAccountingBarrierSnapshot:
        return await self._transition_job(
            user_id=user_id,
            run_id=run_id,
            job=job,
            target="failed",
        )

    async def cancel_job(
        self,
        *,
        user_id: str,
        run_id: str,
        job: AccountingJobSpec,
    ) -> RunAccountingBarrierSnapshot:
        return await self._transition_job(
            user_id=user_id,
            run_id=run_id,
            job=job,
            target="cancelled",
        )

    async def _transition_job(
        self,
        *,
        user_id: str,
        run_id: str,
        job: AccountingJobSpec,
        target: Literal["registered", "running", "completed", "failed", "cancelled"],
    ) -> RunAccountingBarrierSnapshot:
        await self._ensure_schema()
        owner = _validate_identifier(user_id, field="user_id")
        run = _validate_identifier(run_id, field="run_id")
        event_type = {
            "registered": "job_registered",
            "running": "job_started",
            "completed": "job_completed",
            "failed": "job_failed",
            "cancelled": "job_cancelled",
        }[target]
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
                raise AccountingBarrierNotFound("run accounting barrier not found")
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
                    "job is not a member of the frozen accounting manifest"
                )
            current = str(row["status"])
            if current == target:
                return await self._fetch_snapshot(conn, user_id=owner, run_id=run)
            if target == "registered":
                if barrier["sealed_at"] is not None:
                    raise AccountingJobTransitionError(
                        "cannot register an accounting job after seal"
                    )
                allowed = current == "expected"
            elif target == "running":
                allowed = current == "registered"
            else:
                allowed = current in {"registered", "running"}
            if not allowed:
                raise AccountingJobTransitionError(
                    f"invalid accounting job transition {current!r} -> {target!r}"
                )

            if target == "registered":
                timestamps = "registered_at = NOW()"
            elif target == "running":
                timestamps = "started_at = NOW()"
            else:
                timestamps = "terminal_at = NOW()"
            await conn.execute(
                f"""
                UPDATE rag_run_accounting_jobs
                SET status = $4, {timestamps}, updated_at = NOW()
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
            return await self._fetch_snapshot(conn, user_id=owner, run_id=run)

    async def seal(
        self,
        *,
        user_id: str,
        run_id: str,
    ) -> RunAccountingBarrierSnapshot:
        """Seal only after every expected job has been registered.

        Jobs may finish after the seal.  Consumers must additionally require
        ``snapshot.quiescent``; a seal is a manifest-completeness barrier, not
        a success assertion.
        """

        await self._ensure_schema()
        owner = _validate_identifier(user_id, field="user_id")
        run = _validate_identifier(run_id, field="run_id")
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
                raise AccountingBarrierNotFound("run accounting barrier not found")
            if barrier["sealed_at"] is not None:
                return await self._fetch_snapshot(conn, user_id=owner, run_id=run)
            counts = await conn.fetchrow(
                """
                SELECT COUNT(*) AS actual_jobs,
                       COUNT(*) FILTER (WHERE status <> 'expected') AS registered_jobs
                FROM rag_run_accounting_jobs
                WHERE user_id = $1 AND run_id = $2
                """,
                owner,
                run,
            )
            expected = int(barrier["expected_job_count"])
            actual = int(counts["actual_jobs"])
            registered = int(counts["registered_jobs"])
            if actual != expected or registered != expected:
                raise AccountingBarrierNotReady(
                    "all expected accounting jobs must be registered before seal"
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
            return await self._fetch_snapshot(conn, user_id=owner, run_id=run)

    async def get(
        self,
        *,
        user_id: str,
        run_id: str,
    ) -> RunAccountingBarrierSnapshot:
        """Return one owner-scoped barrier or raise a non-leaking 404 signal."""

        await self._ensure_schema()
        owner = _validate_identifier(user_id, field="user_id")
        run = _validate_identifier(run_id, field="run_id")
        async with self._memory._connection() as conn:
            return await self._fetch_snapshot(conn, user_id=owner, run_id=run)

    @staticmethod
    async def _fetch_snapshot(
        conn: asyncpg.Connection,
        *,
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
                   COUNT(*) FILTER (WHERE status <> 'expected') AS registered_jobs,
                   COUNT(*) FILTER (WHERE status IN (
                       'completed', 'failed', 'cancelled'
                   )) AS terminal_jobs,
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
        kinds: dict[str, AccountingJobKindSummary] = {}
        for row in rows:
            kinds[str(row["job_kind"])] = AccountingJobKindSummary(
                expected_jobs=int(row["expected_jobs"]),
                registered_jobs=int(row["registered_jobs"]),
                terminal_jobs=int(row["terminal_jobs"]),
                failed_jobs=int(row["failed_jobs"]),
                cancelled_jobs=int(row["cancelled_jobs"]),
            )
        return RunAccountingBarrierSnapshot(
            run_id=str(barrier["run_id"]),
            session_id=str(barrier["session_id"]),
            terminal_event=str(barrier["terminal_event"]),  # type: ignore[arg-type]
            sealed=barrier["sealed_at"] is not None,
            expected_jobs=int(barrier["expected_job_count"]),
            registered_jobs=sum(value.registered_jobs for value in kinds.values()),
            terminal_jobs=sum(value.terminal_jobs for value in kinds.values()),
            failed_jobs=sum(value.failed_jobs for value in kinds.values()),
            cancelled_jobs=sum(value.cancelled_jobs for value in kinds.values()),
            manifest_fingerprint=str(barrier["manifest_fingerprint"]),
            job_kind_summaries=kinds,
            updated_at=barrier["updated_at"],
        )


@dataclass(frozen=True, slots=True)
class AccountingJob:
    """Executable handle for one member of a sealed post-terminal manifest.

    Callers supply only the job implementation.  This module owns every state
    transition, including cancellation and failure, so task implementations
    cannot accidentally leave the durable barrier looking quiescent.
    """

    store: RunAccountingBarrierStore
    user_id: str
    run_id: str
    spec: AccountingJobSpec

    async def execute(self, operation: Callable[[], Awaitable[None]]) -> None:
        await self.store.mark_job_running(
            user_id=self.user_id,
            run_id=self.run_id,
            job=self.spec,
        )
        try:
            await operation()
        except asyncio.CancelledError:
            with suppress(Exception):
                await self.store.cancel_job(
                    user_id=self.user_id,
                    run_id=self.run_id,
                    job=self.spec,
                )
            raise
        except Exception as exc:
            with suppress(Exception):
                await self.store.fail_job(
                    user_id=self.user_id,
                    run_id=self.run_id,
                    job=self.spec,
                )
            raise AccountingJobExecutionError(
                f"post-terminal job {self.spec.job_kind!r} failed"
            ) from exc
        await self.store.complete_job(
            user_id=self.user_id,
            run_id=self.run_id,
            job=self.spec,
        )


async def open_accounting_manifest(
    *,
    store: RunAccountingBarrierStore,
    user_id: str,
    session_id: str,
    run_id: str,
    terminal_event: AccountingTerminalEvent,
    job_kinds: Sequence[str],
) -> Mapping[str, AccountingJob]:
    """Freeze, register, and seal the complete post-terminal job manifest.

    Job kinds are unique for the current runtime contract.  The deterministic
    ids make opening the same manifest idempotent after process retries while a
    changed manifest still fails closed in ``RunAccountingBarrierStore``.
    """

    normalized_kinds = tuple(_validate_job_kind(kind) for kind in job_kinds)
    if len(set(normalized_kinds)) != len(normalized_kinds):
        raise ValueError("post-terminal accounting job kinds must be unique")
    specs = tuple(
        AccountingJobSpec(
            job_id=f"{run_id}:{kind}:0001",
            job_kind=kind,
        )
        for kind in normalized_kinds
    )
    await store.open_after_terminal(
        user_id=user_id,
        session_id=session_id,
        run_id=run_id,
        terminal_event=terminal_event,
        expected_jobs=specs,
    )
    for spec in specs:
        await store.register_job(
            user_id=user_id,
            run_id=run_id,
            job=spec,
        )
    await store.seal(user_id=user_id, run_id=run_id)
    return {
        spec.job_kind: AccountingJob(
            store=store,
            user_id=user_id,
            run_id=run_id,
            spec=spec,
        )
        for spec in specs
    }


@lru_cache(maxsize=8)
def accounting_barrier_store_for(memory: Any) -> RunAccountingBarrierStore:
    """Reuse one schema lock/store per process-local MemoryService instance."""

    return RunAccountingBarrierStore(memory=memory)


__all__ = [
    "ACCOUNTING_BARRIER_CONTRACT_FINGERPRINT",
    "ACCOUNTING_BARRIER_CONTRACT_VERSION",
    "AccountingBarrierConflict",
    "AccountingBarrierError",
    "AccountingBarrierNotFound",
    "AccountingBarrierNotReady",
    "AccountingJob",
    "AccountingJobExecutionError",
    "AccountingJobKindSummary",
    "AccountingJobSpec",
    "AccountingJobTransitionError",
    "AccountingTerminalNotObserved",
    "RunAccountingBarrierSnapshot",
    "RunAccountingBarrierStore",
    "accounting_barrier_store_for",
    "accounting_manifest_fingerprint",
    "ensure_accounting_barrier_schema",
    "open_accounting_manifest",
]
