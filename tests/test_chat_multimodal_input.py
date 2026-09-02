from __future__ import annotations

import base64

import pytest

from vestry.presentation.routers.agents import (
    _canonical_chat_input_items,
    _WsRequestError,
)
from vestry.presentation.schemas.ws import CLIENT_MESSAGE_ADAPTER
from vestry.runtime.loop.context import TurnContextSnapshot
from vestry.runtime.transcript_items import (
    ModelResponseItem,
    provider_input_from_response_items,
    provider_message_content_from_chat_input,
)


def _png_data_url() -> str:
    payload = b"\x89PNG\r\n\x1a\n" + b"vestry-image"
    return f"data:image/png;base64,{base64.b64encode(payload).decode('ascii')}"


def test_codex_wire_accepts_image_user_input() -> None:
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
                    {"type": "image", "url": _png_data_url(), "detail": "high"},
                ],
            },
        }
    )

    assert request.params.input[1].type == "image"


def test_image_input_is_validated_and_canonicalized_before_persistence() -> None:
    request = CLIENT_MESSAGE_ADAPTER.validate_python(
        {
            "id": "request-1",
            "method": "turn/start",
            "params": {
                "threadId": "thread-1",
                "model": "deepseek-v4-flash-vision-exp",
                "effort": "high",
                "input": [{"type": "image", "url": _png_data_url()}],
            },
        }
    )

    canonical = _canonical_chat_input_items(request.params.input, ())

    assert canonical == (
        {"type": "image", "url": _png_data_url(), "detail": "high"},
    )


def test_image_input_rejects_declared_media_type_mismatch() -> None:
    payload = base64.b64encode(b"not-a-jpeg").decode("ascii")
    bad_url = f"data:image/jpeg;base64,{payload}"
    request = CLIENT_MESSAGE_ADAPTER.validate_python(
        {
            "id": "request-1",
            "method": "turn/start",
            "params": {
                "threadId": "thread-1",
                "model": "deepseek-v4-flash-vision-exp",
                "effort": "high",
                "input": [{"type": "image", "url": bad_url}],
            },
        }
    )

    with pytest.raises(_WsRequestError, match="declared media type"):
        _canonical_chat_input_items(request.params.input, ())


def test_multimodal_input_survives_resume_and_transcript_projection() -> None:
    input_items = (
        {"type": "text", "text": "What is shown?"},
        {"type": "image", "url": _png_data_url(), "detail": "high"},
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
                    "type": "input_image",
                    "image_url": _png_data_url(),
                    "detail": "high",
                },
            ],
        }
    ]
