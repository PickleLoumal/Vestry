from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from vestry.infrastructure.clients import (
    streaming_tool_calls as streaming_tool_calls_module,
)
from vestry.infrastructure.clients.streaming_tool_calls import (
    CanonicalToolCall,
    StreamingToolCallBuffers,
    ToolCallProtocolError,
    parse_openai_chat_tool_calls,
)


def test_streaming_tool_call_validates_long_arguments_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    command = "\n".join(
        f"printf '%s\\n' {index}  # preserve {{braces}} and \\\"quotes\\\""
        for index in range(400)
    )
    arguments = json.dumps(
        {"cmd": command, "inputs": []},
        ensure_ascii=False,
    )
    loads_calls: list[str] = []
    original_loads = json.loads

    def counted_loads(value: str) -> object:
        loads_calls.append(value)
        return original_loads(value)

    monkeypatch.setattr(
        streaming_tool_calls_module,
        "json",
        SimpleNamespace(
            loads=counted_loads,
            JSONDecodeError=json.JSONDecodeError,
        ),
    )
    buffers = StreamingToolCallBuffers()
    buffers.apply_delta(
        {
            "index": 0,
            "id": "call_",
            "function": {"name": "analysis_", "arguments": ""},
        }
    )
    buffers.apply_delta(
        {
            "index": 0,
            "id": "analysis",
            "function": {"name": "exec", "arguments": ""},
        }
    )

    completed: list[CanonicalToolCall] = []
    for offset in range(0, len(arguments), 17):
        buffers.apply_delta(
            {
                "index": 0,
                "function": {"arguments": arguments[offset : offset + 17]},
            }
        )
        completed.extend(buffers.pop_completed())

    assert completed == [
        CanonicalToolCall(0, "call_analysis", "analysis_exec", arguments)
    ]
    assert loads_calls == [arguments]
    assert buffers.assistant_tool_calls_openai(emitted_only=True) == [
        {
            "id": "call_analysis",
            "type": "function",
            "function": {"name": "analysis_exec", "arguments": arguments},
        }
    ]


def test_streaming_tool_calls_reject_duplicate_identity_across_indexes() -> None:
    buffers = StreamingToolCallBuffers()
    for index, name in enumerate(("analysis_exec", "analysis_write")):
        buffers.apply_delta(
            {
                "index": index,
                "id": "call_duplicate",
                "function": {"name": name, "arguments": "{}"},
            }
        )

    assert buffers.pop_completed(
        allowed_tool_names=frozenset({"analysis_exec", "analysis_write"})
    ) == [CanonicalToolCall(0, "call_duplicate", "analysis_exec", "{}")]
    assert (
        buffers.terminal_protocol_error(
            allowed_tool_names=frozenset({"analysis_exec", "analysis_write"})
        )
        == "duplicate tool call id 'call_duplicate' at indexes 0 and 1"
    )


def test_streaming_tool_call_rejects_identity_change_after_emission() -> None:
    buffers = StreamingToolCallBuffers()
    buffers.apply_delta(
        {
            "index": 0,
            "id": "call_",
            "function": {"name": "analysis_", "arguments": "{}"},
        }
    )
    assert buffers.pop_completed() == [CanonicalToolCall(0, "call_", "analysis_", "{}")]

    buffers.apply_delta(
        {
            "index": 0,
            "id": "123",
            "function": {"name": "exec"},
        }
    )

    assert (
        buffers.terminal_protocol_error(allowed_tool_names=frozenset({"analysis_exec"}))
        == "tool call at index 0 changed identity or arguments after it was emitted"
    )


def test_non_stream_tool_calls_reject_duplicate_identity() -> None:
    raw_call = {
        "id": "call_duplicate",
        "type": "function",
        "function": {"name": "analysis_exec", "arguments": "{}"},
    }

    with pytest.raises(ToolCallProtocolError, match="duplicate native tool call id"):
        parse_openai_chat_tool_calls(
            [raw_call, raw_call],
            allowed_tool_names=frozenset({"analysis_exec"}),
        )


def test_native_tool_call_containers_fail_as_protocol_errors() -> None:
    with pytest.raises(ToolCallProtocolError, match="must be a list"):
        parse_openai_chat_tool_calls(
            {"id": "call_malformed"},
            allowed_tool_names=frozenset({"analysis_exec"}),
        )

    buffers = StreamingToolCallBuffers()
    buffers.apply_deltas(
        [
            {
                "index": 0,
                "id": "call_valid",
                "function": {"name": "analysis_exec", "arguments": "{}"},
            },
            "malformed",
        ]
    )
    assert buffers.pop_completed(allowed_tool_names=frozenset({"analysis_exec"})) == [
        CanonicalToolCall(0, "call_valid", "analysis_exec", "{}")
    ]
    assert (
        buffers.terminal_protocol_error(allowed_tool_names=frozenset({"analysis_exec"}))
        == "native tool_calls delta was malformed"
    )

    with pytest.raises(ToolCallProtocolError, match="unsupported native tool"):
        parse_openai_chat_tool_calls(
            [
                {
                    "id": "call_native_code",
                    "type": "code_interpreter",
                    "function": {"name": "analysis_exec", "arguments": "{}"},
                }
            ],
            allowed_tool_names=frozenset({"analysis_exec"}),
        )


def test_streaming_tool_calls_preserve_provider_index_not_completion_order() -> None:
    buffers = StreamingToolCallBuffers()
    for index in (1, 0):
        buffers.apply_delta(
            {
                "index": index,
                "id": f"call_{index}",
                "function": {
                    "name": "analysis_exec",
                    "arguments": json.dumps({"index": index}),
                },
            }
        )

    assert buffers.pop_completed(allowed_tool_names=frozenset({"analysis_exec"})) == [
        CanonicalToolCall(0, "call_0", "analysis_exec", '{"index": 0}'),
        CanonicalToolCall(1, "call_1", "analysis_exec", '{"index": 1}'),
    ]
