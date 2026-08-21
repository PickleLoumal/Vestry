"""Revisioned storage for the user's current Dream profile document."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

import asyncpg

DREAM_PROFILE_TITLE = "Dream financial profile"


class DreamProfileConflictError(RuntimeError):
    """Raised when a write is based on a stale Dream profile revision."""


@dataclass(frozen=True, slots=True)
class DreamProfileBlock:
    user_id: str
    title: str
    content_markdown: str
    id: UUID | None = None
    current_revision_id: UUID | None = None
    current_revision_no: int | None = None
    exists: bool = False
    source: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class DreamProfileRevision:
    id: UUID
    user_id: str
    revision_no: int
    source: str
    title: str
    title_before: str
    base_revision_id: UUID | None
    evaluation_id: UUID | None
    content_before: str
    content_after: str
    evaluation_decision: str | None = None
    automation_id: str | None = None
    automation_run_id: str | None = None
    automation_attempt_id: str | None = None
    created_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class DreamProfileStatus:
    user_id: str
    exists: bool
    current_revision_id: UUID | None
    current_revision_no: int | None
    last_seen_revision_id: UUID | None
    last_seen_revision_no: int | None
    updated_at: datetime | None

    @property
    def has_unseen_changes(self) -> bool:
        return bool(
            self.current_revision_no is not None
            and self.current_revision_no > (self.last_seen_revision_no or 0)
        )


@dataclass(frozen=True, slots=True)
class DreamProfileSnapshot:
    revision_id: UUID | None
    revision_no: int
    title: str
    content_markdown: str
    source: str | None
    created_at: datetime | None
    evaluation_id: UUID | None = None
    evaluation_decision: str | None = None
    automation_id: str | None = None
    automation_run_id: str | None = None
    automation_attempt_id: str | None = None


@dataclass(frozen=True, slots=True)
class DreamConsolidationSnapshotRecord:
    """Immutable generation-time input owned by the Dream domain."""

    user_id: str
    snapshot_id: str
    base_revision_id: UUID | None
    payload: dict[str, Any]
    created_at: datetime
    expires_at: datetime


@dataclass(frozen=True, slots=True)
class DreamProfileComparison:
    base: DreamProfileSnapshot
    head: DreamProfileSnapshot


class DreamProfileService:
    """Read and revision-safely replace the user's Dream profile document."""

    def __init__(self, *, memory_service: Any) -> None:
        self._memory = memory_service

    async def save_consolidation_snapshot(
        self,
        *,
        user_id: str,
        snapshot_id: str,
        base_revision_id: UUID | None,
        payload: dict[str, Any],
    ) -> DreamConsolidationSnapshotRecord:
        """Issue an immutable snapshot, idempotently, before exposing its ID."""

        encoded = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
        async with self._memory._connection() as conn, conn.transaction():
            await conn.execute(
                """
                DELETE FROM rag_dream_consolidation_snapshots AS snapshot
                WHERE snapshot.user_id = $1
                  AND snapshot.expires_at <= NOW()
                  AND NOT EXISTS (
                      SELECT 1
                      FROM rag_dream_profile_evaluations AS evaluation
                      WHERE evaluation.user_id = snapshot.user_id
                        AND evaluation.snapshot_id = snapshot.snapshot_id
                  )
                """,
                user_id,
            )
            await conn.execute(
                """
                INSERT INTO rag_dream_consolidation_snapshots (
                    user_id, snapshot_id, base_revision_id, payload
                )
                VALUES ($1, $2, $3, $4::jsonb)
                ON CONFLICT (user_id, snapshot_id) DO NOTHING
                """,
                user_id,
                snapshot_id,
                base_revision_id,
                encoded,
            )
            row = await conn.fetchrow(
                """
                SELECT user_id, snapshot_id, base_revision_id, payload,
                       created_at, expires_at
                FROM rag_dream_consolidation_snapshots
                WHERE user_id = $1 AND snapshot_id = $2
                """,
                user_id,
                snapshot_id,
            )
        if row is None:
            raise RuntimeError("issued Dream snapshot was not visible")
        record = self._row_to_consolidation_snapshot(row)
        if record.base_revision_id != base_revision_id or record.payload != payload:
            raise RuntimeError("Dream snapshot identity collision")
        return record

    async def get_consolidation_snapshot(
        self,
        *,
        user_id: str,
        snapshot_id: str,
    ) -> DreamConsolidationSnapshotRecord | None:
        async with self._memory._connection() as conn:
            row = await conn.fetchrow(
                """
                SELECT user_id, snapshot_id, base_revision_id, payload,
                       created_at, expires_at
                FROM rag_dream_consolidation_snapshots
                WHERE user_id = $1 AND snapshot_id = $2 AND expires_at > NOW()
                """,
                user_id,
                snapshot_id,
            )
        return (
            self._row_to_consolidation_snapshot(row) if row is not None else None
        )

    async def get_current(self, *, user_id: str) -> DreamProfileBlock:
        async with self._memory._connection() as conn:
            row = await conn.fetchrow(
                """
                SELECT id, user_id, title, current_revision_id, current_revision_no,
                       content_markdown, source, created_at, updated_at
                FROM rag_dream_profile_blocks
                WHERE user_id = $1
                """,
                user_id,
            )
        if row is None:
            return DreamProfileBlock(
                user_id=user_id,
                title=DREAM_PROFILE_TITLE,
                content_markdown="",
                exists=False,
            )
        return self._row_to_block(row, exists=True)

    async def write_document(
        self,
        *,
        user_id: str,
        title: str,
        base_revision_id: UUID | None,
        content_markdown: str,
        source: str = "user_edit",
        mark_seen: bool = False,
        evaluation_id: UUID | None = None,
        conn: asyncpg.Connection | None = None,
    ) -> DreamProfileBlock:
        normalized_title = title.strip()
        if not normalized_title:
            raise ValueError("Dream profile title is required")
        normalized_content = content_markdown.replace("\r\n", "\n").strip()

        if conn is not None:
            return await self._write_document_on_conn(
                conn,
                user_id=user_id,
                title=normalized_title,
                base_revision_id=base_revision_id,
                content_markdown=normalized_content,
                source=source,
                mark_seen=mark_seen,
                evaluation_id=evaluation_id,
            )

        async with self._memory._connection() as fresh, fresh.transaction():
            return await self._write_document_on_conn(
                fresh,
                user_id=user_id,
                title=normalized_title,
                base_revision_id=base_revision_id,
                content_markdown=normalized_content,
                source=source,
                mark_seen=mark_seen,
                evaluation_id=evaluation_id,
            )

    async def _write_document_on_conn(
        self,
        conn: asyncpg.Connection,
        *,
        user_id: str,
        title: str,
        base_revision_id: UUID | None,
        content_markdown: str,
        source: str,
        mark_seen: bool,
        evaluation_id: UUID | None,
    ) -> DreamProfileBlock:
        # A missing row cannot be protected by SELECT ... FOR UPDATE. The
        # transaction-scoped advisory lock serializes both first creation and
        # later writes for the same owner, preserving one linear revision chain.
        await conn.execute(
            "SELECT pg_advisory_xact_lock(hashtextextended($1, 0))",
            user_id,
        )
        row = await conn.fetchrow(
            """
            SELECT id, user_id, title, current_revision_id, current_revision_no,
                   content_markdown, source, created_at, updated_at
            FROM rag_dream_profile_blocks
            WHERE user_id = $1
            FOR UPDATE
            """,
            user_id,
        )
        current = (
            self._row_to_block(row, exists=True)
            if row is not None
            else DreamProfileBlock(
                user_id=user_id,
                title=DREAM_PROFILE_TITLE,
                content_markdown="",
                exists=False,
            )
        )

        if current.current_revision_id != base_revision_id:
            raise DreamProfileConflictError("Dream profile revision is stale")
        if title == current.title and content_markdown == current.content_markdown:
            if mark_seen and current.current_revision_id is not None:
                await self._mark_seen_on_conn(
                    conn,
                    user_id=user_id,
                    revision_id=current.current_revision_id,
                )
            return current

        revision_no = (current.current_revision_no or 0) + 1
        revision_row = await conn.fetchrow(
            """
            INSERT INTO rag_dream_profile_revisions (
                user_id, revision_no, source, title, title_before, base_revision_id,
                evaluation_id, content_before, content_after
            )
            VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9)
            RETURNING id
            """,
            user_id,
            revision_no,
            source,
            title,
            current.title,
            base_revision_id,
            evaluation_id,
            current.content_markdown,
            content_markdown,
        )
        revision_id = revision_row["id"]
        block_row = await conn.fetchrow(
            """
            INSERT INTO rag_dream_profile_blocks (
                user_id, title, current_revision_id, current_revision_no,
                content_markdown, source, updated_at
            )
            VALUES ($1, $2, $3, $4, $5, $6, NOW())
            ON CONFLICT (user_id) DO UPDATE SET
                title = EXCLUDED.title,
                current_revision_id = EXCLUDED.current_revision_id,
                current_revision_no = EXCLUDED.current_revision_no,
                content_markdown = EXCLUDED.content_markdown,
                source = EXCLUDED.source,
                updated_at = NOW()
            RETURNING id, user_id, title, current_revision_id, current_revision_no,
                      content_markdown, source, created_at, updated_at
            """,
            user_id,
            title,
            revision_id,
            revision_no,
            content_markdown,
            source,
        )
        if mark_seen:
            await self._mark_seen_on_conn(
                conn,
                user_id=user_id,
                revision_id=revision_id,
            )
        return self._row_to_block(block_row, exists=True)

    async def get_status(self, *, user_id: str) -> DreamProfileStatus:
        async with self._memory._connection() as conn:
            return await self._get_status_on_conn(conn, user_id=user_id)

    async def mark_seen(
        self,
        *,
        user_id: str,
        revision_id: UUID,
    ) -> DreamProfileStatus | None:
        async with self._memory._connection() as conn, conn.transaction():
            marked = await self._mark_seen_on_conn(
                conn,
                user_id=user_id,
                revision_id=revision_id,
            )
            if not marked:
                return None
            return await self._get_status_on_conn(conn, user_id=user_id)

    async def compare(
        self,
        *,
        user_id: str,
        head_revision_id: UUID,
        base_revision_id: UUID | None = None,
    ) -> DreamProfileComparison | None:
        revision_ids = [head_revision_id]
        if base_revision_id is not None:
            revision_ids.append(base_revision_id)
        async with self._memory._connection() as conn:
            rows = await conn.fetch(
                """
                SELECT revision.id, revision.user_id, revision.revision_no,
                       revision.source, revision.title, revision.title_before,
                       revision.base_revision_id, revision.evaluation_id,
                       revision.content_before, revision.content_after,
                       revision.created_at, evaluation.decision AS evaluation_decision,
                       evaluation.automation_id, evaluation.automation_run_id,
                       evaluation.automation_attempt_id
                FROM rag_dream_profile_revisions AS revision
                LEFT JOIN rag_dream_profile_evaluations AS evaluation
                  ON evaluation.user_id = revision.user_id
                 AND evaluation.id = revision.evaluation_id
                WHERE revision.user_id = $1 AND revision.id = ANY($2::uuid[])
                """,
                user_id,
                revision_ids,
            )
        revisions = {row["id"]: self._row_to_revision(row) for row in rows}
        head = revisions.get(head_revision_id)
        if head is None:
            return None

        if base_revision_id is None:
            base = DreamProfileSnapshot(
                revision_id=head.base_revision_id,
                revision_no=max(0, head.revision_no - 1),
                title=head.title_before,
                content_markdown=head.content_before,
                source=None,
                created_at=None,
                evaluation_id=None,
            )
        else:
            base_revision = revisions.get(base_revision_id)
            if base_revision is None or base_revision.revision_no > head.revision_no:
                return None
            base = self._snapshot_from_revision(base_revision)

        return DreamProfileComparison(
            base=base,
            head=self._snapshot_from_revision(head),
        )

    async def _get_status_on_conn(
        self,
        conn: asyncpg.Connection,
        *,
        user_id: str,
    ) -> DreamProfileStatus:
        row = await conn.fetchrow(
            """
            SELECT block.user_id, block.current_revision_id,
                   block.current_revision_no, block.updated_at,
                   cursor.last_seen_revision_id, cursor.last_seen_revision_no
            FROM rag_dream_profile_blocks AS block
            LEFT JOIN rag_dream_profile_read_cursors AS cursor
              ON cursor.user_id = block.user_id
            WHERE block.user_id = $1
            """,
            user_id,
        )
        if row is None:
            return DreamProfileStatus(
                user_id=user_id,
                exists=False,
                current_revision_id=None,
                current_revision_no=None,
                last_seen_revision_id=None,
                last_seen_revision_no=None,
                updated_at=None,
            )
        return DreamProfileStatus(
            user_id=str(row["user_id"]),
            exists=True,
            current_revision_id=row["current_revision_id"],
            current_revision_no=row["current_revision_no"],
            last_seen_revision_id=row["last_seen_revision_id"],
            last_seen_revision_no=row["last_seen_revision_no"],
            updated_at=row["updated_at"],
        )

    async def _mark_seen_on_conn(
        self,
        conn: asyncpg.Connection,
        *,
        user_id: str,
        revision_id: UUID,
    ) -> bool:
        row = await conn.fetchrow(
            """
            WITH candidate AS (
                SELECT revision.id, revision.revision_no
                FROM rag_dream_profile_revisions AS revision
                JOIN rag_dream_profile_blocks AS block
                  ON block.user_id = revision.user_id
                WHERE revision.user_id = $1
                  AND revision.id = $2
                  AND revision.revision_no <= block.current_revision_no
            )
            INSERT INTO rag_dream_profile_read_cursors (
                user_id, last_seen_revision_id, last_seen_revision_no, updated_at
            )
            SELECT $1, candidate.id, candidate.revision_no, NOW()
            FROM candidate
            ON CONFLICT (user_id) DO UPDATE SET
                last_seen_revision_id = CASE
                    WHEN EXCLUDED.last_seen_revision_no
                         > rag_dream_profile_read_cursors.last_seen_revision_no
                    THEN EXCLUDED.last_seen_revision_id
                    ELSE rag_dream_profile_read_cursors.last_seen_revision_id
                END,
                last_seen_revision_no = GREATEST(
                    rag_dream_profile_read_cursors.last_seen_revision_no,
                    EXCLUDED.last_seen_revision_no
                ),
                updated_at = NOW()
            RETURNING last_seen_revision_id
            """,
            user_id,
            revision_id,
        )
        return row is not None

    @staticmethod
    def _row_to_block(row: Any, *, exists: bool) -> DreamProfileBlock:
        data = dict(row)
        return DreamProfileBlock(
            id=data.get("id"),
            user_id=data["user_id"],
            title=data.get("title") or DREAM_PROFILE_TITLE,
            current_revision_id=data.get("current_revision_id"),
            current_revision_no=data.get("current_revision_no"),
            content_markdown=str(data.get("content_markdown") or ""),
            source=data.get("source"),
            exists=exists,
            created_at=data.get("created_at"),
            updated_at=data.get("updated_at"),
        )

    @staticmethod
    def _row_to_revision(row: Any) -> DreamProfileRevision:
        data = dict(row)
        return DreamProfileRevision(
            id=data["id"],
            user_id=str(data["user_id"]),
            revision_no=int(data["revision_no"]),
            source=str(data["source"]),
            title=str(data["title"]),
            title_before=str(data.get("title_before") or DREAM_PROFILE_TITLE),
            base_revision_id=data.get("base_revision_id"),
            evaluation_id=data.get("evaluation_id"),
            content_before=str(data.get("content_before") or ""),
            content_after=str(data.get("content_after") or ""),
            evaluation_decision=data.get("evaluation_decision"),
            automation_id=data.get("automation_id"),
            automation_run_id=data.get("automation_run_id"),
            automation_attempt_id=data.get("automation_attempt_id"),
            created_at=data.get("created_at"),
        )

    @staticmethod
    def _row_to_consolidation_snapshot(
        row: Any,
    ) -> DreamConsolidationSnapshotRecord:
        data = dict(row)
        payload = data["payload"]
        if isinstance(payload, str):
            payload = json.loads(payload)
        if not isinstance(payload, dict):
            raise RuntimeError("stored Dream snapshot payload is invalid")
        return DreamConsolidationSnapshotRecord(
            user_id=str(data["user_id"]),
            snapshot_id=str(data["snapshot_id"]),
            base_revision_id=data.get("base_revision_id"),
            payload=dict(payload),
            created_at=data["created_at"],
            expires_at=data["expires_at"],
        )

    @staticmethod
    def _snapshot_from_revision(revision: DreamProfileRevision) -> DreamProfileSnapshot:
        return DreamProfileSnapshot(
            revision_id=revision.id,
            revision_no=revision.revision_no,
            title=revision.title,
            content_markdown=revision.content_after,
            source=revision.source,
            created_at=revision.created_at,
            evaluation_id=revision.evaluation_id,
            evaluation_decision=revision.evaluation_decision,
            automation_id=revision.automation_id,
            automation_run_id=revision.automation_run_id,
            automation_attempt_id=revision.automation_attempt_id,
        )


__all__ = [
    "DREAM_PROFILE_TITLE",
    "DreamConsolidationSnapshotRecord",
    "DreamProfileBlock",
    "DreamProfileComparison",
    "DreamProfileConflictError",
    "DreamProfileRevision",
    "DreamProfileService",
    "DreamProfileSnapshot",
    "DreamProfileStatus",
]
