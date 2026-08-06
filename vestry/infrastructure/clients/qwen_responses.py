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
from collections.abc import AsyncGenerator, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx

from vestry.config import settings
from vestry.infrastructure.ai_usage import (
    normalized_usage_dict,
    record_ai_usage,
    reported_active_context_tokens,
)
from vestry.infrastructure.clients.response_turn_adapter import (
    responses_input_to_openai_chat,
)
from vestry.infrastructure.clients.responses_types import (
    ResponseCompleted,
    ResponseReasoningDelta,
    ResponseReasoningUpdate,
    ResponseStreamEvent,
    ResponseTextDelta,
    ResponseToolCall,
)
from vestry.infrastructure.clients.streaming_tool_calls import (
    StreamingToolCallBuffers,
)
from vestry.logging import get_logger
from vestry.runtime.provider_credentials import resolve_provider_api_key
from vestry.runtime.run_latency import run_id_from_metadata, run_latency_registry

logger = get_logger(__name__)

_CONTINUATION_PROVIDER = "qwen"
_CONTINUATION_SCHEMA_VERSION = 1
_MAX_RETAINED_CONVERSATIONS = 64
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
class _SSEDataDecoder:
    """Decode SSE frames across arbitrary HTTP chunk boundaries."""

    buffer: str = ""
    data_lines: list[str] = field(default_factory=list)

    def feed(self, chunk: str, *, eof: bool = False) -> list[str]:
        self.buffer += chunk
        payloads: list[str] = []
        while "\n" in self.buffer:
            line, self.buffer = self.buffer.split("\n", 1)
            self._accept_line(line.removesuffix("\r"), payloads)
        if eof:
            if self.buffer:
                self._accept_line(self.buffer.removesuffix("\r"), payloads)
                self.buffer = ""
            self._dispatch(payloads)
        return payloads

    def _accept_line(self, line: str, payloads: list[str]) -> None:
        if line == "":
            self._dispatch(payloads)
            return
        if line.startswith(":") or not line.startswith("data:"):
            return
        value = line[5:]
        if value.startswith(" "):
            value = value[1:]
        self.data_lines.append(value)

    def _dispatch(self, payloads: list[str]) -> None:
        if self.data_lines:
            payloads.append("\n".join(self.data_lines))
            self.data_lines.clear()


async def _iter_sse_payloads(response: httpx.Response) -> AsyncGenerator[str, None]:
    decoder = _SSEDataDecoder()
    async for chunk in response.aiter_text():
        for payload in decoder.feed(chunk):
            yield payload
    for payload in decoder.feed("", eof=True):
        yield payload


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
class _RecoveredQwenToolCall:
    name: str
    arguments: str


@dataclass(frozen=True, slots=True)
class _EmittedQwenToolCall:
    call_id: str
    name: str
    arguments: str
    output_index: int


@dataclass
class _QwenStreamingToolCallLedger:
    """Own online raw/native deduplication and continuation projection."""

    response_id: str
    max_tool_calls: int | None
    emitted: list[_EmittedQwenToolCall] = field(default_factory=list)
    raw_counts: dict[tuple[str, str], int] = field(default_factory=dict)
    native_counts: dict[tuple[str, str], int] = field(default_factory=dict)

    def accept_recovered(
        self,
        calls: Iterable[_RecoveredQwenToolCall],
    ) -> list[_EmittedQwenToolCall]:
        accepted: list[_EmittedQwenToolCall] = []
        for call in calls:
            key = _canonical_tool_call_key(call.name, call.arguments)
            ordinal = self.raw_counts.get(key, 0) + 1
            self.raw_counts[key] = ordinal
            if ordinal <= self.native_counts.get(key, 0):
                continue
            emitted = self._append(
                call_id=f"call_qwen_{self.response_id}_{len(self.emitted) + 1}",
                name=call.name,
                arguments=call.arguments,
            )
            if emitted is not None:
                accepted.append(emitted)
        return accepted

    def accept_native(
        self,
        calls: Iterable[tuple[str, str, str]],
    ) -> list[_EmittedQwenToolCall]:
        accepted: list[_EmittedQwenToolCall] = []
        for call_id, name, arguments in calls:
            key = _canonical_tool_call_key(name, arguments)
            ordinal = self.native_counts.get(key, 0) + 1
            self.native_counts[key] = ordinal
            if ordinal <= self.raw_counts.get(key, 0):
                continue
            emitted = self._append(
                call_id=call_id,
                name=name,
                arguments=arguments,
            )
            if emitted is not None:
                accepted.append(emitted)
        return accepted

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

    def _append(
        self,
        *,
        call_id: str,
        name: str,
        arguments: str,
    ) -> _EmittedQwenToolCall | None:
        if (
            self.max_tool_calls is not None
            and len(self.emitted) >= self.max_tool_calls
        ):
            return None
        call = _EmittedQwenToolCall(
            call_id=call_id,
            name=name,
            arguments=arguments,
            output_index=len(self.emitted) + 1,
        )
        self.emitted.append(call)
        return call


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
) -> _RecoveredQwenToolCall | None:
    match = _QWEN_TOOL_BLOCK_PATTERN.fullmatch(block.strip())
    if match is None:
        return None
    body = match.group("body").strip()
    try:
        raw = json.loads(body)
    except json.JSONDecodeError:
        raw = None
    if isinstance(raw, Mapping):
        name = raw.get("name")
        arguments = raw.get("arguments")
        if (
            isinstance(name, str)
            and name in allowed_tool_names
            and isinstance(arguments, Mapping)
        ):
            return _RecoveredQwenToolCall(
                name=name,
                arguments=json.dumps(arguments, ensure_ascii=False),
            )
        if (
            isinstance(name, str)
            and name in allowed_tool_names
            and isinstance(arguments, str)
        ):
            try:
                parsed_arguments = json.loads(arguments)
            except json.JSONDecodeError:
                return None
            if isinstance(parsed_arguments, Mapping):
                return _RecoveredQwenToolCall(
                    name=name,
                    arguments=json.dumps(parsed_arguments, ensure_ascii=False),
                )
        return None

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
    return _RecoveredQwenToolCall(
        name=name,
        arguments=json.dumps(arguments, ensure_ascii=False),
    )


@dataclass
class _QwenToolContentDecoder:
    """Recover raw Qwen tool markup when the serving parser misses it."""

    allowed_tool_names: frozenset[str]
    buffer: str = ""
    saw_candidate: bool = False
    rejected_candidate: bool = False

    def feed(
        self,
        chunk: str,
        *,
        eof: bool = False,
    ) -> tuple[list[str], list[_RecoveredQwenToolCall]]:
        if not self.allowed_tool_names:
            return ([chunk] if chunk else []), []
        self.buffer += chunk
        visible: list[str] = []
        recovered: list[_RecoveredQwenToolCall] = []
        while self.buffer:
            open_match = _QWEN_TOOL_OPEN_PATTERN.search(self.buffer)
            if open_match is None:
                if eof:
                    visible.append(self.buffer)
                    self.buffer = ""
                    break
                hold = _qwen_tool_start_suffix_length(self.buffer)
                if hold:
                    prefix = self.buffer[:-hold]
                    if prefix:
                        visible.append(prefix)
                    self.buffer = self.buffer[-hold:]
                else:
                    visible.append(self.buffer)
                    self.buffer = ""
                break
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
                break
            block = block_match.group(0)
            call = _parse_qwen_tool_block(
                block,
                allowed_tool_names=self.allowed_tool_names,
            )
            if call is None:
                self.rejected_candidate = True
            else:
                recovered.append(call)
            self.buffer = self.buffer[block_match.end() :]
        return visible, recovered


def _qwen_tool_start_suffix_length(value: str) -> int:
    token = "<tool_call>"
    folded = value.casefold()
    for size in range(min(len(folded), len(token) - 1), 0, -1):
        if token.startswith(folded[-size:]):
            return size
    return 0


def _merge_recovered_tool_calls(
    native_calls: list[dict[str, Any]],
    recovered_calls: list[_RecoveredQwenToolCall],
) -> list[_RecoveredQwenToolCall]:
    native_counts: dict[tuple[str, str], int] = {}
    for call in native_calls:
        function = call.get("function")
        if not isinstance(function, Mapping):
            continue
        name = function.get("name")
        arguments = function.get("arguments")
        if not isinstance(name, str) or not isinstance(arguments, str):
            continue
        key = _canonical_tool_call_key(name, arguments)
        native_counts[key] = native_counts.get(key, 0) + 1
    recovered_counts: dict[tuple[str, str], int] = {}
    pending: list[_RecoveredQwenToolCall] = []
    for call in recovered_calls:
        key = _canonical_tool_call_key(call.name, call.arguments)
        recovered_counts[key] = recovered_counts.get(key, 0) + 1
        if recovered_counts[key] > native_counts.get(key, 0):
            pending.append(call)
    return pending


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
            return datetime.fromtimestamp(raw, tz=timezone.utc)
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


class QwenResponsesClient:
    """Translate Qwen3.6 chat completions into Vestry runtime events."""

    def __init__(
        self,
        *,
        api_key: str | None = None,
        base_url: str | None = None,
        timeout: int = 300,
        verify: bool | str | None = None,
    ) -> None:
        self._explicit_api_key = api_key
        self._base_url = (base_url or settings.qwen_base_url).rstrip("/")
        self._timeout = timeout
        self._verify = _normalized_verify(verify)
        self._http: httpx.AsyncClient | None = None
        self._conversations: dict[str, _QwenConversationState] = {}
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
                "Qwen API not configured. Set QWEN_API_KEY in config/.env.local"
            )

    def _get_http(self) -> httpx.AsyncClient:
        if self._http is None or self._http.is_closed:
            self._http = httpx.AsyncClient(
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
    def _tools_to_openai(
        tools: list[dict[str, Any]] | None,
    ) -> list[dict[str, Any]] | None:
        if not tools:
            return None
        declarations: list[dict[str, Any]] = []
        for tool in tools:
            if tool.get("type") != "function":
                continue
            name = tool.get("name")
            if not isinstance(name, str) or not name:
                continue
            declarations.append(
                {
                    "type": "function",
                    "function": {
                        "name": name,
                        "description": tool.get("description", "") or "",
                        "parameters": tool.get("parameters")
                        or {"type": "object", "properties": {}},
                    },
                }
            )
        return declarations or None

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
    ) -> _QwenConversationState:
        if continuation_state is not None:
            state = _QwenConversationState.from_continuation_state(
                continuation_state
            )
            if isinstance(input_payload, list):
                state.messages.extend(self._messages_from_input(input_payload))
            return state
        if previous_response_id and previous_response_id in self._conversations:
            state = copy.deepcopy(self._conversations[previous_response_id])
            if isinstance(input_payload, list):
                state.messages.extend(self._messages_from_input(input_payload))
            return state
        if previous_response_id is not None:
            raise RuntimeError(
                "Qwen continuation state is unavailable for the prior response"
            )
        if not isinstance(input_payload, list):
            raise TypeError("Qwen expected list input on first turn")
        return _QwenConversationState(
            messages=self._messages_from_input(input_payload)
        )

    def _commit_conversation(
        self,
        *,
        response_id: str,
        state: _QwenConversationState,
        previous_response_id: str | None,
    ) -> None:
        self._conversations[response_id] = state
        if previous_response_id is not None:
            self._conversations.pop(previous_response_id, None)
        while len(self._conversations) > _MAX_RETAINED_CONVERSATIONS:
            self._conversations.pop(next(iter(self._conversations)))

    def _request_body(
        self,
        *,
        model: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None,
        stream: bool,
        temperature: float | None,
        max_output_tokens: int | None,
        text: Mapping[str, Any] | None,
        tool_choice: Any | None,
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
        openai_tools = self._tools_to_openai(tools)
        if openai_tools:
            body["tools"] = openai_tools
        if tool_choice is not None:
            # The logical runtime still requires a tool result before it can
            # complete.  This Qwen deployment returns an empty, zero-token
            # completion when the OpenAI ``required`` wire value is used, so
            # project that logical constraint to the compatible provider
            # value and enforce completion in ModelToolLoop.
            body["tool_choice"] = (
                "auto" if tool_choice == "required" else tool_choice
            )
        if parallel_tool_calls is not None:
            body["parallel_tool_calls"] = parallel_tool_calls

        default_temperature = 1.0 if thinking else 0.7
        body["temperature"] = _first_not_none(
            _provider_float_option(extra_body, "temperature"),
            temperature,
            default_temperature,
        )
        body["top_p"] = _first_not_none(
            _provider_float_option(extra_body, "top_p"),
            0.95 if thinking else 0.8,
        )
        body["top_k"] = _first_not_none(
            _provider_int_option(extra_body, "top_k"),
            20,
        )
        body["min_p"] = _first_not_none(
            _provider_float_option(extra_body, "min_p"),
            0.0,
        )
        body["presence_penalty"] = _first_not_none(
            _provider_float_option(extra_body, "presence_penalty"),
            0.0 if thinking else 1.5,
        )
        body["repetition_penalty"] = _first_not_none(
            _provider_float_option(extra_body, "repetition_penalty"),
            1.0,
        )
        default_max_tokens = (
            settings.qwen_thinking_max_output_tokens
            if thinking
            else _DEFAULT_DIRECT_MAX_TOKENS
        )
        body["max_tokens"] = _first_not_none(
            max_output_tokens,
            default_max_tokens,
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
        tools: list[dict[str, Any]] | None,
    ) -> dict[str, Any]:
        choices = payload.get("choices")
        if not isinstance(choices, list) or not choices:
            return {"role": "assistant", "content": ""}
        first = choices[0]
        if not isinstance(first, Mapping):
            return {"role": "assistant", "content": ""}
        raw_message = first.get("message")
        if not isinstance(raw_message, Mapping):
            return {"role": "assistant", "content": ""}
        allowed_tool_names = frozenset(
            name
            for tool in tools or ()
            if isinstance((name := tool.get("name")), str) and name
        )
        raw_content = raw_message.get("content")
        content = raw_content if isinstance(raw_content, str) else ""
        reasoning_field: str | None = None
        reasoning = raw_message.get("reasoning")
        if isinstance(reasoning, str):
            reasoning_field = "reasoning"
        else:
            reasoning = raw_message.get("reasoning_content")
            if isinstance(reasoning, str):
                reasoning_field = "reasoning_content"
        reasoning_text = reasoning if isinstance(reasoning, str) else ""

        content_decoder = _QwenToolContentDecoder(allowed_tool_names)
        content_chunks, content_recovered = content_decoder.feed(
            content,
            eof=True,
        )
        reasoning_decoder = _QwenToolContentDecoder(allowed_tool_names)
        reasoning_chunks, reasoning_recovered = reasoning_decoder.feed(
            reasoning_text,
            eof=True,
        )
        message: dict[str, Any] = {
            "role": "assistant",
            "content": "".join(content_chunks),
        }
        cleaned_reasoning = "".join(reasoning_chunks)
        if cleaned_reasoning:
            message[reasoning_field or "reasoning"] = cleaned_reasoning

        native_calls: list[dict[str, Any]] = []
        raw_tool_calls = raw_message.get("tool_calls")
        if isinstance(raw_tool_calls, list):
            for raw_call in raw_tool_calls:
                if not isinstance(raw_call, Mapping):
                    continue
                call_id = raw_call.get("id")
                function = raw_call.get("function")
                if not isinstance(call_id, str) or not isinstance(function, Mapping):
                    continue
                name = function.get("name")
                raw_arguments = function.get("arguments")
                if not isinstance(name, str) or name not in allowed_tool_names:
                    continue
                if isinstance(raw_arguments, Mapping):
                    arguments = json.dumps(raw_arguments, ensure_ascii=False)
                elif isinstance(raw_arguments, str):
                    try:
                        parsed_arguments = json.loads(raw_arguments)
                    except json.JSONDecodeError:
                        continue
                    if not isinstance(parsed_arguments, Mapping):
                        continue
                    arguments = json.dumps(parsed_arguments, ensure_ascii=False)
                else:
                    continue
                native_calls.append(
                    {
                        "id": call_id,
                        "type": "function",
                        "function": {"name": name, "arguments": arguments},
                    }
                )
        recovered_calls = _merge_recovered_tool_calls(
            native_calls,
            [*content_recovered, *reasoning_recovered],
        )
        for index, recovered_call in enumerate(recovered_calls):
            native_calls.append(
                {
                    "id": f"call_qwen_nonstream_{uuid.uuid4().hex}_{index + 1}",
                    "type": "function",
                    "function": {
                        "name": recovered_call.name,
                        "arguments": recovered_call.arguments,
                    },
                }
            )
        if native_calls:
            message["tool_calls"] = native_calls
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
        try:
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
        except Exception:
            logger.exception(
                "qwen_ai_usage_record_failed",
                provider_request_id=provider_request_id,
            )

    async def _create_non_stream(
        self,
        *,
        model: str,
        input_payload: Any,
        tools: list[dict[str, Any]] | None,
        previous_response_id: str | None,
        temperature: float | None,
        max_output_tokens: int | None,
        text: Mapping[str, Any] | None,
        tool_choice: Any | None,
        parallel_tool_calls: bool | None,
        metadata: Mapping[str, Any] | None,
        extra_body: Mapping[str, Any] | None,
        continuation_state: Mapping[str, Any] | None,
    ) -> dict[str, Any]:
        state = self._state_for_turn(
            input_payload=input_payload,
            previous_response_id=previous_response_id,
            continuation_state=continuation_state,
        )
        body = self._request_body(
            model=model,
            messages=state.messages,
            tools=tools,
            stream=False,
            temperature=temperature,
            max_output_tokens=max_output_tokens,
            text=text,
            tool_choice=tool_choice,
            parallel_tool_calls=parallel_tool_calls,
            metadata=metadata,
            extra_body=extra_body,
        )
        started_at = time.perf_counter()
        provider_occurred_at = datetime.now(timezone.utc)
        response = await self._get_http().post(
            self._url(),
            content=json.dumps(body, ensure_ascii=False),
            headers=self._headers(),
        )
        if response.status_code != 200:
            raise RuntimeError(
                f"Qwen API error {response.status_code}: {response.text[:500]}"
            )
        payload = response.json()
        if not isinstance(payload, Mapping):
            raise RuntimeError("Qwen returned a non-object completion payload")
        message = self._message_from_completion(payload, tools=tools)
        if not str(message.get("content") or "").strip() and not message.get(
            "tool_calls"
        ):
            raise _QwenRetryableProtocolError(
                "Qwen returned a completion without final content or a valid "
                "tool call"
            )
        state.messages.append(message)
        response_id = str(uuid.uuid4())
        provider_request_id = payload.get("id")
        if not isinstance(provider_request_id, str) or not provider_request_id:
            provider_request_id = f"qwen:{response_id}"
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
        self._commit_conversation(
            response_id=response_id,
            state=state,
            previous_response_id=previous_response_id,
        )
        content = message.get("content")
        return {
            "id": response_id,
            "output": [
                {
                    "type": "message",
                    "content": [
                        {
                            "type": "output_text",
                            "text": content if isinstance(content, str) else "",
                        }
                    ],
                }
            ],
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
        _ = (include, reasoning, instructions)
        raw_tools = list(tools) if tools is not None else None
        if not stream:
            return await self._create_non_stream(
                model=model,
                input_payload=input,
                tools=raw_tools,
                previous_response_id=previous_response_id,
                temperature=temperature,
                max_output_tokens=max_output_tokens,
                text=text,
                tool_choice=tool_choice,
                parallel_tool_calls=parallel_tool_calls,
                metadata=metadata,
                extra_body=extra_body,
                continuation_state=continuation_state,
            )
        return self._stream_turn(
            model=model,
            input_payload=input,
            tools=raw_tools,
            previous_response_id=previous_response_id,
            temperature=temperature,
            max_output_tokens=max_output_tokens,
            text=text,
            tool_choice=tool_choice,
            parallel_tool_calls=parallel_tool_calls,
            max_tool_calls=max_tool_calls,
            metadata=metadata,
            extra_body=extra_body,
            continuation_state=continuation_state,
        )

    async def _stream_turn(
        self,
        *,
        model: str,
        input_payload: Any,
        tools: list[dict[str, Any]] | None,
        previous_response_id: str | None,
        temperature: float | None,
        max_output_tokens: int | None,
        text: Mapping[str, Any] | None,
        tool_choice: Any | None,
        parallel_tool_calls: bool | None,
        max_tool_calls: int | None,
        metadata: Mapping[str, Any] | None,
        extra_body: Mapping[str, Any] | None,
        continuation_state: Mapping[str, Any] | None,
    ) -> AsyncGenerator[ResponseStreamEvent, None]:
        state = self._state_for_turn(
            input_payload=input_payload,
            previous_response_id=previous_response_id,
            continuation_state=continuation_state,
        )
        body = self._request_body(
            model=model,
            messages=state.messages,
            tools=tools,
            stream=True,
            temperature=temperature,
            max_output_tokens=max_output_tokens,
            text=text,
            tool_choice=tool_choice,
            parallel_tool_calls=parallel_tool_calls,
            metadata=metadata,
            extra_body=extra_body,
        )
        response_id = str(uuid.uuid4())
        provider_request_id = f"qwen:{response_id}"
        provider_occurred_at = datetime.now(timezone.utc)
        started_at = time.perf_counter()
        thinking = _thinking_enabled(extra_body)
        assistant_content = ""
        assistant_reasoning = ""
        assistant_reasoning_field: str | None = None
        reasoning_started = False
        tool_buffers = StreamingToolCallBuffers()
        allowed_tool_names = frozenset(
            name
            for tool in tools or ()
            if isinstance((name := tool.get("name")), str) and name
        )
        content_decoder = _QwenToolContentDecoder(allowed_tool_names)
        reasoning_decoder = _QwenToolContentDecoder(allowed_tool_names)
        tool_call_ledger = _QwenStreamingToolCallLedger(
            response_id=response_id,
            max_tool_calls=max_tool_calls,
        )
        recovered_tool_call_count = 0
        usage = {
            "input_tokens": 0,
            "cached_input_tokens": 0,
            "output_tokens": 0,
            "reasoning_tokens": 0,
        }
        usage_reported = False
        active_context_tokens: int | None = None
        finish_reason: str | None = None
        logger.info(
            "qwen_stream_start",
            model=model,
            messages_len=len(state.messages),
            has_tools=bool(tools),
            thinking=thinking,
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
                error_body = await response.aread()
                raise RuntimeError(
                    f"Qwen API error {response.status_code}: "
                    f"{error_body.decode(errors='replace')[:500]}"
                )
            provider_byte_observed = False
            async for raw_payload in _iter_sse_payloads(response):
                if not provider_byte_observed:
                    provider_byte_observed = True
                    if run_id is not None:
                        run_latency_registry.mark(
                            run_id,
                            "first_provider_byte",
                            attributes={"provider": "qwen", "model": model},
                        )
                if raw_payload == "[DONE]":
                    continue
                try:
                    payload = json.loads(raw_payload)
                except json.JSONDecodeError:
                    logger.warning(
                        "qwen_invalid_sse_chunk",
                        preview=raw_payload[:200],
                    )
                    continue
                if not isinstance(payload, Mapping):
                    continue
                native_request_id = payload.get("id")
                if isinstance(native_request_id, str) and native_request_id:
                    provider_request_id = native_request_id
                provider_occurred_at = _provider_occurred_at(
                    payload,
                    fallback=provider_occurred_at,
                )
                finish_reason = _finish_reason(payload) or finish_reason
                raw_usage = payload.get("usage")
                if isinstance(raw_usage, Mapping):
                    usage.update(normalized_usage_dict(raw_usage))
                    usage_reported = True
                    active_context_tokens = reported_active_context_tokens(raw_usage)

                reasoning_text, reasoning_field = _reasoning_delta(payload)
                if reasoning_text:
                    assistant_reasoning_field = (
                        assistant_reasoning_field or reasoning_field
                    )
                    reasoning_chunks, recovered = reasoning_decoder.feed(
                        reasoning_text
                    )
                    for reasoning_chunk in reasoning_chunks:
                        if thinking:
                            assistant_reasoning += reasoning_chunk
                            if not reasoning_started:
                                reasoning_started = True
                                yield ResponseReasoningUpdate(reasoning_tokens=0)
                            yield ResponseReasoningDelta(text=reasoning_chunk)
                        else:
                            # Some vLLM Qwen3.6 builds incorrectly route
                            # direct-mode final text through ``delta.reasoning``.
                            assistant_content += reasoning_chunk
                            yield ResponseTextDelta(text=reasoning_chunk)
                    accepted_recovered = tool_call_ledger.accept_recovered(recovered)
                    recovered_tool_call_count += len(accepted_recovered)
                    for call in accepted_recovered:
                        finish_reason = "tool_calls"
                        yield _qwen_tool_call_event(response_id, call)

                choices = payload.get("choices")
                if not isinstance(choices, list):
                    continue
                for choice in choices:
                    if not isinstance(choice, Mapping):
                        continue
                    delta = choice.get("delta")
                    if not isinstance(delta, Mapping):
                        continue
                    content = delta.get("content")
                    if isinstance(content, str) and content:
                        content_chunks, recovered = content_decoder.feed(content)
                        for content_chunk in content_chunks:
                            assistant_content += content_chunk
                            yield ResponseTextDelta(text=content_chunk)
                        accepted_recovered = tool_call_ledger.accept_recovered(
                            recovered
                        )
                        recovered_tool_call_count += len(accepted_recovered)
                        for call in accepted_recovered:
                            finish_reason = "tool_calls"
                            yield _qwen_tool_call_event(response_id, call)
                    raw_tool_calls = delta.get("tool_calls")
                    if isinstance(raw_tool_calls, list):
                        for raw_tool_call in raw_tool_calls:
                            if isinstance(raw_tool_call, Mapping):
                                tool_buffers.apply_delta(raw_tool_call)
                        completed_native = tool_buffers.pop_completed(
                            allowed_tool_names=allowed_tool_names,
                        )
                        for call in tool_call_ledger.accept_native(completed_native):
                            yield _qwen_tool_call_event(response_id, call)

        final_reasoning_chunks, recovered = reasoning_decoder.feed("", eof=True)
        for reasoning_chunk in final_reasoning_chunks:
            if thinking:
                assistant_reasoning += reasoning_chunk
                if not reasoning_started:
                    reasoning_started = True
                    yield ResponseReasoningUpdate(reasoning_tokens=0)
                yield ResponseReasoningDelta(text=reasoning_chunk)
            else:
                assistant_content += reasoning_chunk
                yield ResponseTextDelta(text=reasoning_chunk)
        accepted_recovered = tool_call_ledger.accept_recovered(recovered)
        recovered_tool_call_count += len(accepted_recovered)
        for call in accepted_recovered:
            finish_reason = "tool_calls"
            yield _qwen_tool_call_event(response_id, call)
        final_content_chunks, recovered = content_decoder.feed("", eof=True)
        for content_chunk in final_content_chunks:
            assistant_content += content_chunk
            yield ResponseTextDelta(text=content_chunk)
        accepted_recovered = tool_call_ledger.accept_recovered(recovered)
        recovered_tool_call_count += len(accepted_recovered)
        for call in accepted_recovered:
            finish_reason = "tool_calls"
            yield _qwen_tool_call_event(response_id, call)

        if recovered_tool_call_count:
            logger.warning(
                "qwen_raw_tool_calls_recovered",
                response_id=response_id,
                count=recovered_tool_call_count,
                sources={
                    "content": content_decoder.saw_candidate,
                    "reasoning": reasoning_decoder.saw_candidate,
                },
            )
        for decoder_name, decoder in (
            ("content", content_decoder),
            ("reasoning", reasoning_decoder),
        ):
            if decoder.rejected_candidate:
                logger.warning(
                    "qwen_raw_tool_call_rejected",
                    response_id=response_id,
                    source=decoder_name,
                )

        completed_native = tool_buffers.pop_completed(
            allowed_tool_names=allowed_tool_names,
        )
        for call in tool_call_ledger.accept_native(completed_native):
            yield _qwen_tool_call_event(response_id, call)
        if tool_call_ledger.emitted:
            finish_reason = "tool_calls"
        if reasoning_started and usage["reasoning_tokens"] > 0:
            yield ResponseReasoningUpdate(reasoning_tokens=usage["reasoning_tokens"])

        assistant_message: dict[str, Any] = {
            "role": "assistant",
            "content": assistant_content or "",
        }
        if assistant_reasoning:
            assistant_message[
                assistant_reasoning_field or "reasoning"
            ] = assistant_reasoning
        assistant_tool_calls = tool_call_ledger.assistant_tool_calls_openai()
        if assistant_tool_calls:
            assistant_message["tool_calls"] = assistant_tool_calls
        if not assistant_content.strip() and not assistant_tool_calls:
            logger.warning(
                "qwen_stream_empty_completion",
                response_id=response_id,
                finish_reason=finish_reason,
                allowed_tool_count=len(allowed_tool_names),
                emitted_tool_call_count=len(tool_call_ledger.emitted),
                assistant_content_chars=len(assistant_content),
                assistant_reasoning_chars=len(assistant_reasoning),
                content_tool_candidate=content_decoder.saw_candidate,
                content_tool_candidate_rejected=content_decoder.rejected_candidate,
                reasoning_tool_candidate=reasoning_decoder.saw_candidate,
                reasoning_tool_candidate_rejected=(
                    reasoning_decoder.rejected_candidate
                ),
                usage=usage,
            )
            raise _QwenRetryableProtocolError(
                "Qwen stream ended without final content or a valid tool call"
            )
        state.messages.append(assistant_message)

        await self._record_usage(
            model=model,
            usage=usage,
            metadata=metadata,
            started_at=started_at,
            extra_body=extra_body,
            provider_request_id=provider_request_id,
            provider_occurred_at=provider_occurred_at,
        )
        self._commit_conversation(
            response_id=response_id,
            state=state,
            previous_response_id=previous_response_id,
        )
        logger.info(
            "qwen_stream_end",
            response_id=response_id,
            provider_request_id=provider_request_id,
            tool_calls=len(assistant_tool_calls),
            usage=usage,
        )
        yield ResponseCompleted(
            response_id=response_id,
            usage=usage,
            sources=[],
            usage_reported=usage_reported,
            active_context_tokens=active_context_tokens,
            continuation_state=state.to_continuation_state(),
            finish_reason=finish_reason,
        )

    async def close(self) -> None:
        self._conversations.clear()
        if self._http is not None and not self._http.is_closed:
            await self._http.aclose()
            self._http = None


__all__ = ["QwenResponsesClient"]
