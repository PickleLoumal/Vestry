"""Qwen3.6 Chat Completions adapter for Vestry's Responses-like runtime.

Qwen3.6 is served through an OpenAI-compatible ``/chat/completions`` endpoint,
while Vestry's orchestrator consumes Responses-style events and durable
continuation state. This module owns that translation without coupling Qwen to
the GLM or DeepSeek provider implementations.
"""

from __future__ import annotations

import copy
import hashlib
import json
import re
import ssl
import time
import uuid
from collections import deque
from collections.abc import AsyncGenerator, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

from vestry.config import settings
from vestry.infrastructure.ai_usage import (
    normalized_usage_dict,
    record_ai_usage,
    reported_active_context_tokens,
)
from vestry.infrastructure.clients.inference_transport import (
    inference_http_client,
    inference_unavailable_message,
)
from vestry.infrastructure.clients.response_turn_adapter import (
    responses_input_to_openai_chat,
)
from vestry.infrastructure.clients.responses_types import (
    ResponseAssistantMessageDelta,
    ResponseAssistantMessageDone,
    ResponseAssistantMessageStart,
    ResponseCompleted,
    ResponseReasoningDelta,
    ResponseReasoningUpdate,
    ResponseStreamEvent,
    ResponseToolCall,
)
from vestry.infrastructure.clients.sse import iter_sse_data_payloads
from vestry.infrastructure.clients.streaming_tool_calls import (
    CanonicalToolCall,
    StreamingToolCallBuffers,
    ToolCallProtocolError,
    parse_openai_chat_tool_calls,
)
from vestry.logging import get_logger
from vestry.runtime.provider_credentials import resolve_provider_api_key
from vestry.runtime.provider_tool_projection import (
    ProviderToolPolicy,
    resolve_provider_tool_policy,
)
from vestry.runtime.run_latency import run_id_from_metadata, run_latency_registry

logger = get_logger(__name__)

_CONTINUATION_PROVIDER = "qwen"
_CONTINUATION_SCHEMA_VERSION = 1
_DEFAULT_DIRECT_MAX_TOKENS = 32768
_QWEN_TOOL_OPEN_PATTERN = re.compile(r"<\s*tool_call\s*>", re.IGNORECASE)
_QWEN_TOOL_BLOCK_PATTERN = re.compile(
    r"<\s*tool_call\s*>\s*(?P<body>.*?)\s*<\s*/\s*tool_call\s*>",
    re.IGNORECASE | re.DOTALL,
)
_QWEN_FUNCTION_PATTERN = re.compile(
    r"<\s*function\s*=\s*(?P<name>[A-Za-z_][\w.-]*)\s*>"
    r"(?P<body>.*?)<\s*/\s*function\s*>",
    re.IGNORECASE | re.DOTALL,
)
_QWEN_PARAMETER_PATTERN = re.compile(
    r"<\s*parameter\s*=\s*(?P<name>[A-Za-z_][\w.-]*)\s*>"
    r"(?P<value>.*?)<\s*/\s*parameter\s*>",
    re.IGNORECASE | re.DOTALL,
)


class _QwenRetryableProtocolError(RuntimeError):
    """A structurally incomplete generation that is safe to retry."""

    retryable = True


@dataclass
class _QwenConversationState:
    """Exact OpenAI-chat history required for Qwen tool continuation."""

    messages: list[dict[str, Any]]

    def to_continuation_state(self) -> dict[str, Any]:
        return {
            "schema_version": _CONTINUATION_SCHEMA_VERSION,
            "provider": _CONTINUATION_PROVIDER,
            "messages": copy.deepcopy(self.messages),
        }

    @classmethod
    def from_continuation_state(
        cls,
        raw: Mapping[str, Any],
    ) -> _QwenConversationState:
        if raw.get("schema_version") != _CONTINUATION_SCHEMA_VERSION:
            raise ValueError("Unsupported Qwen continuation schema version")
        if raw.get("provider") != _CONTINUATION_PROVIDER:
            raise ValueError("Continuation state belongs to a different provider")
        messages = raw.get("messages")
        if not isinstance(messages, list) or not all(
            isinstance(message, dict) for message in messages
        ):
            raise ValueError("Qwen continuation state is missing messages")
        return cls(messages=copy.deepcopy(messages))


@dataclass(frozen=True, slots=True)
class _QwenRawToolCall:
    name: str
    arguments: str


@dataclass(frozen=True, slots=True)
class _EmittedQwenToolCall:
    call_id: str
    name: str
    arguments: str
    output_index: int


@dataclass
class _QwenToolCallLedger:
    """Normalize both Qwen wire variants into one continuation ledger."""

    response_id: str
    emitted: list[_EmittedQwenToolCall] = field(default_factory=list)
    raw_calls: list[_QwenRawToolCall] = field(default_factory=list)
    finalized: bool = False

    def accept_raw(
        self,
        calls: Iterable[_QwenRawToolCall],
    ) -> None:
        # Raw Qwen markup has no provider call id. Keep it pending until the
        # terminal boundary so a later structured mirror can remain authoritative.
        self.raw_calls.extend(calls)

    def finalize(
        self,
        native_calls: Iterable[CanonicalToolCall],
    ) -> list[_EmittedQwenToolCall]:
        if self.finalized:
            raise RuntimeError("Qwen tool-call ledger was finalized twice")
        native = sorted(native_calls, key=lambda call: call.provider_index)
        matches, matched_indexes = self._match_raw_calls(native)
        self._validate_variant_order(
            native,
            matches=matches,
            matched_indexes=matched_indexes,
        )
        ordered = self._canonical_order(native, matches=matches)
        self.emitted = self._materialize(ordered, native=native)
        self.finalized = True
        return list(self.emitted)

    def assistant_tool_calls_openai(self) -> list[dict[str, Any]]:
        return [
            {
                "id": call.call_id,
                "type": "function",
                "function": {
                    "name": call.name,
                    "arguments": call.arguments,
                },
            }
            for call in self.emitted
        ]

    def _match_raw_calls(
        self,
        native: list[CanonicalToolCall],
    ) -> tuple[list[CanonicalToolCall | None], set[int]]:
        queues: dict[tuple[str, str], deque[CanonicalToolCall]] = {}
        for call in native:
            key = _canonical_tool_call_key(call.name, call.arguments)
            queues.setdefault(key, deque()).append(call)
        matches: list[CanonicalToolCall | None] = []
        matched_indexes: set[int] = set()
        for raw_call in self.raw_calls:
            key = _canonical_tool_call_key(raw_call.name, raw_call.arguments)
            queue = queues.get(key)
            match = queue.popleft() if queue else None
            matches.append(match)
            if match is not None:
                matched_indexes.add(match.provider_index)
        return matches, matched_indexes

    def _validate_variant_order(
        self,
        native: list[CanonicalToolCall],
        *,
        matches: list[CanonicalToolCall | None],
        matched_indexes: set[int],
    ) -> None:
        anchors = [match.provider_index for match in matches if match is not None]
        if anchors != sorted(anchors):
            raise _QwenRetryableProtocolError(
                "Qwen raw and structured tool-call variants disagreed on order"
            )
        has_raw_only = any(match is None for match in matches)
        has_unanchored_native = len(matched_indexes) != len(native)
        if has_raw_only and has_unanchored_native:
            raise _QwenRetryableProtocolError(
                "Qwen mixed tool-call variants did not define one total order"
            )

    def _canonical_order(
        self,
        native: list[CanonicalToolCall],
        *,
        matches: list[CanonicalToolCall | None],
    ) -> list[tuple[_QwenRawToolCall | None, CanonicalToolCall | None]]:
        if not any(match is None for match in matches):
            return [(None, call) for call in native]
        return list(zip(self.raw_calls, matches, strict=True))

    def _materialize(
        self,
        ordered: list[tuple[_QwenRawToolCall | None, CanonicalToolCall | None]],
        *,
        native: list[CanonicalToolCall],
    ) -> list[_EmittedQwenToolCall]:
        call_ids = {call.call_id for call in native}
        materialized: list[_EmittedQwenToolCall] = []
        for output_index, (raw_call, native_call) in enumerate(ordered, start=1):
            if native_call is not None:
                call_id = native_call.call_id
                name = native_call.name
                arguments = native_call.arguments
            else:
                assert raw_call is not None
                call_id = self._next_raw_call_id(output_index, call_ids=call_ids)
                name = raw_call.name
                arguments = raw_call.arguments
            call_ids.add(call_id)
            materialized.append(
                _EmittedQwenToolCall(
                    call_id=call_id,
                    name=name,
                    arguments=arguments,
                    output_index=output_index,
                )
            )
        return materialized

    def _next_raw_call_id(self, ordinal: int, *, call_ids: set[str]) -> str:
        while (candidate := f"call_qwen_{self.response_id}_{ordinal}") in call_ids:
            ordinal += 1
        return candidate


def _qwen_tool_call_event(
    response_id: str,
    call: _EmittedQwenToolCall,
) -> ResponseToolCall:
    return ResponseToolCall(
        call_id=call.call_id,
        tool_name=call.name,
        arguments=call.arguments,
        item_id=f"qwen_tool_{response_id}_{call.output_index}",
        output_index=call.output_index,
    )


def _canonical_tool_call_key(name: str, arguments: str) -> tuple[str, str]:
    try:
        parsed = json.loads(arguments)
    except json.JSONDecodeError:
        return name, arguments.strip()
    return name, json.dumps(parsed, ensure_ascii=False, sort_keys=True)


def _parse_qwen_tool_block(
    block: str,
    *,
    allowed_tool_names: frozenset[str],
) -> _QwenRawToolCall | None:
    match = _QWEN_TOOL_BLOCK_PATTERN.fullmatch(block.strip())
    if match is None:
        return None
    body = match.group("body").strip()
    try:
        raw = json.loads(body)
    except json.JSONDecodeError:
        raw = None
    if isinstance(raw, Mapping):
        return _parse_qwen_json_tool_call(
            raw,
            allowed_tool_names=allowed_tool_names,
        )
    return _parse_qwen_xml_tool_call(
        body,
        allowed_tool_names=allowed_tool_names,
    )


def _parse_qwen_json_tool_call(
    raw: Mapping[str, Any],
    *,
    allowed_tool_names: frozenset[str],
) -> _QwenRawToolCall | None:
    name = raw.get("name")
    arguments = raw.get("arguments")
    if not isinstance(name, str) or name not in allowed_tool_names:
        return None
    if isinstance(arguments, Mapping):
        return _QwenRawToolCall(
            name=name,
            arguments=json.dumps(arguments, ensure_ascii=False),
        )
    if not isinstance(arguments, str):
        return None
    try:
        parsed_arguments = json.loads(arguments)
    except json.JSONDecodeError:
        return None
    if not isinstance(parsed_arguments, Mapping):
        return None
    return _QwenRawToolCall(
        name=name,
        arguments=json.dumps(parsed_arguments, ensure_ascii=False),
    )


def _parse_qwen_xml_tool_call(
    body: str,
    *,
    allowed_tool_names: frozenset[str],
) -> _QwenRawToolCall | None:
    function_match = _QWEN_FUNCTION_PATTERN.fullmatch(body)
    if function_match is None:
        return None
    name = function_match.group("name")
    if name not in allowed_tool_names:
        return None
    function_body = function_match.group("body")
    arguments: dict[str, Any] = {}
    position = 0
    for parameter_match in _QWEN_PARAMETER_PATTERN.finditer(function_body):
        if function_body[position : parameter_match.start()].strip():
            return None
        parameter_name = parameter_match.group("name")
        raw_value = parameter_match.group("value").strip()
        try:
            value = json.loads(raw_value)
        except json.JSONDecodeError:
            value = raw_value
        arguments[parameter_name] = value
        position = parameter_match.end()
    if function_body[position:].strip():
        return None
    return _QwenRawToolCall(
        name=name,
        arguments=json.dumps(arguments, ensure_ascii=False),
    )


@dataclass
class _QwenToolContentDecoder:
    """Normalize Qwen's raw tool-markup wire variant incrementally."""

    allowed_tool_names: frozenset[str]
    buffer: str = ""
    saw_candidate: bool = False
    rejected_candidate: bool = False

    def feed(
        self,
        chunk: str,
        *,
        eof: bool = False,
    ) -> tuple[list[str], list[_QwenRawToolCall]]:
        self.buffer += chunk
        visible: list[str] = []
        raw_calls: list[_QwenRawToolCall] = []
        while self.buffer:
            open_match = _QWEN_TOOL_OPEN_PATTERN.search(self.buffer)
            if open_match is None:
                self._flush_without_candidate(visible, eof=eof)
                break
            if not self._consume_candidate(open_match, visible, raw_calls, eof=eof):
                break
        return visible, raw_calls

    def _flush_without_candidate(self, visible: list[str], *, eof: bool) -> None:
        if eof:
            visible.append(self.buffer)
            self.buffer = ""
            return
        hold = _qwen_tool_start_suffix_length(self.buffer)
        if not hold:
            visible.append(self.buffer)
            self.buffer = ""
            return
        prefix = self.buffer[:-hold]
        if prefix:
            visible.append(prefix)
        self.buffer = self.buffer[-hold:]

    def _consume_candidate(
        self,
        open_match: re.Match[str],
        visible: list[str],
        raw_calls: list[_QwenRawToolCall],
        *,
        eof: bool,
    ) -> bool:
        prefix = self.buffer[: open_match.start()]
        if prefix:
            visible.append(prefix)
        self.buffer = self.buffer[open_match.start() :]
        self.saw_candidate = True
        block_match = _QWEN_TOOL_BLOCK_PATTERN.match(self.buffer)
        if block_match is None:
            if eof:
                self.rejected_candidate = True
                self.buffer = ""
            return False
        call = _parse_qwen_tool_block(
            block_match.group(0),
            allowed_tool_names=self.allowed_tool_names,
        )
        if call is None:
            self.rejected_candidate = True
        else:
            raw_calls.append(call)
        self.buffer = self.buffer[block_match.end() :]
        return True


def _ensure_qwen_tool_markup_valid(
    *decoders: _QwenToolContentDecoder,
) -> None:
    if any(decoder.rejected_candidate for decoder in decoders):
        raise _QwenRetryableProtocolError(
            "Qwen emitted malformed or undeclared raw tool-call markup"
        )


def _qwen_tool_start_suffix_length(value: str) -> int:
    token = "<tool_call>"
    folded = value.casefold()
    for size in range(min(len(folded), len(token) - 1), 0, -1):
        if token.startswith(folded[-size:]):
            return size
    return 0


def _provider_options(extra_body: Mapping[str, Any] | None) -> Mapping[str, Any]:
    if not isinstance(extra_body, Mapping):
        return {}
    raw = extra_body.get("provider_options")
    return raw if isinstance(raw, Mapping) else {}


def _thinking_enabled(extra_body: Mapping[str, Any] | None) -> bool:
    return _provider_options(extra_body).get("thinking") is not False


def _preserve_thinking(extra_body: Mapping[str, Any] | None) -> bool:
    return _provider_options(extra_body).get("preserve_thinking") is not False


def _provider_float_option(
    extra_body: Mapping[str, Any] | None,
    key: str,
) -> float | None:
    raw = _provider_options(extra_body).get(key)
    if isinstance(raw, int | float) and not isinstance(raw, bool):
        return float(raw)
    return None


def _provider_int_option(
    extra_body: Mapping[str, Any] | None,
    key: str,
) -> int | None:
    raw = _provider_options(extra_body).get(key)
    if isinstance(raw, int) and not isinstance(raw, bool):
        return raw
    return None


def _first_not_none(*values: float | int | None) -> float | int | None:
    for value in values:
        if value is not None:
            return value
    return None


def _usage_reasoning_effort(extra_body: Mapping[str, Any] | None) -> str:
    return "high" if _thinking_enabled(extra_body) else "none"


def _provider_user_id(metadata: Mapping[str, Any] | None) -> str | None:
    if not isinstance(metadata, Mapping):
        return None
    raw = metadata.get("user_id") or metadata.get("actor")
    if not isinstance(raw, str) or not raw.strip():
        return None
    digest = hashlib.sha256(raw.strip().encode()).hexdigest()[:32]
    return f"vestry_{digest}"


def _provider_occurred_at(
    payload: Mapping[str, Any],
    *,
    fallback: datetime,
) -> datetime:
    raw = payload.get("created")
    if isinstance(raw, int | float) and not isinstance(raw, bool):
        try:
            return datetime.fromtimestamp(raw, tz=UTC)
        except (OverflowError, OSError, ValueError):
            pass
    return fallback


def _finish_reason(payload: Mapping[str, Any]) -> str | None:
    choices = payload.get("choices")
    if not isinstance(choices, list):
        return None
    for choice in choices:
        if isinstance(choice, Mapping):
            value = choice.get("finish_reason")
            if isinstance(value, str) and value.strip():
                return value.strip()
    return None


def _reasoning_delta(payload: Mapping[str, Any]) -> tuple[str, str | None]:
    parts: list[str] = []
    field_name: str | None = None
    choices = payload.get("choices")
    if not isinstance(choices, list):
        return "", None
    for choice in choices:
        if not isinstance(choice, Mapping):
            continue
        delta = choice.get("delta")
        if not isinstance(delta, Mapping):
            continue
        for candidate in ("reasoning", "reasoning_content"):
            value = delta.get(candidate)
            if isinstance(value, str) and value:
                field_name = field_name or candidate
                parts.append(value)
                break
    return "".join(parts), field_name


def _normalized_verify(
    verify: bool | str | None,
) -> bool | ssl.SSLContext:
    if isinstance(verify, str) and verify.strip():
        ca_path = Path(verify).expanduser()
        return ssl.create_default_context(cafile=str(ca_path))
    if isinstance(verify, bool):
        return verify
    ca_bundle = (settings.qwen_tls_ca_bundle or "").strip()
    if ca_bundle:
        return ssl.create_default_context(cafile=str(Path(ca_bundle).expanduser()))
    return bool(settings.qwen_verify_ssl)


def _qwen_wire_tool_choice(
    tool_policy: ProviderToolPolicy,
    *,
    thinking: bool,
) -> object:
    if tool_policy.selection == "none":
        return "none"
    if thinking or tool_policy.selection == "auto":
        return "auto"
    if tool_policy.selection == "required":
        return "required"
    assert tool_policy.required_name is not None
    return {
        "type": "function",
        "function": {"name": tool_policy.required_name},
    }


def _qwen_tool_request_fields(
    tool_policy: ProviderToolPolicy,
    *,
    thinking: bool,
    parallel_tool_calls: bool | None,
) -> dict[str, Any]:
    if not tool_policy.declarations:
        return {}
    declarations = tool_policy.mutable_declarations()
    if thinking and tool_policy.selection == "specific":
        declarations = [
            declaration
            for declaration in declarations
            if isinstance(function := declaration.get("function"), Mapping)
            and function.get("name") == tool_policy.required_name
        ]
    fields: dict[str, Any] = {
        "tools": declarations,
        "tool_choice": _qwen_wire_tool_choice(tool_policy, thinking=thinking),
    }
    if tool_policy.selection != "none" and parallel_tool_calls is not None:
        fields["parallel_tool_calls"] = parallel_tool_calls
    return fields


def _qwen_sampling_request_fields(
    *,
    thinking: bool,
    thinking_max_output_tokens: int,
    temperature: float | None,
    max_output_tokens: int | None,
    extra_body: Mapping[str, Any] | None,
) -> dict[str, float | int | None]:
    default_max_tokens = (
        thinking_max_output_tokens if thinking else _DEFAULT_DIRECT_MAX_TOKENS
    )
    return {
        "temperature": _first_not_none(
            _provider_float_option(extra_body, "temperature"),
            temperature,
            1.0 if thinking else 0.7,
        ),
        "top_p": _first_not_none(
            _provider_float_option(extra_body, "top_p"),
            0.95 if thinking else 0.8,
        ),
        "top_k": _first_not_none(_provider_int_option(extra_body, "top_k"), 20),
        "min_p": _first_not_none(_provider_float_option(extra_body, "min_p"), 0.0),
        "presence_penalty": _first_not_none(
            _provider_float_option(extra_body, "presence_penalty"),
            0.0 if thinking else 1.5,
        ),
        "repetition_penalty": _first_not_none(
            _provider_float_option(extra_body, "repetition_penalty"),
            1.0,
        ),
        "max_tokens": _first_not_none(max_output_tokens, default_max_tokens),
    }


def _first_qwen_completion_message(
    payload: Mapping[str, Any],
) -> Mapping[str, Any] | None:
    """Return the message envelope owned by Chat Completions decoding."""

    choices = payload.get("choices")
    if not isinstance(choices, list) or not choices:
        return None
    first = choices[0]
    if not isinstance(first, Mapping):
        return None
    message = first.get("message")
    return message if isinstance(message, Mapping) else None


def _qwen_reasoning_text(
    message: Mapping[str, Any],
) -> tuple[str, str | None]:
    for field_name in ("reasoning", "reasoning_content"):
        value = message.get(field_name)
        if isinstance(value, str) and value:
            return value, field_name
    return "", None


def _qwen_non_stream_tool_calls(
    message: Mapping[str, Any],
    *,
    allowed_tool_names: frozenset[str],
    raw_calls: list[_QwenRawToolCall],
) -> list[dict[str, Any]]:
    try:
        native_calls = parse_openai_chat_tool_calls(
            message.get("tool_calls"),
            allowed_tool_names=allowed_tool_names,
        )
    except ToolCallProtocolError as exc:
        raise _QwenRetryableProtocolError(f"Qwen returned {exc}") from exc
    ledger = _QwenToolCallLedger(response_id=f"nonstream_{uuid.uuid4().hex}")
    ledger.accept_raw(raw_calls)
    ledger.finalize(native_calls)
    return ledger.assistant_tool_calls_openai()


def _qwen_responses_output(message: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Project one validated assistant message into Responses output items."""

    output: list[dict[str, Any]] = []
    content = message["content"]
    if content.strip():
        output.append(
            {
                "type": "message",
                "content": [{"type": "output_text", "text": content}],
            }
        )
    for call in message.get("tool_calls", ()):
        function = call["function"]
        output.append(
            {
                "type": "function_call",
                "call_id": call["id"],
                "name": function["name"],
                "arguments": function["arguments"],
            }
        )
    return output


def _decode_qwen_stream_payload(payload: str) -> Mapping[str, Any] | None:
    if payload == "[DONE]":
        return None
    try:
        decoded = json.loads(payload)
    except json.JSONDecodeError as exc:
        raise _QwenRetryableProtocolError(
            "Qwen emitted invalid Chat Completions SSE JSON"
        ) from exc
    if not isinstance(decoded, Mapping):
        raise _QwenRetryableProtocolError(
            "Qwen emitted a non-object Chat Completions SSE event"
        )
    return decoded


async def _iter_qwen_stream_payloads(
    response: httpx.Response,
    *,
    run_id: str | None,
    model: str,
) -> AsyncGenerator[Mapping[str, Any], None]:
    first_byte_observed = False
    async for payload in iter_sse_data_payloads(response):
        if not first_byte_observed:
            first_byte_observed = True
            if run_id is not None:
                run_latency_registry.mark(
                    run_id,
                    "first_provider_byte",
                    attributes={"provider": "qwen", "model": model},
                )
        decoded = _decode_qwen_stream_payload(payload)
        if decoded is not None:
            yield decoded


def _qwen_empty_usage() -> dict[str, int]:
    return {
        "input_tokens": 0,
        "cached_input_tokens": 0,
        "output_tokens": 0,
        "reasoning_tokens": 0,
    }


def _has_complete_qwen_usage(raw_usage: object) -> bool:
    if not isinstance(raw_usage, Mapping):
        return False
    for input_key, output_key in (
        ("prompt_tokens", "completion_tokens"),
        ("input_tokens", "output_tokens"),
    ):
        values = (raw_usage.get(input_key), raw_usage.get(output_key))
        if all(
            isinstance(value, int) and not isinstance(value, bool) and value >= 0
            for value in values
        ):
            return True
    return False


@dataclass
class _QwenStreamAssembler:
    """Own Qwen native/raw tool assembly and exact assistant replay state."""

    response_id: str
    tool_policy: ProviderToolPolicy
    thinking: bool
    provider_request_id: str
    provider_occurred_at: datetime
    assistant_content: str = ""
    assistant_reasoning: str = ""
    assistant_reasoning_field: str | None = None
    reasoning_started: bool = False
    assistant_message_started: bool = False
    tool_buffers: StreamingToolCallBuffers = field(
        default_factory=StreamingToolCallBuffers
    )
    content_decoder: _QwenToolContentDecoder = field(init=False)
    reasoning_decoder: _QwenToolContentDecoder = field(init=False)
    tool_call_ledger: _QwenToolCallLedger = field(init=False)
    raw_tool_call_count: int = 0
    usage: dict[str, int] = field(default_factory=_qwen_empty_usage)
    usage_reported: bool = False
    active_context_tokens: int | None = None
    finish_reason: str | None = None

    @property
    def assistant_item_id(self) -> str:
        return f"qwen_message_{self.response_id}_0"

    def __post_init__(self) -> None:
        allowed_names = self.tool_policy.allowed_names
        self.content_decoder = _QwenToolContentDecoder(allowed_names)
        self.reasoning_decoder = _QwenToolContentDecoder(allowed_names)
        self.tool_call_ledger = _QwenToolCallLedger(response_id=self.response_id)

    def accept(self, payload: Mapping[str, Any]) -> list[ResponseStreamEvent]:
        self._accept_provider_identity(payload)
        self.finish_reason = _finish_reason(payload) or self.finish_reason
        self._accept_usage(payload.get("usage"))
        events = self._reasoning_events(payload)
        choices = payload.get("choices")
        if not isinstance(choices, list):
            return events
        for choice in choices:
            events.extend(self._choice_events(choice))
        return events

    def _accept_provider_identity(self, payload: Mapping[str, Any]) -> None:
        request_id = payload.get("id")
        if isinstance(request_id, str) and request_id.strip():
            self.provider_request_id = request_id.strip()
        self.provider_occurred_at = _provider_occurred_at(
            payload,
            fallback=self.provider_occurred_at,
        )

    def _accept_usage(self, raw_usage: object) -> None:
        if not _has_complete_qwen_usage(raw_usage):
            return
        self.usage.update(normalized_usage_dict(raw_usage))
        self.usage_reported = True
        self.active_context_tokens = reported_active_context_tokens(raw_usage)

    def _reasoning_events(
        self,
        payload: Mapping[str, Any],
    ) -> list[ResponseStreamEvent]:
        reasoning_text, reasoning_field = _reasoning_delta(payload)
        if not reasoning_text:
            return []
        self.assistant_reasoning_field = (
            self.assistant_reasoning_field or reasoning_field
        )
        chunks, raw_calls = self.reasoning_decoder.feed(reasoning_text)
        events = self._text_events(chunks, reasoning=True)
        events.extend(self._raw_tool_events(raw_calls))
        return events

    def _choice_events(self, choice: object) -> list[ResponseStreamEvent]:
        if not isinstance(choice, Mapping):
            return []
        delta = choice.get("delta")
        if not isinstance(delta, Mapping):
            return []
        events: list[ResponseStreamEvent] = []
        content = delta.get("content")
        if isinstance(content, str) and content:
            chunks, raw_calls = self.content_decoder.feed(content)
            events.extend(self._text_events(chunks, reasoning=False))
            events.extend(self._raw_tool_events(raw_calls))
        events.extend(self._native_tool_events(delta.get("tool_calls")))
        return events

    def _text_events(
        self,
        chunks: Iterable[str],
        *,
        reasoning: bool,
    ) -> list[ResponseStreamEvent]:
        events: list[ResponseStreamEvent] = []
        for chunk in chunks:
            if reasoning and self.thinking:
                events.extend(self._reasoning_chunk_events(chunk))
            else:
                self.assistant_content += chunk
                if not self.assistant_message_started:
                    self.assistant_message_started = True
                    events.append(
                        ResponseAssistantMessageStart(
                            item_id=self.assistant_item_id,
                            phase=None,
                            output_index=0,
                        )
                    )
                events.append(
                    ResponseAssistantMessageDelta(
                        item_id=self.assistant_item_id,
                        phase=None,
                        text=chunk,
                        output_index=0,
                    )
                )
        return events

    def _reasoning_chunk_events(self, chunk: str) -> list[ResponseStreamEvent]:
        self.assistant_reasoning += chunk
        events: list[ResponseStreamEvent] = []
        if not self.reasoning_started:
            self.reasoning_started = True
            events.append(ResponseReasoningUpdate(reasoning_tokens=0))
        events.append(ResponseReasoningDelta(text=chunk))
        return events

    def _raw_tool_events(
        self,
        raw_calls: Iterable[_QwenRawToolCall],
    ) -> list[ResponseStreamEvent]:
        materialized = list(raw_calls)
        self.tool_call_ledger.accept_raw(materialized)
        self.raw_tool_call_count += len(materialized)
        if materialized:
            self.finish_reason = "tool_calls"
        return []

    def _native_tool_events(self, raw_tool_calls: object) -> list[ResponseStreamEvent]:
        self.tool_buffers.apply_deltas(raw_tool_calls)
        return []

    def finalize(self) -> tuple[list[ResponseStreamEvent], dict[str, Any]]:
        events = self._decoder_final_events()
        self._log_raw_tool_variant()
        _ensure_qwen_tool_markup_valid(
            self.content_decoder,
            self.reasoning_decoder,
        )
        protocol_error = self.tool_buffers.terminal_protocol_error(
            allowed_tool_names=self.tool_policy.allowed_names,
        )
        if protocol_error is not None:
            raise _QwenRetryableProtocolError(f"Qwen {protocol_error}")
        native_calls = self.tool_buffers.pop_completed(
            allowed_tool_names=self.tool_policy.allowed_names,
        )
        events.extend(
            _qwen_tool_call_event(self.response_id, call)
            for call in self.tool_call_ledger.finalize(native_calls)
        )
        if self.tool_call_ledger.emitted:
            self.finish_reason = "tool_calls"
        events.extend(self._assistant_done_events())
        events.extend(self._reasoning_done_events())
        message = self._assistant_message()
        self._validate_terminal_message(message)
        return events, message

    def _assistant_done_events(self) -> list[ResponseStreamEvent]:
        if not self.assistant_message_started:
            return []
        return [
            ResponseAssistantMessageDone(
                item_id=self.assistant_item_id,
                phase=None,
                text=self.assistant_content,
                output_index=0,
            )
        ]

    def _decoder_final_events(self) -> list[ResponseStreamEvent]:
        reasoning_chunks, reasoning_calls = self.reasoning_decoder.feed("", eof=True)
        events = self._text_events(reasoning_chunks, reasoning=True)
        events.extend(self._raw_tool_events(reasoning_calls))
        content_chunks, content_calls = self.content_decoder.feed("", eof=True)
        events.extend(self._text_events(content_chunks, reasoning=False))
        events.extend(self._raw_tool_events(content_calls))
        return events

    def _reasoning_done_events(self) -> list[ResponseStreamEvent]:
        reasoning_tokens = self.usage.get("reasoning_tokens", 0)
        if not self.reasoning_started or reasoning_tokens <= 0:
            return []
        return [ResponseReasoningUpdate(reasoning_tokens=reasoning_tokens)]

    def _assistant_message(self) -> dict[str, Any]:
        message: dict[str, Any] = {
            "role": "assistant",
            "content": self.assistant_content or "",
        }
        if self.assistant_reasoning:
            message[self.assistant_reasoning_field or "reasoning"] = (
                self.assistant_reasoning
            )
        tool_calls = self.tool_call_ledger.assistant_tool_calls_openai()
        if tool_calls:
            message["tool_calls"] = tool_calls
        return message

    def _validate_terminal_message(self, message: Mapping[str, Any]) -> None:
        tool_calls = message.get("tool_calls")
        if self.tool_policy.requires_call and not tool_calls:
            raise _QwenRetryableProtocolError(
                "Qwen returned final content when a tool call was required"
            )
        if self.assistant_content.strip() or tool_calls:
            return
        self._log_empty_completion()
        raise _QwenRetryableProtocolError(
            "Qwen stream ended without final content or a valid tool call"
        )

    def _log_raw_tool_variant(self) -> None:
        if self.raw_tool_call_count:
            logger.warning(
                "qwen_raw_tool_calls_normalized",
                response_id=self.response_id,
                count=self.raw_tool_call_count,
                sources={
                    "content": self.content_decoder.saw_candidate,
                    "reasoning": self.reasoning_decoder.saw_candidate,
                },
            )
        for decoder_name, decoder in (
            ("content", self.content_decoder),
            ("reasoning", self.reasoning_decoder),
        ):
            if decoder.rejected_candidate:
                logger.warning(
                    "qwen_raw_tool_call_rejected",
                    response_id=self.response_id,
                    source=decoder_name,
                )

    def _log_empty_completion(self) -> None:
        logger.warning(
            "qwen_stream_empty_completion",
            response_id=self.response_id,
            finish_reason=self.finish_reason,
            allowed_tool_count=len(self.tool_policy.allowed_names),
            emitted_tool_call_count=len(self.tool_call_ledger.emitted),
            assistant_content_chars=len(self.assistant_content),
            assistant_reasoning_chars=len(self.assistant_reasoning),
            content_tool_candidate=self.content_decoder.saw_candidate,
            content_tool_candidate_rejected=self.content_decoder.rejected_candidate,
            reasoning_tool_candidate=self.reasoning_decoder.saw_candidate,
            reasoning_tool_candidate_rejected=(
                self.reasoning_decoder.rejected_candidate
            ),
            usage=self.usage,
        )


class QwenResponsesClient:
    """Translate Qwen3.6 chat completions into Vestry runtime events."""

    def __init__(
        self,
        *,
        api_key: str | None = None,
        base_url: str | None = None,
        timeout: int = 300,
        verify: bool | str | None = None,
        thinking_max_output_tokens: int | None = None,
    ) -> None:
        self._explicit_api_key = api_key
        self._base_url = (base_url or settings.qwen_base_url).rstrip("/")
        self._timeout = timeout
        self._verify = _normalized_verify(verify)
        self._thinking_max_output_tokens = (
            settings.qwen_thinking_max_output_tokens
            if thinking_max_output_tokens is None
            else thinking_max_output_tokens
        )
        self._http: httpx.AsyncClient | None = None
        if self._verify is False:
            logger.warning(
                "qwen_tls_verification_disabled",
                base_url=self._base_url,
            )

    @property
    def enabled(self) -> bool:
        return bool(self._resolved_api_key())

    def _resolved_api_key(self) -> str | None:
        return resolve_provider_api_key(
            "qwen",
            explicit=self._explicit_api_key,
            deployment_fallback=settings.qwen_api_key,
        )

    def _require_enabled(self) -> None:
        if not self.enabled:
            raise RuntimeError(
                inference_unavailable_message(
                    "Qwen API not configured. Set QWEN_API_KEY in config/.env.local"
                )
            )

    def _get_http(self) -> httpx.AsyncClient:
        if self._http is None or self._http.is_closed:
            self._http = inference_http_client(
                "qwen",
                timeout=httpx.Timeout(self._timeout, connect=30),
                verify=self._verify,
            )
        return self._http

    async def prewarm_transport(self) -> None:
        if not self.enabled:
            return
        response = await self._get_http().get(
            f"{self._base_url}/models",
            headers=self._headers(),
            timeout=httpx.Timeout(5.0, connect=5.0),
        )
        response.raise_for_status()
        await response.aread()

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self._resolved_api_key() or ''}",
            "Content-Type": "application/json",
        }

    def _url(self) -> str:
        return f"{self._base_url}/chat/completions"

    @staticmethod
    def _messages_from_input(
        input_payload: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        messages = responses_input_to_openai_chat(input_payload)
        for message in messages:
            if message.get("role") != "assistant":
                continue
            if message.get("tool_calls") and message.get("content") is None:
                message["content"] = ""
        return messages

    def _state_for_turn(
        self,
        *,
        input_payload: Any,
        previous_response_id: str | None,
        continuation_state: Mapping[str, Any] | None,
        instructions: str | None,
    ) -> _QwenConversationState:
        if continuation_state is not None:
            state = _QwenConversationState.from_continuation_state(continuation_state)
            if isinstance(input_payload, list):
                state.messages.extend(self._messages_from_input(input_payload))
            return state
        if previous_response_id is not None:
            raise RuntimeError(
                "Qwen continuation state is required for the prior response"
            )
        if not isinstance(input_payload, list):
            raise TypeError("Qwen expected list input on first turn")
        messages = self._messages_from_input(input_payload)
        if instructions is not None:
            messages.insert(0, {"role": "system", "content": instructions})
        return _QwenConversationState(messages=messages)

    def _request_body(
        self,
        *,
        model: str,
        messages: list[dict[str, Any]],
        tool_policy: ProviderToolPolicy,
        stream: bool,
        temperature: float | None,
        max_output_tokens: int | None,
        text: Mapping[str, Any] | None,
        parallel_tool_calls: bool | None,
        metadata: Mapping[str, Any] | None,
        extra_body: Mapping[str, Any] | None,
    ) -> dict[str, Any]:
        thinking = _thinking_enabled(extra_body)
        options = _provider_options(extra_body)
        body: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "stream": stream,
            "chat_template_kwargs": {
                "enable_thinking": thinking,
                "preserve_thinking": _preserve_thinking(extra_body),
            },
        }
        if stream:
            body["stream_options"] = {"include_usage": True}
        body.update(
            _qwen_tool_request_fields(
                tool_policy,
                thinking=thinking,
                parallel_tool_calls=parallel_tool_calls,
            )
        )
        body.update(
            _qwen_sampling_request_fields(
                thinking=thinking,
                thinking_max_output_tokens=self._thinking_max_output_tokens,
                temperature=temperature,
                max_output_tokens=max_output_tokens,
                extra_body=extra_body,
            )
        )

        provider_user_id = _provider_user_id(metadata)
        if provider_user_id is not None:
            body["user"] = provider_user_id
        if isinstance(text, Mapping):
            text_format = text.get("format")
            if isinstance(text_format, Mapping) and text_format.get("type") in {
                "json_schema",
                "json_object",
            }:
                body["response_format"] = {"type": "json_object"}
        if "seed" in options:
            body["seed"] = options["seed"]
        # vLLM can leak the template's closing </think> marker into streamed
        # content when a stop sequence is supplied for a reasoning request.
        # Qwen's own chat template already terminates the answer, so preserving
        # a custom stop is useful only in direct mode.
        if not thinking and "stop" in options:
            body["stop"] = options["stop"]
        return body

    @staticmethod
    def _message_from_completion(
        payload: Mapping[str, Any],
        *,
        allowed_tool_names: frozenset[str],
        thinking: bool,
    ) -> dict[str, Any]:
        raw_message = _first_qwen_completion_message(payload)
        if raw_message is None:
            return {"role": "assistant", "content": ""}
        raw_content = raw_message.get("content")
        content = raw_content if isinstance(raw_content, str) else ""
        reasoning_text, reasoning_field = _qwen_reasoning_text(raw_message)

        content_decoder = _QwenToolContentDecoder(allowed_tool_names)
        content_chunks, content_raw_calls = content_decoder.feed(
            content,
            eof=True,
        )
        reasoning_decoder = _QwenToolContentDecoder(allowed_tool_names)
        reasoning_chunks, reasoning_raw_calls = reasoning_decoder.feed(
            reasoning_text,
            eof=True,
        )
        _ensure_qwen_tool_markup_valid(content_decoder, reasoning_decoder)
        visible_content = "".join(content_chunks)
        cleaned_reasoning = "".join(reasoning_chunks)
        message: dict[str, Any] = {
            "role": "assistant",
            "content": visible_content,
        }
        if cleaned_reasoning and thinking:
            message[reasoning_field or "reasoning"] = cleaned_reasoning
        elif cleaned_reasoning:
            # A non-thinking Qwen deployment can still place visible answer
            # text in the reasoning field. Preserve the provider's logical
            # reasoning-then-content order, matching the streaming decoder.
            message["content"] = f"{cleaned_reasoning}{visible_content}"

        tool_calls = _qwen_non_stream_tool_calls(
            raw_message,
            allowed_tool_names=allowed_tool_names,
            # The Chat Completions message orders reasoning before final
            # content. Both raw wire variants must use that same total order.
            raw_calls=[*reasoning_raw_calls, *content_raw_calls],
        )
        if tool_calls:
            message["tool_calls"] = tool_calls
        return message

    async def _record_usage(
        self,
        *,
        model: str,
        usage: Mapping[str, Any] | None,
        metadata: Mapping[str, Any] | None,
        started_at: float,
        extra_body: Mapping[str, Any] | None,
        provider_request_id: str,
        provider_occurred_at: datetime,
    ) -> None:
        await record_ai_usage(
            provider="qwen",
            model=model,
            usage=usage,
            metadata=metadata,
            duration_ms=int((time.perf_counter() - started_at) * 1000),
            reasoning_effort=_usage_reasoning_effort(extra_body),
            provider_request_id=provider_request_id,
            provider_occurred_at=provider_occurred_at,
        )

    async def _create_non_stream(
        self,
        *,
        model: str,
        input_payload: Any,
        tool_policy: ProviderToolPolicy,
        previous_response_id: str | None,
        temperature: float | None,
        max_output_tokens: int | None,
        text: Mapping[str, Any] | None,
        parallel_tool_calls: bool | None,
        metadata: Mapping[str, Any] | None,
        extra_body: Mapping[str, Any] | None,
        continuation_state: Mapping[str, Any] | None,
        instructions: str | None,
    ) -> dict[str, Any]:
        state = self._state_for_turn(
            input_payload=input_payload,
            previous_response_id=previous_response_id,
            continuation_state=continuation_state,
            instructions=instructions,
        )
        body = self._request_body(
            model=model,
            messages=state.messages,
            tool_policy=tool_policy,
            stream=False,
            temperature=temperature,
            max_output_tokens=max_output_tokens,
            text=text,
            parallel_tool_calls=parallel_tool_calls,
            metadata=metadata,
            extra_body=extra_body,
        )
        started_at = time.perf_counter()
        provider_occurred_at = datetime.now(UTC)
        response = await self._get_http().post(
            self._url(),
            content=json.dumps(body, ensure_ascii=False),
            headers=self._headers(),
        )
        if response.status_code != 200:
            raise httpx.HTTPStatusError(
                f"Qwen API error {response.status_code}",
                request=response.request,
                response=response,
            )
        try:
            payload = response.json()
        except json.JSONDecodeError as exc:
            raise _QwenRetryableProtocolError(
                "Qwen returned invalid Chat Completions JSON"
            ) from exc
        if not isinstance(payload, Mapping):
            raise _QwenRetryableProtocolError(
                "Qwen returned a non-object Chat Completions payload"
            )
        message = self._message_from_completion(
            payload,
            allowed_tool_names=tool_policy.allowed_names,
            thinking=_thinking_enabled(extra_body),
        )
        if tool_policy.requires_call and not message.get("tool_calls"):
            raise _QwenRetryableProtocolError(
                "Qwen returned final content when a tool call was required"
            )
        if not str(message.get("content") or "").strip() and not message.get(
            "tool_calls"
        ):
            raise _QwenRetryableProtocolError(
                "Qwen returned a completion without final content or a valid tool call"
            )
        state.messages.append(message)
        response_id = str(uuid.uuid4())
        provider_request_id = payload.get("id")
        if not isinstance(provider_request_id, str) or not provider_request_id.strip():
            provider_request_id = f"qwen:{response_id}"
        else:
            provider_request_id = provider_request_id.strip()
        provider_occurred_at = _provider_occurred_at(
            payload,
            fallback=provider_occurred_at,
        )
        raw_usage = payload.get("usage")
        await self._record_usage(
            model=model,
            usage=raw_usage if isinstance(raw_usage, Mapping) else None,
            metadata=metadata,
            started_at=started_at,
            extra_body=extra_body,
            provider_request_id=provider_request_id,
            provider_occurred_at=provider_occurred_at,
        )
        return {
            "id": response_id,
            "output": _qwen_responses_output(message),
            "usage": normalized_usage_dict(raw_usage),
            "usage_metadata": raw_usage or {},
            "continuation_state": state.to_continuation_state(),
            "_provider_request_id": provider_request_id,
        }

    async def create(
        self,
        *,
        model: str,
        input: Any,
        tools: Iterable[dict[str, Any]] | None = None,
        stream: bool = False,
        previous_response_id: str | None = None,
        include: list[str] | None = None,
        reasoning: dict[str, Any] | None = None,
        instructions: str | None = None,
        temperature: float | None = None,
        max_output_tokens: int | None = None,
        text: dict[str, Any] | None = None,
        tool_choice: Any | None = None,
        parallel_tool_calls: bool | None = None,
        max_tool_calls: int | None = None,
        metadata: dict[str, str] | None = None,
        extra_body: dict[str, Any] | None = None,
        continuation_state: dict[str, Any] | None = None,
    ) -> Any | AsyncGenerator[ResponseStreamEvent, None]:
        self._require_enabled()
        # The provider has no max-tool-call wire control. ModelToolLoop owns
        # the cross-turn limit and must observe every call before enforcing it.
        _ = (include, reasoning, max_tool_calls)
        raw_tools = list(tools) if tools is not None else None
        tool_policy = resolve_provider_tool_policy("qwen", raw_tools or (), tool_choice)
        if not stream:
            return await self._create_non_stream(
                model=model,
                input_payload=input,
                tool_policy=tool_policy,
                previous_response_id=previous_response_id,
                temperature=temperature,
                max_output_tokens=max_output_tokens,
                text=text,
                parallel_tool_calls=parallel_tool_calls,
                metadata=metadata,
                extra_body=extra_body,
                continuation_state=continuation_state,
                instructions=instructions,
            )
        return self._stream_turn(
            model=model,
            input_payload=input,
            tool_policy=tool_policy,
            previous_response_id=previous_response_id,
            temperature=temperature,
            max_output_tokens=max_output_tokens,
            text=text,
            parallel_tool_calls=parallel_tool_calls,
            metadata=metadata,
            extra_body=extra_body,
            continuation_state=continuation_state,
            instructions=instructions,
        )

    async def _stream_turn(
        self,
        *,
        model: str,
        input_payload: Any,
        tool_policy: ProviderToolPolicy,
        previous_response_id: str | None,
        temperature: float | None,
        max_output_tokens: int | None,
        text: Mapping[str, Any] | None,
        parallel_tool_calls: bool | None,
        metadata: Mapping[str, Any] | None,
        extra_body: Mapping[str, Any] | None,
        continuation_state: Mapping[str, Any] | None,
        instructions: str | None,
    ) -> AsyncGenerator[ResponseStreamEvent, None]:
        state = self._state_for_turn(
            input_payload=input_payload,
            previous_response_id=previous_response_id,
            continuation_state=continuation_state,
            instructions=instructions,
        )
        body = self._request_body(
            model=model,
            messages=state.messages,
            tool_policy=tool_policy,
            stream=True,
            temperature=temperature,
            max_output_tokens=max_output_tokens,
            text=text,
            parallel_tool_calls=parallel_tool_calls,
            metadata=metadata,
            extra_body=extra_body,
        )
        response_id = str(uuid.uuid4())
        assembler = _QwenStreamAssembler(
            response_id=response_id,
            tool_policy=tool_policy,
            thinking=_thinking_enabled(extra_body),
            provider_request_id=f"qwen:{response_id}",
            provider_occurred_at=datetime.now(UTC),
        )
        started_at = time.perf_counter()
        logger.info(
            "qwen_stream_start",
            model=model,
            messages_len=len(state.messages),
            has_tools=bool(tool_policy.declarations),
            thinking=assembler.thinking,
            preserve_thinking=_preserve_thinking(extra_body),
        )
        async with self._get_http().stream(
            "POST",
            self._url(),
            content=json.dumps(body, ensure_ascii=False),
            headers=self._headers(),
        ) as response:
            run_id = run_id_from_metadata(metadata)
            if run_id is not None:
                run_latency_registry.mark(
                    run_id,
                    "provider_headers",
                    attributes={"provider": "qwen", "model": model},
                )
            if response.status_code != 200:
                await response.aread()
                raise httpx.HTTPStatusError(
                    f"Qwen API error {response.status_code}",
                    request=response.request,
                    response=response,
                )
            async for payload in _iter_qwen_stream_payloads(
                response,
                run_id=run_id,
                model=model,
            ):
                for event in assembler.accept(payload):
                    yield event

        terminal_events, assistant_message = assembler.finalize()
        for event in terminal_events:
            yield event
        state.messages.append(assistant_message)
        await self._record_usage(
            model=model,
            usage=assembler.usage,
            metadata=metadata,
            started_at=started_at,
            extra_body=extra_body,
            provider_request_id=assembler.provider_request_id,
            provider_occurred_at=assembler.provider_occurred_at,
        )
        logger.info(
            "qwen_stream_end",
            response_id=response_id,
            provider_request_id=assembler.provider_request_id,
            tool_calls=len(assembler.tool_call_ledger.emitted),
            usage=assembler.usage,
        )
        yield ResponseCompleted(
            response_id=response_id,
            usage=assembler.usage,
            usage_reported=assembler.usage_reported,
            active_context_tokens=assembler.active_context_tokens,
            continuation_state=state.to_continuation_state(),
            finish_reason=assembler.finish_reason,
        )

    async def close(self) -> None:
        if self._http is not None and not self._http.is_closed:
            await self._http.aclose()
            self._http = None


__all__ = ["QwenResponsesClient"]
