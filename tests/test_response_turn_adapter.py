from __future__ import annotations

import pytest

from vestry.infrastructure.clients.response_turn_adapter import (
    extract_response_delta_text,
    responses_input_to_gemini,
    responses_input_to_openai_chat,
)
from vestry.infrastructure.clients.responses_types import (
    ResponseAssistantMessageDelta,
    ResponseAssistantMessageDone,
)

TYPED_HISTORY = [
    {"role": "system", "content": "SYS"},
    {"role": "user", "content": "晚餐 128"},
    {
        "role": "assistant",
        "content": "I'll match it.",
        "phase": "commentary",
    },
    {
        "type": "function_call",
        "call_id": "call-1",
        "name": "transaction_match",
        "arguments": '{"amount":128}',
    },
    {
        "type": "function_call_output",
        "call_id": "call-1",
        "output": '{"matched":true}',
    },
    {
        "role": "assistant",
        "content": "Matched.",
        "phase": "final_answer",
    },
]


def test_response_delta_text_accepts_identified_assistant_delta() -> None:
    assert (
        extract_response_delta_text(
            ResponseAssistantMessageDelta(
                item_id="message-1",
                phase=None,
                text="canonical",
                output_index=0,
            )
        )
        == "canonical"
    )


def test_response_delta_text_excludes_terminal_message_snapshot() -> None:
    assert (
        extract_response_delta_text(
            ResponseAssistantMessageDone(
                item_id="message-1",
                phase=None,
                text="already streamed",
                output_index=0,
            )
        )
        is None
    )


def test_openai_chat_adapter_preserves_typed_call_pairing() -> None:
    assert responses_input_to_openai_chat(TYPED_HISTORY) == [
        {"role": "system", "content": "SYS"},
        {"role": "user", "content": "晚餐 128"},
        {"role": "assistant", "content": "I'll match it."},
        {
            "role": "assistant",
            "content": None,
            "tool_calls": [
                {
                    "id": "call-1",
                    "type": "function",
                    "function": {
                        "name": "transaction_match",
                        "arguments": '{"amount":128}',
                    },
                }
            ],
        },
        {"role": "tool", "tool_call_id": "call-1", "content": '{"matched":true}'},
        {"role": "assistant", "content": "Matched."},
    ]


def test_gemini_adapter_preserves_function_name_and_call_id() -> None:
    system_instruction, contents = responses_input_to_gemini(TYPED_HISTORY)

    assert system_instruction == {"parts": [{"text": "SYS"}]}
    assert contents == [
        {"role": "user", "parts": [{"text": "晚餐 128"}]},
        {
            "role": "model",
            "parts": [
                {"text": "I'll match it."},
                {
                    "functionCall": {
                        "id": "call-1",
                        "name": "transaction_match",
                        "args": {"amount": 128},
                    }
                },
            ],
        },
        {
            "role": "user",
            "parts": [
                {
                    "functionResponse": {
                        "id": "call-1",
                        "name": "transaction_match",
                        "response": {"matched": True},
                    }
                }
            ],
        },
        {"role": "model", "parts": [{"text": "Matched."}]},
    ]


def test_structured_user_text_survives_both_wire_encodings() -> None:
    items = [
        {"role": "user", "content": [{"type": "input_text", "text": "八月与七月比较"}]}
    ]
    assert responses_input_to_openai_chat(items) == [
        {"role": "user", "content": [{"type": "text", "text": "八月与七月比较"}]}
    ]
    assert responses_input_to_gemini(items) == (
        None,
        [{"role": "user", "parts": [{"text": "八月与七月比较"}]}],
    )


def test_images_and_question_keep_order_around_tool_continuation() -> None:
    image_url = "data:image/png;base64,aW1hZ2U="
    history = [
        {"role": "system", "content": "SYS"},
        {
            "role": "user",
            "content": [
                {"type": "input_text", "text": "对照这张收据"},
                {"type": "input_image", "image_url": image_url, "detail": "original"},
                {"type": "input_text", "text": "与当前账本"},
            ],
        },
        *TYPED_HISTORY[3:],
    ]
    chat = responses_input_to_openai_chat(history)
    assert chat[1] == {
        "role": "user",
        "content": [
            {"type": "text", "text": "对照这张收据"},
            {"type": "image_url", "image_url": {"url": image_url, "detail": "high"}},
            {"type": "text", "text": "与当前账本"},
        ],
    }
    assert chat[2:] == responses_input_to_openai_chat(TYPED_HISTORY)[3:]
    system, contents = responses_input_to_gemini(history)
    assert system == {"parts": [{"text": "SYS"}]}
    assert contents[0] == {
        "role": "user",
        "parts": [
            {"text": "对照这张收据"},
            {"inlineData": {"mimeType": "image/png", "data": "aW1hZ2U="}},
            {"text": "与当前账本"},
        ],
    }
    assert contents[1]["parts"][0]["functionCall"]["id"] == "call-1"
    assert contents[2]["parts"][0]["functionResponse"]["id"] == "call-1"


@pytest.mark.parametrize(
    "encode", [responses_input_to_openai_chat, responses_input_to_gemini]
)
def test_unmaterialized_image_does_not_silently_discard_user_message(encode) -> None:
    with pytest.raises(ValueError, match="materialized image"):
        encode(
            [
                {
                    "role": "user",
                    "content": [
                        {"type": "input_text", "text": "比较"},
                        {"type": "input_image_ref", "sourceId": "attachment"},
                    ],
                }
            ]
        )
