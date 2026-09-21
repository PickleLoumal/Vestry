"""Canonical buffering for OpenAI-compatible streamed tool calls."""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any


class ToolCallProtocolError(ValueError):
    """An OpenAI-compatible native tool call violated the wire contract."""


@dataclass(frozen=True, slots=True)
class CanonicalToolCall:
    """One validated function call with its provider-owned ordering index."""

    provider_index: int
    call_id: str
    name: str
    arguments: str

    def to_openai_chat(self) -> dict[str, Any]:
        return {
            "id": self.call_id,
            "type": "function",
            "function": {"name": self.name, "arguments": self.arguments},
        }


def json_object_arguments(raw_arguments: object) -> str:
    if isinstance(raw_arguments, Mapping):
        return json.dumps(raw_arguments, ensure_ascii=False)
    if not isinstance(raw_arguments, str):
        raise ToolCallProtocolError("native tool arguments must be a JSON object")
    try:
        parsed_arguments = json.loads(raw_arguments)
    except json.JSONDecodeError as exc:
        raise ToolCallProtocolError("invalid native tool arguments") from exc
    if not isinstance(parsed_arguments, Mapping):
        raise ToolCallProtocolError("native tool arguments must be a JSON object")
    return raw_arguments


def parse_openai_chat_tool_calls(
    raw_tool_calls: object,
    *,
    allowed_tool_names: frozenset[str],
) -> list[CanonicalToolCall]:
    if raw_tool_calls is None:
        return []
    if not isinstance(raw_tool_calls, list):
        raise ToolCallProtocolError("native tool calls must be a list")
    calls: list[CanonicalToolCall] = []
    seen_call_ids: set[str] = set()
    for provider_index, raw_call in enumerate(raw_tool_calls):
        call = _parse_openai_chat_tool_call(
            raw_call,
            provider_index=provider_index,
            allowed_tool_names=allowed_tool_names,
        )
        if call.call_id in seen_call_ids:
            raise ToolCallProtocolError(
                f"duplicate native tool call id {call.call_id!r}"
            )
        seen_call_ids.add(call.call_id)
        calls.append(call)
    return calls


def _parse_openai_chat_tool_call(
    raw_call: object,
    *,
    provider_index: int,
    allowed_tool_names: frozenset[str],
) -> CanonicalToolCall:
    if not isinstance(raw_call, Mapping):
        raise ToolCallProtocolError("malformed native tool call")
    call_type = raw_call.get("type")
    if call_type is not None and call_type != "function":
        raise ToolCallProtocolError(f"unsupported native tool call type {call_type!r}")
    call_id = raw_call.get("id")
    function = raw_call.get("function")
    if (
        not isinstance(call_id, str)
        or not call_id.strip()
        or not isinstance(function, Mapping)
    ):
        raise ToolCallProtocolError("native tool call omitted its id or function")
    name = function.get("name")
    if not isinstance(name, str) or name not in allowed_tool_names:
        raise ToolCallProtocolError("undeclared native tool call")
    return CanonicalToolCall(
        provider_index=provider_index,
        call_id=call_id,
        name=name,
        arguments=json_object_arguments(function.get("arguments")),
    )


@dataclass
class _ToolCallAccumulator:
    call_id: str = ""
    name: str = ""
    argument_fragments: list[str] = field(default_factory=list)
    emitted_call: tuple[str, str, str] | None = None
    _json_stack: list[str] = field(default_factory=list)
    _json_started: bool = False
    _json_complete: bool = False
    _json_invalid: bool = False
    _in_string: bool = False
    _escaped: bool = False
    _validation_attempted: bool = False
    _validated_arguments: str | None = None

    @staticmethod
    def _merge_identity_fragment(current: str, fragment: str) -> str:
        """Assemble fragmented or cumulative streamed identity fields."""

        if not current:
            return fragment
        if fragment == current or current.startswith(fragment):
            return current
        if fragment.startswith(current):
            return fragment
        return f"{current}{fragment}"

    def update_call_id(self, fragment: str) -> None:
        self.call_id = self._merge_identity_fragment(self.call_id, fragment)

    def update_name(self, fragment: str) -> None:
        self.name = self._merge_identity_fragment(self.name, fragment)

    def append_arguments(self, fragment: str) -> None:
        self.argument_fragments.append(fragment)
        if self._json_invalid:
            return
        for character in fragment:
            self._accept_argument_character(character)
            if self._json_invalid:
                return
        self._validate_complete_arguments()

    def _accept_argument_character(self, character: str) -> None:
        if self._json_complete:
            self._accept_trailing_character(character)
        elif not self._json_started:
            self._accept_opening_character(character)
        elif self._in_string:
            self._accept_string_character(character)
        else:
            self._accept_structure_character(character)

    def _accept_trailing_character(self, character: str) -> None:
        if not character.isspace():
            self._json_invalid = True
            self._validated_arguments = None

    def _accept_opening_character(self, character: str) -> None:
        if character.isspace():
            return
        if character != "{":
            self._json_invalid = True
            return
        self._json_started = True
        self._json_stack.append("}")

    def _accept_string_character(self, character: str) -> None:
        if self._escaped:
            self._escaped = False
        elif character == "\\":
            self._escaped = True
        elif character == '"':
            self._in_string = False

    def _accept_structure_character(self, character: str) -> None:
        if character == '"':
            self._in_string = True
        elif character == "{":
            self._json_stack.append("}")
        elif character == "[":
            self._json_stack.append("]")
        elif character in "}]":
            self._close_structure(character)

    def _close_structure(self, character: str) -> None:
        if not self._json_stack or character != self._json_stack.pop():
            self._json_invalid = True
            return
        if not self._json_stack:
            self._json_complete = True

    def _validate_complete_arguments(self) -> None:
        if not self._json_complete or self._validation_attempted:
            return
        self._validation_attempted = True
        arguments = "".join(self.argument_fragments)
        try:
            parsed = json.loads(arguments)
        except json.JSONDecodeError:
            self._json_invalid = True
            return
        if not isinstance(parsed, dict):
            self._json_invalid = True
            return
        self._validated_arguments = arguments

    def completed_call(self) -> tuple[str, str, str] | None:
        if (
            not self.call_id.strip()
            or not self.name
            or self._json_invalid
            or self._validated_arguments is None
        ):
            return None
        return self.call_id, self.name, self._validated_arguments


@dataclass
class StreamingToolCallBuffers:
    """Accumulate deltas and freeze the exact invocation emitted to the runtime."""

    by_index: dict[int, _ToolCallAccumulator] = field(default_factory=dict)
    malformed_delta_error: str | None = None

    def apply_deltas(self, raw_tool_calls: object) -> None:
        if raw_tool_calls is None:
            return
        if not isinstance(raw_tool_calls, list):
            self.malformed_delta_error = "native tool_calls delta was not a list"
            return
        for raw_tool_call in raw_tool_calls:
            if not isinstance(raw_tool_call, Mapping):
                self.malformed_delta_error = "native tool_calls delta was malformed"
                continue
            self.apply_delta(raw_tool_call)

    def apply_delta(self, raw_tool_call: Mapping[str, Any]) -> None:
        call_type = raw_tool_call.get("type")
        if call_type is not None and call_type != "function":
            self.malformed_delta_error = (
                f"unsupported native tool call type {call_type!r}"
            )
            return
        raw_index = raw_tool_call.get("index")
        if raw_index is None:
            index = 0
        elif (
            not isinstance(raw_index, int)
            or isinstance(raw_index, bool)
            or raw_index < 0
        ):
            self.malformed_delta_error = "native tool_calls delta had an invalid index"
            return
        else:
            index = raw_index
        buffer = self.by_index.setdefault(index, _ToolCallAccumulator())

        call_id = raw_tool_call.get("id")
        if isinstance(call_id, str) and call_id:
            buffer.update_call_id(call_id)
        function = raw_tool_call.get("function")
        if not isinstance(function, Mapping):
            return
        name = function.get("name")
        if isinstance(name, str) and name:
            buffer.update_name(name)
        arguments = function.get("arguments")
        if isinstance(arguments, str) and arguments:
            buffer.append_arguments(arguments)

    def pop_completed(
        self,
        *,
        allowed_tool_names: frozenset[str] | None = None,
    ) -> list[CanonicalToolCall]:
        completed: list[CanonicalToolCall] = []
        emitted_call_ids = {
            buffer.emitted_call[0]
            for buffer in self.by_index.values()
            if buffer.emitted_call is not None
        }
        for index in sorted(self.by_index):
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
            if candidate[0] in emitted_call_ids:
                continue
            # Emit the normalized event as soon as one complete JSON object is
            # available. Provider snapshots or trailing fragments can still
            # arrive afterward, so continuation replay must use this frozen
            # identity. ModelToolLoop keeps execution behind terminal commit.
            buffer.emitted_call = candidate
            emitted_call_ids.add(candidate[0])
            completed.append(
                CanonicalToolCall(
                    provider_index=index,
                    call_id=candidate[0],
                    name=candidate[1],
                    arguments=candidate[2],
                )
            )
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
                CanonicalToolCall(
                    provider_index=index,
                    call_id=call_id,
                    name=name,
                    arguments=arguments,
                ).to_openai_chat()
            )
        return calls

    def terminal_protocol_error(
        self,
        *,
        allowed_tool_names: frozenset[str],
    ) -> str | None:
        """Return the first invalid native call after the provider turn ends."""

        if self.malformed_delta_error is not None:
            return self.malformed_delta_error
        call_id_indexes: dict[str, int] = {}
        for index in sorted(self.by_index):
            buffer = self.by_index[index]
            if not buffer.call_id.strip() or not buffer.name:
                return f"tool call at index {index} omitted its id or function name"
            completed_call = buffer.completed_call()
            if (
                buffer.emitted_call is not None
                and completed_call != buffer.emitted_call
            ):
                return (
                    f"tool call at index {index} changed identity or arguments "
                    "after it was emitted"
                )
            prior_index = call_id_indexes.get(buffer.call_id)
            if prior_index is not None:
                return (
                    f"duplicate tool call id {buffer.call_id!r} at indexes "
                    f"{prior_index} and {index}"
                )
            call_id_indexes[buffer.call_id] = index
            if buffer.name not in allowed_tool_names:
                return f"tool call named undeclared function {buffer.name!r}"
            if buffer._json_invalid:
                return f"tool call {buffer.call_id!r} contained invalid arguments"
            if buffer._validated_arguments is None:
                return f"tool call {buffer.call_id!r} ended with incomplete arguments"
        return None


__all__ = [
    "CanonicalToolCall",
    "StreamingToolCallBuffers",
    "ToolCallProtocolError",
    "json_object_arguments",
    "parse_openai_chat_tool_calls",
]
