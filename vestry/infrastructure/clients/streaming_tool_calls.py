"""Canonical buffering for OpenAI-compatible streamed tool calls."""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any


@dataclass
class _ToolCallAccumulator:
    call_id: str = ""
    name: str = ""
    arguments: str = ""
    emitted_call: tuple[str, str, str] | None = None

    def completed_call(self) -> tuple[str, str, str] | None:
        if not self.call_id or not self.name or not self.arguments.strip():
            return None
        try:
            parsed = json.loads(self.arguments)
        except json.JSONDecodeError:
            return None
        if not isinstance(parsed, dict):
            return None
        return self.call_id, self.name, self.arguments


@dataclass
class StreamingToolCallBuffers:
    """Accumulate deltas and freeze the exact invocation emitted to the runtime."""

    by_index: dict[int, _ToolCallAccumulator] = field(default_factory=dict)

    def apply_delta(self, raw_tool_call: Mapping[str, Any]) -> None:
        raw_index = raw_tool_call.get("index")
        index = raw_index if isinstance(raw_index, int) else 0
        buffer = self.by_index.setdefault(index, _ToolCallAccumulator())

        call_id = raw_tool_call.get("id")
        if isinstance(call_id, str) and call_id:
            buffer.call_id = call_id
        function = raw_tool_call.get("function")
        if not isinstance(function, Mapping):
            return
        name = function.get("name")
        if isinstance(name, str) and name:
            buffer.name = name
        arguments = function.get("arguments")
        if isinstance(arguments, str) and arguments:
            buffer.arguments += arguments

    def pop_completed(
        self,
        *,
        max_tool_calls: int | None = None,
        allowed_tool_names: frozenset[str] | None = None,
    ) -> list[tuple[str, str, str]]:
        completed: list[tuple[str, str, str]] = []
        for index in sorted(self.by_index):
            if max_tool_calls is not None and len(completed) >= max_tool_calls:
                break
            buffer = self.by_index[index]
            if buffer.emitted_call is not None:
                continue
            candidate = buffer.completed_call()
            if candidate is None:
                continue
            if (
                allowed_tool_names is not None
                and candidate[1] not in allowed_tool_names
            ):
                continue
            # Execution may begin as soon as one complete JSON object is
            # available. Provider snapshots or trailing fragments can still
            # arrive afterward, so continuation replay must use the exact call
            # the runtime executed rather than reparsing the mutable buffer.
            buffer.emitted_call = candidate
            completed.append(candidate)
        return completed

    def assistant_tool_calls_openai(
        self,
        *,
        emitted_only: bool = False,
        allowed_tool_names: frozenset[str] | None = None,
    ) -> list[dict[str, Any]]:
        calls: list[dict[str, Any]] = []
        for index in sorted(self.by_index):
            buffer = self.by_index[index]
            if emitted_only and buffer.emitted_call is None:
                continue
            candidate = buffer.emitted_call or buffer.completed_call()
            if candidate is None:
                continue
            call_id, name, arguments = candidate
            if allowed_tool_names is not None and name not in allowed_tool_names:
                continue
            calls.append(
                {
                    "id": call_id,
                    "type": "function",
                    "function": {"name": name, "arguments": arguments},
                }
            )
        return calls


__all__ = ["StreamingToolCallBuffers"]
