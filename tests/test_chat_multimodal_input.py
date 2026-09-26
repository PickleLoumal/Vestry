from __future__ import annotations

import base64
from io import BytesIO

import pytest
from PIL import Image

from vestry.analysis_runtime import (
    AnalysisDataBinding,
    AnalysisDataFile,
    AnalysisImageError,
)
from vestry.analysis_runtime.media import provider_image_data_url
from vestry.presentation.routers.agents import _canonical_chat_input_items
from vestry.presentation.schemas.ws import CLIENT_MESSAGE_ADAPTER
from vestry.runtime.loop.context import TurnContextSnapshot
from vestry.runtime.loop.execution import AgentTurnExecutor
from vestry.runtime.transcript_items import (
    ModelResponseItem,
    provider_input_from_response_items,
    provider_message_content_from_chat_input,
)


def _png_bytes(*, size: tuple[int, int] = (8, 8)) -> bytes:
    output = BytesIO()
    Image.new("RGB", size, color=(18, 52, 86)).save(output, format="PNG")
    return output.getvalue()


def _image_wire_input(image: AnalysisDataFile) -> dict[str, object]:
    return {
        "type": "image",
        "id": "image",
        "name": "statement.png",
        "mediaType": image.media_type,
        "sourceId": image.source_id,
        "relativePath": image.relative_path,
        "sha256": image.sha256,
        "byteLength": image.byte_length,
        "contentHref": "/agents/sessions/thread-1/attachments/image/content",
        "detail": "high",
    }


def test_codex_wire_accepts_image_user_input() -> None:
    image = AnalysisDataFile.from_bytes(
        source_id="attachment:image",
        relative_path="attachments/statement.png",
        media_type="image/png",
        content=_png_bytes(),
    )
    request = CLIENT_MESSAGE_ADAPTER.validate_python(
        {
            "id": "request-1",
            "method": "turn/start",
            "params": {
                "threadId": "thread-1",
                "model": "deepseek-v4-flash-vision-exp",
                "effort": "high",
                "input": [
                    {"type": "text", "text": "What is shown?"},
                    _image_wire_input(image),
                ],
            },
        }
    )

    assert request.params.input[1].type == "image"


class _AttachmentWorkspace:
    def __init__(self) -> None:
        self.installed = ()

    async def session_data_binding(self, **kwargs):
        source_id = kwargs["source_id"]
        for item in self.installed:
            if item.source_id == source_id:
                return AnalysisDataBinding.from_data_file(item)
        return None

    async def session_data_file(self, **kwargs):
        source_id = kwargs["source_id"]
        return next(
            (item for item in self.installed if item.source_id == source_id),
            None,
        )


@pytest.mark.asyncio
async def test_image_input_persists_only_an_immutable_reference() -> None:
    image = AnalysisDataFile.from_bytes(
        source_id="attachment:image",
        relative_path="attachments/statement.png",
        media_type="image/png",
        content=_png_bytes(),
        metadata={"kind": "chat_file", "name": "statement.png"},
    )
    wire_input = _image_wire_input(image)
    wire_input["name"] = "client-spoofed.png"
    request = CLIENT_MESSAGE_ADAPTER.validate_python(
        {
            "id": "request-1",
            "method": "turn/start",
            "params": {
                "threadId": "thread-1",
                "model": "deepseek-v4-flash-vision-exp",
                "effort": "high",
                "input": [wire_input],
            },
        }
    )

    workspace = _AttachmentWorkspace()
    workspace.installed = (image,)
    canonical = await _canonical_chat_input_items(
        request.params.input,
        (),
        actor="user-1",
        session_id="thread-1",
        workspace_service=workspace,
    )

    assert "url" not in canonical[0]
    assert canonical[0]["name"] == "statement.png"
    assert canonical[0]["contentHref"].endswith("/image/content")
    assert canonical[0]["relativePath"] == image.relative_path
    assert canonical[0]["sourceId"] == image.source_id


@pytest.mark.asyncio
async def test_image_input_without_detail_uses_the_provider_default() -> None:
    image = AnalysisDataFile.from_bytes(
        source_id="attachment:image",
        relative_path="attachments/statement.png",
        media_type="image/png",
        content=_png_bytes(),
        metadata={"kind": "chat_file", "name": "statement.png"},
    )
    wire_input = _image_wire_input(image)
    wire_input.pop("detail")
    request = CLIENT_MESSAGE_ADAPTER.validate_python(
        {
            "id": "request-default-detail",
            "method": "turn/start",
            "params": {
                "threadId": "thread-1",
                "model": "deepseek-v4-flash-vision-exp",
                "effort": "high",
                "input": [wire_input],
            },
        }
    )
    workspace = _AttachmentWorkspace()
    workspace.installed = (image,)

    canonical = await _canonical_chat_input_items(
        request.params.input,
        (),
        actor="user-1",
        session_id="thread-1",
        workspace_service=workspace,
    )

    assert canonical[0]["detail"] == "high"
    context = TurnContextSnapshot.from_chat_stream(
        run_id="run-default-detail",
        query="What is shown?",
        session_id="thread-1",
        provider="deepseek",
        provider_model="deepseek-v4-flash-vision-exp",
        actor="user-1",
        input_items=canonical,
    )
    assert context.input_items[0]["detail"] == "high"


@pytest.mark.asyncio
async def test_provider_projection_rejects_declared_media_type_mismatch() -> None:
    image = AnalysisDataFile.from_bytes(
        source_id="attachment:image",
        relative_path="attachments/statement.jpg",
        media_type="image/jpeg",
        content=_png_bytes(),
    )
    with pytest.raises(AnalysisImageError, match="declared media type"):
        provider_image_data_url(image, detail="high")


@pytest.mark.asyncio
async def test_file_input_resolves_an_immutable_workspace_reference() -> None:
    attachment = AnalysisDataFile.from_bytes(
        source_id="attachment:statement",
        relative_path="attachments/statement.csv",
        media_type="text/csv",
        content=b"date,amount\n2026-09-01,-18.50\n",
        metadata={"kind": "chat_file", "name": "statement.csv"},
    )
    workspace = _AttachmentWorkspace()
    workspace.installed = (attachment,)
    request = CLIENT_MESSAGE_ADAPTER.validate_python(
        {
            "id": "request-file",
            "method": "turn/start",
            "params": {
                "threadId": "thread-1",
                "input": [
                    {
                        "type": "file",
                        "id": "statement",
                        "name": "statement.csv",
                        "mediaType": attachment.media_type,
                        "sourceId": attachment.source_id,
                        "relativePath": attachment.relative_path,
                        "sha256": attachment.sha256,
                        "byteLength": attachment.byte_length,
                        "contentHref": (
                            "/agents/sessions/thread-1/attachments/statement/content"
                        ),
                    }
                ],
            },
        }
    )

    canonical = await _canonical_chat_input_items(
        request.params.input,
        (),
        actor="user-1",
        session_id="thread-1",
        workspace_service=workspace,
    )

    assert canonical[0]["sourceId"] == attachment.source_id
    prompt = provider_message_content_from_chat_input(
        canonical,
        fallback_text="Analyze this statement.",
    )
    assert isinstance(prompt, str)
    assert "$VESTRY_DATA_DIR/attachments/statement.csv" in prompt
    assert "2026-09-01" not in prompt


def test_multimodal_input_survives_resume_and_transcript_projection() -> None:
    image = AnalysisDataFile.from_bytes(
        source_id="attachment:image",
        relative_path="attachments/statement.png",
        media_type="image/png",
        content=_png_bytes(),
    )
    input_items = (
        {"type": "text", "text": "What is shown?"},
        {
            **_image_wire_input(image),
        },
    )
    context = TurnContextSnapshot.from_chat_stream(
        run_id="run-1",
        query="What is shown?",
        session_id="thread-1",
        provider="deepseek",
        provider_model="deepseek-v4-flash-vision-exp",
        actor="user-1",
        input_items=input_items,
    )

    restored = TurnContextSnapshot.from_turn_request(context.to_turn_request())
    content = provider_message_content_from_chat_input(
        restored.input_items,
        fallback_text=restored.query,
    )
    item = ModelResponseItem(role="user", content=content)

    assert restored.input_items == input_items
    assert provider_input_from_response_items([item]) == [
        {
            "type": "message",
            "role": "user",
            "content": [
                {"type": "input_text", "text": "What is shown?"},
                {
                    "type": "input_image_ref",
                    "sourceId": "attachment:image",
                    "mediaType": "image/png",
                    "sha256": image.sha256,
                    "byteLength": image.byte_length,
                    "detail": "high",
                },
                {
                    "type": "input_text",
                    "text": (
                        "Attached workspace files:\n"
                        f"- statement.png (image/png, {image.byte_length} bytes): "
                        "$VESTRY_DATA_DIR/attachments/statement.png"
                    ),
                },
            ],
        }
    ]


def test_provider_image_projection_decodes_and_resizes_like_codex_local_media() -> None:
    image = AnalysisDataFile.from_bytes(
        source_id="attachment:large-image",
        relative_path="attachments/large.png",
        media_type="image/png",
        content=_png_bytes(size=(4096, 1024)),
    )

    data_url = provider_image_data_url(image, detail="high")
    encoded = data_url.partition(",")[2]
    with Image.open(BytesIO(base64.b64decode(encoded))) as resized:
        assert resized.size == (2048, 512)


@pytest.mark.asyncio
async def test_image_bytes_are_materialized_only_at_the_provider_boundary() -> None:
    image = AnalysisDataFile.from_bytes(
        source_id="attachment:image",
        relative_path="attachments/statement.png",
        media_type="image/png",
        content=_png_bytes(),
    )
    context = TurnContextSnapshot.from_chat_stream(
        run_id="run-1",
        query="What is shown?",
        session_id="thread-1",
        provider="deepseek",
        provider_model="deepseek-v4-flash-vision-exp",
        actor="user-1",
        input_items=(_image_wire_input(image),),
    )
    model_items = [
        {
            "type": "message",
            "role": "user",
            "content": [
                {
                    "type": "input_image_ref",
                    "sourceId": image.source_id,
                    "mediaType": image.media_type,
                    "sha256": image.sha256,
                    "byteLength": image.byte_length,
                    "detail": "high",
                }
            ],
        }
    ]

    class _Projector:
        def __init__(self) -> None:
            self.calls: list[dict[str, object]] = []

        async def provider_image_data_url(self, **kwargs: object) -> str:
            self.calls.append(kwargs)
            return "data:image/png;base64,provider-only"

    executor = object.__new__(AgentTurnExecutor)
    projector = _Projector()
    executor._provider_image_projector = projector

    projected = await executor._materialize_provider_images(model_items, context)

    assert model_items[0]["content"][0]["type"] == "input_image_ref"
    assert projected[0]["content"] == [
        {
            "type": "input_image",
            "image_url": "data:image/png;base64,provider-only",
            "detail": "high",
        }
    ]
    assert projector.calls == [
        {
            "owner_id": "user-1",
            "session_id": "thread-1",
            "source_id": image.source_id,
            "detail": "high",
            "sha256": image.sha256,
            "byte_length": image.byte_length,
            "media_type": image.media_type,
        }
    ]
