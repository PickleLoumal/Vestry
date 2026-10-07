from __future__ import annotations

import base64
from io import BytesIO

import pytest
from PIL import Image

from vestry.analysis_runtime import (
    AnalysisExecutionPolicy,
    AnalysisWorkspaceError,
    AnalysisWorkspaceService,
    resolve_native_analysis_sandbox,
)


@pytest.mark.asyncio
@pytest.mark.parametrize("media_type", ["image/png", "image/jpeg"])
async def test_image_projection_preserves_source_without_local_decoding(
    tmp_path,
    monkeypatch,
    media_type,
) -> None:
    output = BytesIO()
    Image.new("RGB", (4096, 1024)).save(output, format="PNG")
    source = output.getvalue()
    service = AnalysisWorkspaceService(
        tmp_path, execution_policy=AnalysisExecutionPolicy()
    )
    await service.initialize(resolve_native_analysis_sandbox())

    def forbidden_decode(*_args, **_kwargs):
        raise AssertionError("Provider images must not be locally decoded or resized")

    monkeypatch.setattr(Image, "open", forbidden_decode)
    try:
        binding = await service.stage_session_data_file(
            owner_id="owner",
            session_id="chat",
            source_id="attachment:image",
            relative_path="attachments/image.png",
            media_type=media_type,
            handle=BytesIO(source),
            metadata={"kind": "chat_file", "name": "image.png"},
        )
        await service.commit_staged_session_data_files(
            owner_id="owner",
            session_id="chat",
            source_ids=frozenset({binding.source_id}),
        )
        identity = {
            "source_id": binding.source_id,
            "sha256": binding.sha256,
            "byte_length": binding.byte_length,
            "media_type": binding.media_type,
        }
        result = await service.provider_image_data_url(
            owner_id="owner", session_id="chat", **identity
        )
        assert base64.b64decode(result.partition(",")[2]) == source
        with pytest.raises(AnalysisWorkspaceError, match="identity changed"):
            await service.provider_image_data_url(
                owner_id="owner",
                session_id="chat",
                **{**identity, "sha256": "0" * 64},
            )
        with pytest.raises(FileNotFoundError):
            await service.provider_image_data_url(
                owner_id="other", session_id="chat", **identity
            )
    finally:
        await service.aclose()
