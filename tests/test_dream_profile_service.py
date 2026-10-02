from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import uuid4

import pytest

from vestry.infrastructure.runtime_store.dream_profile import (
    DREAM_PROFILE_TITLE,
    DreamProfileConflictError,
    DreamProfileService,
)


class _NoOpDocumentConn:
    def __init__(self) -> None:
        self.user_id = "user-1"
        self.revision_id = uuid4()
        self.content = "## A user-defined structure\nExisting profile"
        self.queries: list[str] = []

    async def execute(self, query: str, *_args):
        self.queries.append(query)

    async def fetchrow(self, query: str, *_args):
        self.queries.append(query)
        if "FROM rag_dream_profile_blocks" in query and "FOR UPDATE" in query:
            return {
                "id": uuid4(),
                "user_id": self.user_id,
                "title": DREAM_PROFILE_TITLE,
                "current_revision_id": self.revision_id,
                "content_markdown": self.content,
                "source": "automation",
                "created_at": datetime(2026, 5, 1, tzinfo=timezone.utc),
                "updated_at": datetime(2026, 5, 2, tzinfo=timezone.utc),
            }
        raise AssertionError("unchanged Dream profile should not create a revision")


@pytest.mark.asyncio
async def test_write_document_accepts_any_markdown_and_skips_unchanged_revision(
) -> None:
    conn = _NoOpDocumentConn()
    service = DreamProfileService(memory_service=SimpleNamespace())

    block = await service.write_document(
        user_id=conn.user_id,
        title=f"  {DREAM_PROFILE_TITLE}  ",
        base_revision_id=conn.revision_id,
        content_markdown=conn.content,
        source="user_edit",
        conn=conn,
    )

    assert block.current_revision_id == conn.revision_id
    assert block.content_markdown == conn.content
    assert len(conn.queries) == 2


@pytest.mark.asyncio
async def test_profile_template_can_change_between_revisions(automation_db) -> None:
    memory, _store, user_id = automation_db
    service = DreamProfileService(memory_service=memory)

    first = await service.write_document(
        user_id=user_id,
        title="My profile",
        base_revision_id=None,
        content_markdown="## First template\nOriginal content.",
        source="automation",
    )
    second = await service.write_document(
        user_id=user_id,
        title="My profile",
        base_revision_id=first.current_revision_id,
        content_markdown="# A different template\nNo fixed headings are required.",
        source="automation",
    )

    assert second.current_revision_id != first.current_revision_id
    assert second.content_markdown.startswith("# A different template")
    with pytest.raises(DreamProfileConflictError):
        await service.write_document(
            user_id=user_id,
            title="My profile",
            base_revision_id=first.current_revision_id,
            content_markdown="Stale write",
            source="automation",
        )
