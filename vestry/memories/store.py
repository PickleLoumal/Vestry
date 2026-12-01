"""SQLite memory jobs, ported from codex-rs/state/src/runtime/memories.rs.

The SQL is copied from the pinned source. Session metadata remains owned by
Vestry's runtime store; it is supplied to selection rather than duplicated here.
"""

import json
import os
import sqlite3
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

from .config import (
    DEFAULT_RETRY_REMAINING,
    JOB_LEASE_SECONDS,
    JOB_RETRY_DELAY_SECONDS,
)

_SQL_ROOT = Path(__file__).parent / "sql"
_QUERIES = json.loads((_SQL_ROOT / "queries.json").read_text())
STAGE1 = "memory_stage1"
PHASE2 = "memory_consolidate_global"


@dataclass(frozen=True, slots=True)
class Claim:
    status: str
    ownership_token: str | None = None
    input_watermark: float = 0


class MemoryBudgetExceeded(RuntimeError):
    """A logical memory job must stop issuing provider requests."""

    def __init__(self, dimension: str, used: int, limit: int):
        self.dimension, self.used, self.limit = dimension, used, limit
        super().__init__(
            f"Memory job background budget exhausted: {dimension} {used}/{limit}"
        )


class MemoryStore:
    def __init__(self, path: Path, *, clock: Callable[[], float] = time.time) -> None:
        self.path, self.clock = path, clock
        path.parent.mkdir(parents=True, exist_ok=True)
        with self.transaction() as db:
            version = db.execute("PRAGMA user_version").fetchone()[0]
            for index, name in enumerate(
                (
                    "0001_memories.sql",
                    "0002_consolidation_progress.sql",
                    "0003_organization_history.sql",
                    "0004_job_recovery.sql",
                    "0005_exhausted_jobs.sql",
                ),
                1,
            ):
                if version < index:
                    for statement in (_SQL_ROOT / name).read_text().split(";"):
                        if statement.strip():
                            db.execute(statement)
                    db.execute(f"PRAGMA user_version={index}")

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        db = sqlite3.connect(self.path, timeout=30, isolation_level=None)
        db.row_factory = sqlite3.Row
        try:
            db.execute("BEGIN IMMEDIATE")
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    @staticmethod
    def _enqueue(db: sqlite3.Connection, watermark: float) -> None:
        db.execute(
            "UPDATE jobs SET request_count=0, token_count=0, cost_usd_ticks=0, "
            "checkpoint=NULL WHERE kind=? AND job_key='global' AND status='done'",
            (PHASE2,),
        )
        db.execute(
            _QUERIES["enqueue_global_consolidation_with_executor"][0],
            (PHASE2, "global", DEFAULT_RETRY_REMAINING, watermark),
        )

    def enqueue_consolidation(self, watermark: float | None = None) -> None:
        with self.transaction() as db:
            self._enqueue(db, int(self.clock()) if watermark is None else watermark)

    def claim_stage1(
        self,
        thread_id: str,
        worker_id: str,
        source_updated_at: float,
        *,
        max_running_jobs: int,
        user_requested: bool = False,
        lease_seconds: int = JOB_LEASE_SECONDS,
    ) -> Claim:
        now, token = int(self.clock()), str(uuid4())
        queries = _QUERIES["try_claim_stage1_job"]
        with self.transaction() as db:
            output = db.execute(queries[0], (thread_id,)).fetchone()
            job = db.execute(queries[1], (STAGE1, thread_id)).fetchone()
            if (output and output[0] >= source_updated_at) or (
                job and job[0] is not None and job[0] >= source_updated_at
            ):
                return Claim("skipped_up_to_date")
            if job and job["status"] == "budget_exhausted":
                if not user_requested:
                    return Claim("skipped_budget_exhausted")
                self._renew_budget(db, STAGE1, thread_id)
            db.execute(
                "UPDATE jobs SET request_count=0, token_count=0, cost_usd_ticks=0 "
                "WHERE kind=? AND job_key=? AND status='done'",
                (STAGE1, thread_id),
            )
            if user_requested:
                db.execute(
                    "UPDATE jobs SET retry_at=NULL, retry_remaining=? "
                    "WHERE kind=? AND job_key=? AND status='error'",
                    (DEFAULT_RETRY_REMAINING, STAGE1, thread_id),
                )
            changed = db.execute(
                queries[2],
                (
                    STAGE1,
                    thread_id,
                    worker_id,
                    token,
                    now,
                    now + max(0, lease_seconds),
                    DEFAULT_RETRY_REMAINING,
                    source_updated_at,
                    STAGE1,
                    now,
                    max_running_jobs,
                    DEFAULT_RETRY_REMAINING,
                    max_running_jobs,
                ),
            ).rowcount
            if changed:
                return Claim("claimed", token, source_updated_at)
            job = db.execute(queries[3], (STAGE1, thread_id)).fetchone()
            if job:
                if job["retry_remaining"] <= 0:
                    return Claim("skipped_retry_exhausted")
                if job["retry_at"] is not None and job["retry_at"] > now:
                    return Claim("skipped_retry_backoff")
            return Claim("skipped_running")

    def finish_stage1(
        self,
        thread_id: str,
        token: str,
        source_updated_at: float,
        *,
        summary: str,
        slug: str,
    ) -> bool:
        now = int(self.clock())
        has_output = bool(summary)
        queries = _QUERIES[
            "mark_stage1_job_succeeded"
            if has_output
            else "mark_stage1_job_succeeded_no_output"
        ]
        with self.transaction() as db:
            if not db.execute(queries[0], (now, STAGE1, thread_id, token)).rowcount:
                return False
            if has_output:
                db.execute(
                    queries[1], (thread_id, source_updated_at, "", summary, slug, now)
                )
                self._enqueue(db, source_updated_at)
            else:
                watermark = db.execute(
                    queries[1], (STAGE1, thread_id, token)
                ).fetchone()[0]
                if db.execute(queries[2], (thread_id,)).rowcount:
                    self._enqueue(db, watermark)
            return True

    def fail_stage1(self, thread_id: str, token: str, reason: str) -> bool:
        now = int(self.clock())
        with self.transaction() as db:
            return bool(
                db.execute(
                    _QUERIES["mark_stage1_job_failed"][0],
                    (
                        now,
                        now + JOB_RETRY_DELAY_SECONDS,
                        reason,
                        STAGE1,
                        thread_id,
                        token,
                    ),
                ).rowcount
            )

    def job(self, kind: str, job_key: str) -> dict | None:
        with self.transaction() as db:
            row = db.execute(
                "SELECT * FROM jobs WHERE kind=? AND job_key=?", (kind, job_key)
            ).fetchone()
            return dict(row) if row else None

    def reserve_request(
        self,
        kind: str,
        job_key: str,
        token: str,
        *,
        max_requests: int,
        max_tokens: int,
        max_cost: int,
    ) -> None:
        # Synchronous transaction before the network await: concurrent reviewers,
        # reconnects and crashed workers cannot refund or race the admission.
        with self.transaction() as db:
            changed = db.execute(
                "UPDATE jobs SET request_count=request_count+1 WHERE kind=? "
                "AND job_key=? AND status='running' AND ownership_token=? "
                "AND lease_until>? AND request_count<? AND token_count<? "
                "AND cost_usd_ticks<?",
                (
                    kind,
                    job_key,
                    token,
                    self.clock(),
                    max_requests,
                    max_tokens,
                    max_cost,
                ),
            ).rowcount
            if not changed:
                owner = db.execute(
                    "SELECT status, ownership_token, lease_until, request_count, "
                    "token_count, cost_usd_ticks FROM jobs "
                    "WHERE kind=? AND job_key=?",
                    (kind, job_key),
                ).fetchone()
                if (
                    not owner
                    or owner[0] != "running"
                    or owner[1] != token
                    or (owner[2] or 0) <= self.clock()
                ):
                    raise RuntimeError("Memory lease lost before provider request")
                for dimension, used, limit in (
                    ("requests", owner[3], max_requests),
                    ("tokens", owner[4], max_tokens),
                    ("cost_usd_ticks", owner[5], max_cost),
                ):
                    if used >= limit:
                        raise MemoryBudgetExceeded(dimension, used, limit)

    def account_response(
        self,
        kind: str,
        job_key: str,
        token: str,
        *,
        response_id: str,
        tokens: int,
        cost: int,
    ) -> None:
        with self.transaction() as db:
            # Keep late usage even after cancellation, but never charge a new job.
            job = db.execute(
                "SELECT ownership_token FROM jobs WHERE kind=? AND job_key=?",
                (kind, job_key),
            ).fetchone()
            if not job or job[0] != token:
                return
            if db.execute(
                "INSERT OR IGNORE INTO job_usage_receipts VALUES (?,?,?)",
                (kind, job_key, response_id),
            ).rowcount:
                db.execute(
                    "UPDATE jobs SET token_count=token_count+?, "
                    "cost_usd_ticks=cost_usd_ticks+? WHERE kind=? AND job_key=?",
                    (tokens, cost, kind, job_key),
                )

    def save_checkpoint(self, token: str, payload: dict | None) -> None:
        with self.transaction() as db:
            if not db.execute(
                "UPDATE jobs SET checkpoint=? WHERE kind=? AND job_key='global' "
                "AND status='running' AND ownership_token=? AND lease_until>?",
                (
                    json.dumps(payload) if payload is not None else None,
                    PHASE2,
                    token,
                    self.clock(),
                ),
            ).rowcount:
                raise RuntimeError("Memory lease lost before checkpoint")

    def release_job(self, kind: str, job_key: str, token: str) -> bool:
        """Interrupted work stays pending without consuming retries."""
        with self.transaction() as db:
            return bool(
                db.execute(
                    """UPDATE jobs SET status='pending',
                worker_id=NULL, ownership_token=NULL, lease_until=NULL,
                retry_at=NULL, finished_at=NULL, last_error=NULL
                WHERE kind=? AND job_key=? AND status='running'
                AND ownership_token=?""",
                    (kind, job_key, token),
                ).rowcount
            )

    def recover_abandoned_jobs(self) -> None:
        """Reclaim a crashed local process's work; a live process keeps its lease."""
        with self.transaction() as db:
            running = db.execute(
                "SELECT kind, job_key, worker_id, ownership_token FROM jobs "
                "WHERE kind IN (?, ?) AND status='running'",
                (STAGE1, PHASE2),
            ).fetchall()
        for job in running:
            worker = job["worker_id"] or ""
            pid, separator, _ = worker.partition(":")
            if not separator or not pid.isdecimal():
                continue
            try:
                os.kill(int(pid), 0)
            except ProcessLookupError:
                self.release_job(job["kind"], job["job_key"], job["ownership_token"])
            except PermissionError:
                continue

    def consolidation_due(self) -> bool:
        """Check the maintenance schedule without loading a workspace checkpoint."""
        now = int(self.clock())
        with self.transaction() as db:
            row = db.execute(
                "SELECT 1 FROM jobs WHERE kind=? AND job_key='global' "
                "AND status NOT IN ('done', 'budget_exhausted') "
                "AND retry_remaining>0 AND COALESCE(retry_at, 0)<=? "
                "AND (status!='running' OR COALESCE(lease_until, 0)<=?)",
                (PHASE2, now, now),
            ).fetchone()
            return row is not None

    def claim_phase2(
        self,
        worker_id: str,
        *,
        lease_seconds: int = JOB_LEASE_SECONDS,
        user_requested: bool = False,
    ) -> Claim:
        now, token = int(self.clock()), str(uuid4())
        queries = _QUERIES["try_claim_global_phase2_job"]
        with self.transaction() as db:
            job = db.execute(
                "SELECT * FROM jobs WHERE kind=? AND job_key=?", (PHASE2, "global")
            ).fetchone()
            if job is None:
                db.execute(
                    queries[1],
                    (
                        PHASE2,
                        "global",
                        worker_id,
                        token,
                        now,
                        now + max(0, lease_seconds),
                        DEFAULT_RETRY_REMAINING,
                    ),
                )
                return Claim("claimed", token, 0)
            if job["status"] == "budget_exhausted":
                if not user_requested:
                    return Claim("skipped_budget_exhausted")
                self._renew_budget(db, PHASE2, "global")
            if not user_requested and job["retry_remaining"] <= 0:
                return Claim("skipped_retry_exhausted")
            if (
                not user_requested
                and job["retry_at"] is not None
                and job["retry_at"] > now
            ):
                return Claim("skipped_retry_unavailable")
            if (
                job["status"] == "running"
                and job["lease_until"] is not None
                and job["lease_until"] > now
            ):
                return Claim("skipped_running")
            if not user_requested and job["status"] == "done":
                return Claim("skipped_up_to_date")
            changed = db.execute(
                queries[2],
                (
                    worker_id,
                    token,
                    now,
                    now + max(0, lease_seconds),
                    PHASE2,
                    "global",
                    now,
                    max(now, job["retry_at"] or 0) if user_requested else now,
                    now,
                ),
            ).rowcount
            return (
                Claim("claimed", token, job["input_watermark"] or 0)
                if changed
                else Claim("skipped_running")
            )

    def heartbeat_phase2(self, token: str) -> bool:
        with self.transaction() as db:
            return bool(
                db.execute(
                    _QUERIES["heartbeat_global_phase2_job"][0],
                    (int(self.clock()) + JOB_LEASE_SECONDS, PHASE2, "global", token),
                ).rowcount
            )

    def acknowledge_sources(self, sources: dict[str, float]) -> None:
        """Recover acknowledgements from the authoritative published revision."""
        with self.transaction() as db:
            for thread_id, version in sources.items():
                db.execute(
                    "UPDATE stage1_outputs SET selected_for_phase2=1, "
                    "selected_for_phase2_source_updated_at=? WHERE thread_id=? "
                    "AND source_updated_at=?",
                    (version, thread_id, version),
                )
            db.execute(
                "UPDATE consolidation_progress SET max_thread_count = "
                "MAX(max_thread_count, ?)",
                (len(sources),),
            )

    def finish_phase2(
        self, token: str, watermark: float, selected: list[dict] | None
    ) -> bool:
        # Publication is already durable. A failed DB acknowledgement is recoverable
        # from its source manifest and must never roll the Git ref back.
        with self.transaction() as db:
            if not db.execute(
                _QUERIES["mark_global_phase2_job_succeeded_row"][0],
                (int(self.clock()), watermark, PHASE2, "global", token),
            ).rowcount:
                return False
            for row in selected or []:
                db.execute(
                    _QUERIES["mark_global_phase2_job_succeeded"][0],
                    (
                        row["source_updated_at"],
                        row["thread_id"],
                        row["source_updated_at"],
                    ),
                )
            db.execute(
                "UPDATE consolidation_progress SET max_thread_count = "
                "MAX(max_thread_count, "
                "(SELECT count(*) FROM stage1_outputs WHERE selected_for_phase2=1))"
            )
            db.execute(
                "UPDATE jobs SET status='pending' WHERE kind=? AND job_key='global' "
                "AND input_watermark > ?",
                (PHASE2, watermark),
            )
            return True

    def fail_phase2(self, token: str, reason: str, *, if_unowned: bool = False) -> bool:
        now = int(self.clock())
        name = (
            "mark_global_phase2_job_failed_if_unowned"
            if if_unowned
            else "mark_global_phase2_job_failed"
        )
        with self.transaction() as db:
            return bool(
                db.execute(
                    _QUERIES[name][0],
                    (
                        now,
                        now + JOB_RETRY_DELAY_SECONDS,
                        reason,
                        PHASE2,
                        "global",
                        token,
                    ),
                ).rowcount
            )

    @staticmethod
    def _renew_budget(db, kind: str, key: str) -> None:
        db.execute(
            "UPDATE jobs SET request_count=0, token_count=0, cost_usd_ticks=0, "
            "retry_remaining=?, retry_at=NULL WHERE kind=? AND job_key=?",
            (DEFAULT_RETRY_REMAINING, kind, key),
        )

    def exhaust_job(self, kind: str, key: str, token: str, reason: str) -> None:
        with self.transaction() as db:
            db.execute(
                "UPDATE jobs SET status='budget_exhausted', finished_at=?, "
                "lease_until=NULL, retry_at=NULL, last_error=? "
                "WHERE kind=? AND job_key=? AND status='running' AND ownership_token=?",
                (int(self.clock()), reason, kind, key, token),
            )

    def phase2_inputs(
        self, *, limit: int, enabled_threads: dict[str, dict]
    ) -> list[dict]:
        if limit == 0:
            return []
        with self.transaction() as db:
            page_size, offset, selected = min(limit, 512), 0, []
            while len(selected) < limit:
                rows = db.execute(
                    """SELECT * FROM stage1_outputs
                WHERE (length(trim(raw_memory)) > 0
                    OR length(trim(rollout_summary)) > 0)
                AND (selected_for_phase2_source_updated_at IS NULL
                     OR selected_for_phase2_source_updated_at < source_updated_at)
                ORDER BY source_updated_at, thread_id
                LIMIT ? OFFSET ?""",
                    (page_size, offset),
                ).fetchall()
                if not rows:
                    break
                offset += len(rows)
                for row in rows:
                    if row["thread_id"] in enabled_threads:
                        selected.append(
                            {**enabled_threads[row["thread_id"]], **dict(row)}
                        )
                        if len(selected) == limit:
                            break
            return sorted(selected, key=lambda row: row["thread_id"])

    def withdrawn_threads(self) -> set[str]:
        with self.transaction() as db:
            return {
                row[0]
                for row in db.execute(
                    "SELECT job_key FROM jobs WHERE kind=? AND status='done' "
                    "AND NOT EXISTS (SELECT 1 FROM stage1_outputs WHERE "
                    "thread_id=job_key)",
                    (STAGE1,),
                )
            }

    def delete_thread(self, thread_id: str) -> None:
        with self.transaction() as db:
            row = db.execute(
                "SELECT selected_for_phase2 FROM stage1_outputs WHERE thread_id=?",
                (thread_id,),
            ).fetchone()
            db.execute(
                "DELETE FROM job_usage_receipts WHERE kind=? AND job_key=?",
                (STAGE1, thread_id),
            )
            db.execute("DELETE FROM stage1_outputs WHERE thread_id=?", (thread_id,))
            db.execute(
                "DELETE FROM jobs WHERE kind=? AND job_key=?", (STAGE1, thread_id)
            )
            if row and row[0]:
                self._enqueue(db, int(self.clock()))

    def record_usage(self, thread_ids: list[str]) -> int:
        with self.transaction() as db:
            return sum(
                db.execute(
                    "UPDATE stage1_outputs SET usage_count=COALESCE(usage_count,0)+1, "
                    "last_usage=? WHERE thread_id=?",
                    (int(self.clock()), thread_id),
                ).rowcount
                for thread_id in thread_ids
            )

    def status(self) -> dict:
        with self.transaction() as db:
            return {
                "jobs": [
                    dict(row)
                    for row in db.execute("SELECT * FROM jobs ORDER BY kind,job_key")
                ],
                "output_count": db.execute(
                    "SELECT count(*) FROM stage1_outputs"
                ).fetchone()[0],
                "max_thread_count": db.execute(
                    "SELECT max_thread_count FROM consolidation_progress"
                ).fetchone()[0],
            }

    def max_consolidated_threads(self) -> int:
        with self.transaction() as db:
            return db.execute(
                "SELECT max_thread_count FROM consolidation_progress"
            ).fetchone()[0]

    def enqueue_forgetting_if_selected(self, thread_id: str) -> None:
        with self.transaction() as db:
            row = db.execute(
                "SELECT selected_for_phase2 FROM stage1_outputs WHERE thread_id=?",
                (thread_id,),
            ).fetchone()
            if row and row[0]:
                self._enqueue(db, int(self.clock()))

    def record_organization(self, payload: dict) -> None:
        with self.transaction() as db:
            db.execute(
                "INSERT INTO organization_history "
                "(id, started_at, updated_at, payload) "
                "VALUES (?, ?, ?, ?) ON CONFLICT(id) DO UPDATE SET "
                "updated_at=excluded.updated_at, payload=excluded.payload",
                (
                    payload["id"],
                    payload["started_at"],
                    payload["updated_at"],
                    json.dumps(payload, ensure_ascii=False),
                ),
            )

    def organization_history(self, limit: int = 30) -> list[dict]:
        with self.transaction() as db:
            return [
                json.loads(row[0])
                for row in db.execute(
                    "SELECT payload FROM organization_history "
                    "ORDER BY started_at DESC LIMIT ?",
                    (limit,),
                )
            ]

    def clear(self) -> None:
        with self.transaction() as db:
            db.execute("DELETE FROM job_usage_receipts")
            db.execute("DELETE FROM organization_history")
            db.execute("DELETE FROM stage1_outputs")
            db.execute("DELETE FROM jobs WHERE kind IN (?,?)", (STAGE1, PHASE2))
            db.execute("UPDATE consolidation_progress SET max_thread_count=0")
