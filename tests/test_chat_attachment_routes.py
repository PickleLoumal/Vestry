from __future__ import annotations

from io import BytesIO
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from fastapi import HTTPException, UploadFile

from vestry.analysis_runtime import AnalysisDataBinding
from vestry.presentation.dependencies.auth import CurrentUser
from vestry.presentation.routers.agents import upload_chat_attachment


def _user() -> CurrentUser:
    return CurrentUser(
        id=uuid4(),
        username="local",
        display_name=None,
        avatar_url=None,
        is_admin=False,
    )


@pytest.mark.asyncio
async def test_attachment_upload_stages_generated_contract_reference() -> None:
    binding = AnalysisDataBinding(
        source_id="attachment:abc",
        relative_path="attachments/abc-statement.csv",
        media_type="text/csv",
        metadata={"kind": "chat_file", "name": "statement.csv"},
        sha256="a" * 64,
        byte_length=12,
    )
    workspace = SimpleNamespace(stage_session_data_file=AsyncMock(return_value=binding))

    result = await upload_chat_attachment(
        "thread-1",
        _user(),
        workspace,
        UploadFile(filename="statement.csv", file=BytesIO(b"date,amount\n")),
    )

    assert result.content_href.endswith(f"/{result.id}/content")
    workspace.stage_session_data_file.assert_awaited_once()


@pytest.mark.asyncio
async def test_attachment_upload_maps_invalid_filename_to_http_400() -> None:
    with pytest.raises(HTTPException) as raised:
        await upload_chat_attachment(
            "thread-1",
            _user(),
            SimpleNamespace(stage_session_data_file=AsyncMock()),
            UploadFile(filename=".", file=BytesIO(b"x")),
        )

    assert raised.value.status_code == 400
