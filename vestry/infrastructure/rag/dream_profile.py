"""Revisioned storage for the user's current Dream profile document."""

from __future__ import annotations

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
    exists: bool = False
    source: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class DreamProfileRevision:
    id: UUID
    user_id: str
    source: str
    title: str
    content_before: str
    content_after: str
    created_at: datetime | None = None


class DreamProfileService:
    """Read and revision-safely replace the user's Dream profile document."""

    def __init__(self, *, memory_service: Any) -> None:
        self._memory = memory_service

    async def get_current(self, *, user_id: str) -> DreamProfileBlock:
        async with self._memory._connection() as conn:
            row = await conn.fetchrow(
                """
                SELECT id, user_id, title, current_revision_id,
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
            )

        async with self._memory._connection() as fresh, fresh.transaction():
            return await self._write_document_on_conn(
                fresh,
                user_id=user_id,
                title=normalized_title,
                base_revision_id=base_revision_id,
                content_markdown=normalized_content,
                source=source,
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
    ) -> DreamProfileBlock:
        row = await conn.fetchrow(
            """
            SELECT id, user_id, title, current_revision_id,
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
            return current

        revision_row = await conn.fetchrow(
            """
            INSERT INTO rag_dream_profile_revisions (
                user_id, source, title, base_revision_id,
                content_before, content_after
            )
            VALUES ($1, $2, $3, $4, $5, $6)
            RETURNING id
            """,
            user_id,
            source,
            title,
            base_revision_id,
            current.content_markdown,
            content_markdown,
        )
        revision_id = revision_row["id"]
        block_row = await conn.fetchrow(
            """
            INSERT INTO rag_dream_profile_blocks (
                user_id, title, current_revision_id,
                content_markdown, source, updated_at
            )
            VALUES ($1, $2, $3, $4, $5, NOW())
            ON CONFLICT (user_id) DO UPDATE SET
                title = EXCLUDED.title,
                current_revision_id = EXCLUDED.current_revision_id,
                content_markdown = EXCLUDED.content_markdown,
                source = EXCLUDED.source,
                updated_at = NOW()
            RETURNING id, user_id, title, current_revision_id,
                      content_markdown, source, created_at, updated_at
            """,
            user_id,
            title,
            revision_id,
            content_markdown,
            source,
        )
        return self._row_to_block(block_row, exists=True)

    @staticmethod
    def _row_to_block(row: Any, *, exists: bool) -> DreamProfileBlock:
        data = dict(row)
        return DreamProfileBlock(
            id=data.get("id"),
            user_id=data["user_id"],
            title=data.get("title") or DREAM_PROFILE_TITLE,
            current_revision_id=data.get("current_revision_id"),
            content_markdown=str(data.get("content_markdown") or ""),
            source=data.get("source"),
            exists=exists,
            created_at=data.get("created_at"),
            updated_at=data.get("updated_at"),
        )


__all__ = [
    "DREAM_PROFILE_TITLE",
    "DreamProfileBlock",
    "DreamProfileConflictError",
    "DreamProfileRevision",
    "DreamProfileService",
]
