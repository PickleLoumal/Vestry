from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import UUID

import pytest

from vestry.orchestrator.tools_dream_profile import make_dream_profile_tool_defs


@pytest.mark.asyncio
async def test_profile_tools_read_and_write_through_the_runtime_user_scope() -> None:
    revision_id = UUID("00000000-0000-0000-0000-000000000901")
    service = SimpleNamespace(
        get_current=AsyncMock(
            return_value=SimpleNamespace(
                title="Dream financial profile",
                current_revision_id=revision_id,
                content_markdown="## My custom template\nOld\n",
                exists=True,
            )
        ),
        write_document=AsyncMock(
            return_value=SimpleNamespace(
                title="Dream financial profile",
                current_revision_id=UUID(
                    "00000000-0000-0000-0000-000000000902"
                ),
                content_markdown="## A completely new template\nUpdated\n",
                exists=True,
            )
        ),
    )
    read, write = make_dream_profile_tool_defs(
        service, user_id_resolver=lambda: "user-1"
    )

    current = await read.custom_handler({})
    updated = await write.custom_handler(
        {
            "title": "Dream financial profile",
            "base_revision_id": str(revision_id),
            "content_markdown": "## A completely new template\nUpdated\n",
        }
    )

    assert current["current_revision_id"] == str(revision_id)
    assert current["content_markdown"] == "## My custom template\nOld\n"
    assert updated["current_revision_id"].endswith("0902")
    service.write_document.assert_awaited_once_with(
        user_id="user-1",
        title="Dream financial profile",
        base_revision_id=revision_id,
        content_markdown="## A completely new template\nUpdated\n",
        source="automation",
    )
    assert read.semantics.is_read_only(None) is True
    assert write.semantics.is_read_only(None) is False
