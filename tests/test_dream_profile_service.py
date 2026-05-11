from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import uuid4

import pytest

from vestry.infrastructure.rag.dream_profile import (
    DREAM_PROFILE_TITLE,
    DreamProfileService,
    default_dream_profile_sections,
    render_dream_profile_markdown,
)


class _NoOpPatchConn:
    def __init__(self) -> None:
        self.user_id = "user-1"
        self.revision_id = uuid4()
        self.sections = default_dream_profile_sections()
        self.queries: list[str] = []

    async def fetchrow(self, query: str, *_args):
        self.queries.append(query)
        if "FROM rag_dream_profile_blocks" in query and "FOR UPDATE" in query:
            return {
                "id": uuid4(),
                "user_id": self.user_id,
                "title": DREAM_PROFILE_TITLE,
                "current_revision_id": self.revision_id,
                "sections": self.sections,
                "rendered_markdown": render_dream_profile_markdown(self.sections),
                "source": "dream_run",
                "created_at": datetime(2026, 5, 1, tzinfo=timezone.utc),
                "updated_at": datetime(2026, 5, 2, tzinfo=timezone.utc),
            }
        raise AssertionError("no-op Dream profile patch should not write a revision")


@pytest.mark.asyncio
async def test_apply_patches_skips_unchanged_revision() -> None:
    conn = _NoOpPatchConn()
    service = DreamProfileService(memory_service=SimpleNamespace())

    block = await service.apply_patches(
        user_id=conn.user_id,
        title=f"  {DREAM_PROFILE_TITLE}  ",
        base_revision_id=conn.revision_id,
        patches=[],
        source="user_edit",
        evidence_payload={},
        conn=conn,
    )

    assert block.current_revision_id == conn.revision_id
    assert block.title == DREAM_PROFILE_TITLE
    assert len(conn.queries) == 1
