from __future__ import annotations

from vestry.infrastructure.clients.response_turn_adapter import (
    responses_input_to_gemini,
    responses_input_to_openai_chat,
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
