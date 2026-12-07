from __future__ import annotations

from io import BytesIO
from types import SimpleNamespace

import pytest
from PIL import Image

from vestry.analysis_runtime import (
    AnalysisDataBinding,
    AnalysisDataFile,
)
from vestry.presentation.routers.agents import (
    _canonical_chat_input_items,
    _execute_ws_request,
    _WsRequestError,
)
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
@pytest.mark.parametrize("method", ["turn/start", "turn/steer"])
@pytest.mark.parametrize("image_count", [1, 5])
async def test_image_turn_reaches_actor_without_a_model_name_gate(
    method: str, image_count: int
) -> None:
    thread_id = "b9dc7e61-2d1c-4d02-9dc4-a0c909c91478"
    image = AnalysisDataFile.from_bytes(
        source_id="attachment:image",
        relative_path="attachments/statement.png",
        media_type="image/png",
        content=_png_bytes(),
        metadata={"kind": "chat_file", "name": "statement.png"},
    )
    workspace = _AttachmentWorkspace()
    workspace.installed = (image,)
    params = {"threadId": thread_id, "input": [_image_wire_input(image)] * image_count}
    if method == "turn/start":
        params.update(model="deepseek-flash", effort="high")
    else:
        params["expectedTurnId"] = "turn-1"
    request = CLIENT_MESSAGE_ADAPTER.validate_python(
        {"id": "request-image", "method": method, "params": params}
    )

    class _Actor:
        async def submit(self, op):
            self.op = op
            return SimpleNamespace(error=None, result={"accepted": True})

    actor = _Actor()
    await _execute_ws_request(
        actor,
        request,
        actor="user-1",
        thread_id=thread_id,
        workspace_service=workspace,
    )

    assert actor.op.input_items[0]["sourceId"] == image.source_id
    if method == "turn/start":
        assert actor.op.provider_model == "deepseek-flash"
        assert actor.op.provider_options == {
            "thinking": True,
            "reasoning_effort": "high",
        }


@pytest.mark.asyncio
@pytest.mark.parametrize("input_type", ["image", "file"])
async def test_attachment_admission_rejects_changed_immutable_identity(input_type):
    image = AnalysisDataFile.from_bytes(
        source_id="attachment:image",
        relative_path="attachments/statement.png",
        media_type="image/png",
        content=_png_bytes(),
        metadata={"kind": "chat_file", "name": "statement.png"},
    )
    wire = _image_wire_input(image)
    wire["type"] = input_type
    wire["sha256"] = "0" * 64
    if input_type == "file":
        wire.pop("detail")
    request = CLIENT_MESSAGE_ADAPTER.validate_python(
        {
            "id": "tampered",
            "method": "turn/start",
            "params": {"threadId": "thread-1", "input": [wire]},
        }
    )
    workspace = _AttachmentWorkspace()
    workspace.installed = (image,)
    with pytest.raises(_WsRequestError, match="no longer resolves"):
        await _canonical_chat_input_items(
            request.params.input,
            (),
            actor="user-1",
            session_id="thread-1",
            workspace_service=workspace,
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
                    "name": "statement.png",
                    "relativePath": "attachments/statement.png",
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
                        'view_image {"source_id": "attachment:image"}'
                    ),
                },
            ],
        }
    ]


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
            "sha256": image.sha256,
            "byte_length": image.byte_length,
            "media_type": image.media_type,
        }
    ]


@pytest.mark.asyncio
async def test_history_image_failure_preserves_parallel_outputs_and_later_text():
    import copy
    import json

    class Projector:
        async def provider_image_data_url(self, **kwargs):
            raise FileNotFoundError(kwargs["source_id"])

    context = TurnContextSnapshot.from_chat_stream(
        run_id="run",
        query="continue",
        session_id="thread",
        actor="user",
        provider="deepseek",
        provider_model="test",
    )
    executor = object.__new__(AgentTurnExecutor)
    executor._provider_image_projector = Projector()
    items = [
        {
            "type": "function_call_output",
            "call_id": "image",
            "output": json.dumps(
                {
                    "tool_image_views": [
                        {
                            "sourceId": "gone",
                            "sha256": "0" * 64,
                            "byteLength": 1,
                            "mediaType": "image/png",
                        }
                    ]
                }
            ),
        },
        {
            "type": "function_call_output",
            "call_id": "legacy",
            "output": json.dumps({"pdf_page_views": [{"source_id": "pdf", "page": 3}]}),
        },
        {"role": "user", "content": "continue with remaining evidence"},
    ]
    original = copy.deepcopy(items)
    for _ in range(2):
        projected = await executor._materialize_provider_images(items, context)
        assert projected[:2] == items[:2]
        assert projected[-1] == items[-1]
        parts = projected[2]["content"]
        assert "Image unavailable: gone" in parts[0]["text"]
        assert "page 3" in parts[1]["text"]
    assert items == original
