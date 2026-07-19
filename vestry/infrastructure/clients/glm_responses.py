"""
GLM/ZhipuAI Responses-compatible client for Vestry's LangGraph runtime.

GLM exposes an OpenAI-compatible ``/chat/completions`` API, while Vestry's
orchestrator consumes a small Responses-like duck type. This module owns that
translation end-to-end: message replay, streaming deltas, tool calls, tool
outputs, reasoning text, usage, and non-streaming structured output.
"""

from __future__ import annotations

import copy
import json
import time
import uuid
from collections.abc import AsyncGenerator, Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

import httpx

from vestry.config import settings
from vestry.infrastructure.ai_usage import normalized_usage_dict, record_ai_usage
from vestry.infrastructure.clients.response_turn_adapter import (
    responses_input_to_openai_chat,
)
from vestry.infrastructure.clients.responses_types import (
    AssistantMessagePhase,
    ResponseAssistantMessageDelta,
    ResponseAssistantMessageDone,
    ResponseAssistantMessageStart,
    ResponseCompleted,
    ResponseReasoningUpdate,
    ResponseStreamEvent,
    ResponseTextDelta,
    ResponseToolCall,
)
from vestry.logging import get_logger
from vestry.runtime.provider_credentials import resolve_provider_api_key

logger = get_logger(__name__)
_GLM_MAX_TOKENS = 100_000
_CONTINUATION_SCHEMA_VERSION = 1
_CONTINUATION_PROVIDER = "glm"
_GLM_REASONING_EFFORTS = {
    "max",
    "xhigh",
    "high",
    "medium",
    "low",
    "minimal",
    "none",
}


def _supports_reasoning_effort(model: str) -> bool:
    """Z.AI docs: ``reasoning_effort`` is only supported by GLM-5.2 and above."""
    return model.strip().lower().startswith("glm-5.2")


def _reasoning_effort(extra_body: Mapping[str, Any] | None) -> str | None:
    """Effort sent on the wire; only meaningful when thinking is enabled."""
    options = _provider_options(extra_body)
    if options.get("thinking") is not True:
        return None
    raw = options.get("reasoning_effort")
    if isinstance(raw, str):
        normalized = raw.strip().lower()
        if normalized in _GLM_REASONING_EFFORTS:
            return normalized
    # ``high`` is the interactive default.  Callers can still opt into
    # ``max`` explicitly for unusually hard analysis, while routine agent
    # tool turns avoid paying the maximum reasoning latency by accident.
    return "high"


def _usage_reasoning_effort(
    model: str,
    extra_body: Mapping[str, Any] | None,
) -> str | None:
    """Effort label persisted on usage rows (``none`` / ladder values)."""
    options = _provider_options(extra_body)
    if not options:
        return None
    if options.get("thinking") is False:
        return "none"
    if options.get("thinking") is not True:
        return None
    if _supports_reasoning_effort(model):
        return _reasoning_effort(extra_body)
    return None


@dataclass
class _GLMConversationState:
    messages: list[dict[str, Any]]

    def to_continuation_state(self) -> dict[str, Any]:
        return {
            "schema_version": _CONTINUATION_SCHEMA_VERSION,
            "provider": _CONTINUATION_PROVIDER,
            # Z.AI requires preserved-thinking blocks to be returned complete,
            # unmodified, and in order for interleaved tool use. This envelope
            # is stored only in the private continuation table; reasoning is
            # never projected into public runtime events or chat history.
            "messages": copy.deepcopy(self.messages),
        }

    @classmethod
    def from_continuation_state(cls, raw: dict[str, Any]) -> _GLMConversationState:
        if raw.get("schema_version") != _CONTINUATION_SCHEMA_VERSION:
            raise ValueError("Unsupported GLM continuation schema version")
        if raw.get("provider") != _CONTINUATION_PROVIDER:
            raise ValueError("Continuation state belongs to a different provider")
        messages = raw.get("messages")
        if not isinstance(messages, list) or not all(
            isinstance(message, dict) for message in messages
        ):
            raise ValueError("GLM continuation state is missing messages")
        return cls(messages=copy.deepcopy(messages))


@dataclass
class _ToolAccum:
    call_id: str = ""
    name: str = ""
    arguments: str = ""
    emitted: bool = False


@dataclass
class _ToolBuffers:
    by_index: dict[int, _ToolAccum] = field(default_factory=dict)

    def apply_delta(self, raw_tc: Mapping[str, Any]) -> None:
        raw_idx = raw_tc.get("index")
        idx = raw_idx if isinstance(raw_idx, int) else 0
        buf = self.by_index.setdefault(idx, _ToolAccum())

        call_id = raw_tc.get("id")
        if isinstance(call_id, str) and call_id:
            buf.call_id = call_id

        fn = raw_tc.get("function")
        if not isinstance(fn, Mapping):
            return
        name = fn.get("name")
        if isinstance(name, str) and name:
            buf.name = name
        args = fn.get("arguments")
        if isinstance(args, str) and args:
            buf.arguments += args

    def pop_completed(
        self, *, max_tool_calls: int | None = None
    ) -> list[tuple[str, str, str]]:
        out: list[tuple[str, str, str]] = []
        for idx in sorted(self.by_index.keys()):
            if max_tool_calls is not None and len(out) >= max_tool_calls:
                break
            buf = self.by_index[idx]
            if buf.emitted or not buf.call_id or not buf.name:
                continue
            if not buf.arguments.strip():
                continue
            try:
                parsed = json.loads(buf.arguments)
            except json.JSONDecodeError:
                continue
            if not isinstance(parsed, dict):
                continue
            buf.emitted = True
            out.append((buf.call_id, buf.name, buf.arguments or "{}"))
        return out

    def assistant_tool_calls_openai(self) -> list[dict[str, Any]]:
        calls: list[dict[str, Any]] = []
        for idx in sorted(self.by_index.keys()):
            buf = self.by_index[idx]
            if not buf.call_id or not buf.name:
                continue
            try:
                json.loads(buf.arguments or "{}")
            except json.JSONDecodeError:
                continue
            calls.append(
                {
                    "id": buf.call_id,
                    "type": "function",
                    "function": {
                        "name": buf.name,
                        "arguments": buf.arguments or "{}",
                    },
                }
            )
        return calls


def _coerce_usage(raw: object | None) -> dict[str, int]:
    return normalized_usage_dict(raw)


def _normalize_base_url(base_url: str) -> str:
    return base_url.rstrip("/")


def _provider_options(extra_body: Mapping[str, Any] | None) -> Mapping[str, Any]:
    if not isinstance(extra_body, Mapping):
        return {}
    raw = extra_body.get("provider_options")
    return raw if isinstance(raw, Mapping) else {}


def _native_assistant_phase(
    data: Mapping[str, Any],
) -> AssistantMessagePhase | None:
    """Read phase only from a delta that also carries visible assistant text."""
    choices = data.get("choices")
    if not isinstance(choices, list):
        return None
    for choice in choices:
        if not isinstance(choice, Mapping):
            continue
        delta = choice.get("delta")
        if not isinstance(delta, Mapping):
            continue
        content = delta.get("content")
        if not isinstance(content, str) or not content:
            continue
        phase = delta.get("phase") or choice.get("phase")
        if phase in {"commentary", "final_answer"}:
            return phase
    return None


def _private_reasoning_text(data: Mapping[str, Any]) -> str:
    """Collect provider-required reasoning without projecting it to runtime."""
    parts: list[str] = []
    choices = data.get("choices")
    if not isinstance(choices, list):
        return ""
    for choice in choices:
        if not isinstance(choice, Mapping):
            continue
        delta = choice.get("delta")
        if not isinstance(delta, Mapping):
            continue
        reasoning_text = delta.get("reasoning_content") or delta.get("reasoning")
        if isinstance(reasoning_text, str) and reasoning_text:
            parts.append(reasoning_text)
    return "".join(parts)


def _typed_assistant_turn_events(
    *,
    response_id: str,
    buffered_events: list[
        tuple[ResponseStreamEvent, AssistantMessagePhase | None]
    ],
) -> list[ResponseStreamEvent]:
    """Apply GLM's no-native-phase fallback strictly inside this adapter.

    Visible text in a client-tool turn is commentary; text in a tool-free turn
    is the final answer. Native phase metadata wins when present. Reasoning
    deltas are never accepted by this buffer and remain reasoning-only events.
    """
    native_phase = next(
        (
            phase
            for event, phase in buffered_events
            if isinstance(event, ResponseTextDelta) and phase is not None
        ),
        None,
    )
    fallback_phase: AssistantMessagePhase = (
        "commentary"
        if any(isinstance(event, ResponseToolCall) for event, _ in buffered_events)
        else "final_answer"
    )
    phase = native_phase or fallback_phase
    assistant_item_id = f"glm_message_{response_id}_0"
    assistant_output_index: int | None = None
    assistant_text_parts: list[str] = []
    next_output_index = 0
    results: list[ResponseStreamEvent] = []

    for event, _ in buffered_events:
        if isinstance(event, ResponseTextDelta):
            if assistant_output_index is None:
                assistant_output_index = next_output_index
                next_output_index += 1
                results.append(
                    ResponseAssistantMessageStart(
                        item_id=assistant_item_id,
                        phase=phase,
                        output_index=assistant_output_index,
                    )
                )
            assistant_text_parts.append(event.text)
            results.append(
                ResponseAssistantMessageDelta(
                    item_id=assistant_item_id,
                    phase=phase,
                    text=event.text,
                    output_index=assistant_output_index,
                )
            )
            continue

        if isinstance(event, ResponseToolCall):
            output_index = next_output_index
            next_output_index += 1
            results.append(
                ResponseToolCall(
                    call_id=event.call_id,
                    tool_name=event.tool_name,
                    arguments=event.arguments,
                    item_id=(event.item_id or f"glm_tool_{response_id}_{output_index}"),
                    output_index=output_index,
                )
            )

    if assistant_output_index is not None:
        results.append(
            ResponseAssistantMessageDone(
                item_id=assistant_item_id,
                phase=phase,
                text="".join(assistant_text_parts),
                output_index=assistant_output_index,
            )
        )
    return results


class GLMResponsesClient:
    def __init__(
        self,
        *,
        api_key: str | None = None,
        base_url: str | None = None,
        timeout: int = 300,
    ) -> None:
        self._explicit_api_key = api_key
        self._base_url = _normalize_base_url(base_url or settings.glm_base_url)
        self._timeout = timeout
        self._http: httpx.AsyncClient | None = None
        self._conversations: dict[str, _GLMConversationState] = {}

    @property
    def enabled(self) -> bool:
        return bool(self._api_key())

    def _api_key(self) -> str | None:
        return resolve_provider_api_key(
            "glm",
            explicit=self._explicit_api_key,
            deployment_fallback=settings.glm_api_key,
        )

    def _require_enabled(self) -> None:
        if not self.enabled:
            raise RuntimeError(
                "GLM API not configured. Set GLM_API_KEY, ZAI_API_KEY, or "
                "ZHIPU_API_KEY in config/.env.local"
            )

    def _get_http(self) -> httpx.AsyncClient:
        if self._http is None or self._http.is_closed:
            self._http = httpx.AsyncClient(
                timeout=httpx.Timeout(self._timeout, connect=30),
            )
        return self._http

    def _url(self) -> str:
        return f"{self._base_url}/chat/completions"

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self._api_key() or ''}",
            "Content-Type": "application/json",
        }

    @staticmethod
    def _messages_to_openai(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return responses_input_to_openai_chat(messages)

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
    def _tool_outputs_to_openai(outputs: list[dict[str, Any]]) -> list[dict[str, Any]]:
        messages: list[dict[str, Any]] = []
        for item in outputs:
            call_id = item.get("call_id")
            if not isinstance(call_id, str) or not call_id:
                continue
            raw = item.get("output", "")
            content = (
                raw if isinstance(raw, str) else json.dumps(raw, ensure_ascii=False)
            )
            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": call_id,
                    "content": content,
                }
            )
        return messages

    @staticmethod
    def _response_format(text: dict[str, Any] | None) -> dict[str, Any] | None:
        if not isinstance(text, dict):
            return None
        fmt = text.get("format")
        if not isinstance(fmt, Mapping):
            return None
        fmt_type = fmt.get("type")
        if fmt_type in {"json_schema", "json_object"}:
            return {"type": "json_object"}
        return None

    @staticmethod
    def _thinking_config(extra_body: Mapping[str, Any] | None) -> dict[str, str | bool]:
        options = _provider_options(extra_body)
        enabled = options.get("thinking") is True
        thinking: dict[str, str | bool] = {
            "type": "enabled" if enabled else "disabled"
        }
        raw_clear = options.get("clear_thinking")
        if isinstance(raw_clear, bool):
            thinking["clear_thinking"] = raw_clear
        elif enabled:
            # Agent/tool turns use Z.AI's preserved-thinking contract. Keeping
            # this false is required for complete interleaved tool behaviour;
            # the reasoning payload remains private provider continuation state.
            thinking["clear_thinking"] = False
        return thinking

    @staticmethod
    def _provider_float_option(
        extra_body: Mapping[str, Any] | None,
        key: str,
    ) -> float | None:
        value = _provider_options(extra_body).get(key)
        if isinstance(value, bool):
            return None
        if isinstance(value, int | float):
            return float(value)
        return None

    def _initial_state(self, input_payload: Any) -> _GLMConversationState:
        if not isinstance(input_payload, list):
            raise TypeError("GLM expected list input on first turn")
        return _GLMConversationState(messages=self._messages_to_openai(input_payload))

    def _state_for_turn(
        self,
        *,
        input_payload: Any,
        previous_response_id: str | None,
        continuation_state: dict[str, Any] | None = None,
    ) -> _GLMConversationState:
        if continuation_state is not None:
            state = _GLMConversationState.from_continuation_state(
                continuation_state
            )
            if isinstance(input_payload, list):
                state.messages.extend(self._tool_outputs_to_openai(input_payload))
            return state
        if previous_response_id and previous_response_id in self._conversations:
            state = self._conversations.pop(previous_response_id)
            if isinstance(input_payload, list):
                state.messages.extend(self._tool_outputs_to_openai(input_payload))
            return state
        if previous_response_id is not None:
            raise RuntimeError(
                "GLM continuation state is unavailable for the prior response"
            )
        return self._initial_state(input_payload)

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
        started_at = time.perf_counter()
        if not stream:
            response = await self._create_non_stream(
                model=model,
                input_payload=input,
                tools=raw_tools,
                previous_response_id=previous_response_id,
                temperature=temperature,
                max_output_tokens=max_output_tokens,
                text=text,
                tool_choice=tool_choice,
                parallel_tool_calls=parallel_tool_calls,
                extra_body=extra_body,
            )
            await record_ai_usage(
                provider="glm",
                model=model,
                usage=response.get("usage_metadata") or response.get("usage"),
                metadata=metadata,
                duration_ms=int((time.perf_counter() - started_at) * 1000),
                reasoning_effort=_usage_reasoning_effort(model, extra_body),
            )
            return response
        return self._stream_turn(
            model=model,
            input_payload=input,
            tools=raw_tools,
            previous_response_id=previous_response_id,
            temperature=temperature,
            max_output_tokens=max_output_tokens,
            tool_choice=tool_choice,
            parallel_tool_calls=parallel_tool_calls,
            max_tool_calls=max_tool_calls,
            extra_body=extra_body,
            continuation_state=continuation_state,
            metadata=metadata,
            started_at=started_at,
        )

    def _request_body(
        self,
        *,
        model: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None,
        stream: bool,
        temperature: float | None,
        max_output_tokens: int | None,
        text: dict[str, Any] | None,
        tool_choice: Any | None,
        parallel_tool_calls: bool | None,
        extra_body: Mapping[str, Any] | None,
    ) -> dict[str, Any]:
        openai_tools = self._tools_to_openai(tools)
        body: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "stream": stream,
            "thinking": self._thinking_config(extra_body),
        }
        _ = max_output_tokens
        if _supports_reasoning_effort(model):
            reasoning_effort = _reasoning_effort(extra_body)
            if reasoning_effort is not None:
                body["reasoning_effort"] = reasoning_effort
        if openai_tools:
            body["tools"] = openai_tools
            if stream:
                body["tool_stream"] = True
        if temperature is not None:
            body["temperature"] = temperature
        top_p = self._provider_float_option(extra_body, "top_p")
        if top_p is not None:
            body["top_p"] = top_p
        body["max_tokens"] = _GLM_MAX_TOKENS
        if tool_choice is not None:
            body["tool_choice"] = tool_choice
        if parallel_tool_calls is not None:
            body["parallel_tool_calls"] = parallel_tool_calls
        response_format = self._response_format(text)
        if response_format is not None:
            body["response_format"] = response_format
        if stream:
            body["stream_options"] = {"include_usage": True}
        return body

    async def _create_non_stream(
        self,
        *,
        model: str,
        input_payload: Any,
        tools: list[dict[str, Any]] | None,
        previous_response_id: str | None,
        temperature: float | None,
        max_output_tokens: int | None,
        text: dict[str, Any] | None,
        tool_choice: Any | None,
        parallel_tool_calls: bool | None,
        extra_body: Mapping[str, Any] | None,
    ) -> dict[str, Any]:
        state = self._state_for_turn(
            input_payload=input_payload,
            previous_response_id=previous_response_id,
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
            extra_body=extra_body,
        )
        response = await self._get_http().post(
            self._url(),
            content=json.dumps(body, ensure_ascii=False),
            headers=self._headers(),
        )
        response.raise_for_status()
        payload = response.json()
        message = self._message_from_completion(payload)
        state.messages.append(message)
        self._conversations[str(uuid.uuid4())] = state
        return self._responses_shape_from_completion(payload)

    @staticmethod
    def _message_from_completion(payload: Mapping[str, Any]) -> dict[str, Any]:
        choices = payload.get("choices")
        if not isinstance(choices, list) or not choices:
            return {"role": "assistant", "content": ""}
        first = choices[0]
        if not isinstance(first, Mapping):
            return {"role": "assistant", "content": ""}
        raw_message = first.get("message")
        if not isinstance(raw_message, Mapping):
            return {"role": "assistant", "content": ""}
        message: dict[str, Any] = {
            "role": "assistant",
            "content": raw_message.get("content") or "",
        }
        reasoning_content = raw_message.get("reasoning_content")
        if isinstance(reasoning_content, str):
            message["reasoning_content"] = reasoning_content
        tool_calls = raw_message.get("tool_calls")
        if isinstance(tool_calls, list) and tool_calls:
            message["tool_calls"] = tool_calls
            if not message["content"]:
                message["content"] = None
        return message

    @staticmethod
    def _responses_shape_from_completion(payload: Mapping[str, Any]) -> dict[str, Any]:
        message = GLMResponsesClient._message_from_completion(payload)
        text = message.get("content")
        return {
            "output": [
                {
                    "type": "message",
                    "content": [
                        {
                            "type": "output_text",
                            "text": text if isinstance(text, str) else "",
                        }
                    ],
                }
            ],
            "usage": _coerce_usage(payload.get("usage")),
            "usage_metadata": payload.get("usage") or {},
        }

    async def _stream_turn(
        self,
        *,
        model: str,
        input_payload: Any,
        tools: list[dict[str, Any]] | None,
        previous_response_id: str | None,
        temperature: float | None,
        max_output_tokens: int | None,
        tool_choice: Any | None,
        parallel_tool_calls: bool | None,
        max_tool_calls: int | None,
        extra_body: Mapping[str, Any] | None,
        continuation_state: dict[str, Any] | None,
        metadata: dict[str, str] | None,
        started_at: float,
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
            text=None,
            tool_choice=tool_choice,
            parallel_tool_calls=parallel_tool_calls,
            extra_body=extra_body,
        )

        logger.info(
            "glm_stream_start",
            model=model,
            url=self._url(),
            messages_len=len(state.messages),
            has_tools=bool(tools),
        )

        response_id = str(uuid.uuid4())
        assistant_content = ""
        assistant_reasoning_content = ""
        reasoning_started = False
        tool_buffers = _ToolBuffers()
        usage = {
            "input_tokens": 0,
            "cached_input_tokens": 0,
            "output_tokens": 0,
            "reasoning_tokens": 0,
        }
        buffered_output_events: list[
            tuple[ResponseStreamEvent, AssistantMessagePhase | None]
        ] = []

        async with self._get_http().stream(
            "POST",
            self._url(),
            content=json.dumps(body, ensure_ascii=False),
            headers=self._headers(),
        ) as resp:
            if resp.status_code != 200:
                error_body = b""
                async for chunk in resp.aiter_bytes():
                    error_body += chunk
                raise RuntimeError(
                    f"GLM API error {resp.status_code}: "
                    f"{error_body.decode(errors='replace')[:500]}"
                )

            buffer = ""
            async for chunk in resp.aiter_text():
                buffer += chunk
                while "\n" in buffer:
                    line, buffer = buffer.split("\n", 1)
                    line = line.strip()
                    if not line or line.startswith(":"):
                        continue
                    if not line.startswith("data: "):
                        continue
                    payload = line[6:]
                    if payload == "[DONE]":
                        continue
                    try:
                        data = json.loads(payload)
                    except json.JSONDecodeError:
                        logger.warning("glm_invalid_sse_chunk", preview=payload[:200])
                        continue

                    private_reasoning = _private_reasoning_text(data)
                    if private_reasoning:
                        assistant_reasoning_content += private_reasoning
                        if not reasoning_started:
                            yield ResponseReasoningUpdate(reasoning_tokens=0)
                            reasoning_started = True

                    native_phase = _native_assistant_phase(data)
                    for event in self._process_stream_payload(
                        data,
                        tool_buffers=tool_buffers,
                        usage=usage,
                        max_tool_calls=max_tool_calls,
                    ):
                        if isinstance(event, ResponseTextDelta):
                            assistant_content += event.text
                        if isinstance(event, ResponseTextDelta | ResponseToolCall):
                            buffered_output_events.append((event, native_phase))
                        else:
                            yield event

        for call_id, name, arguments in tool_buffers.pop_completed(
            max_tool_calls=max_tool_calls
        ):
            buffered_output_events.append(
                (
                    ResponseToolCall(
                        call_id=call_id,
                        tool_name=name,
                        arguments=arguments,
                    ),
                    None,
                )
            )

        for event in _typed_assistant_turn_events(
            response_id=response_id,
            buffered_events=buffered_output_events,
        ):
            yield event

        assistant_tool_calls = tool_buffers.assistant_tool_calls_openai()
        assistant_msg: dict[str, Any] = {"role": "assistant"}
        assistant_msg["content"] = assistant_content if assistant_content else None
        if assistant_reasoning_content:
            assistant_msg["reasoning_content"] = assistant_reasoning_content
        if assistant_tool_calls:
            assistant_msg["tool_calls"] = assistant_tool_calls
        elif assistant_msg["content"] is None:
            assistant_msg["content"] = ""
        state.messages.append(assistant_msg)
        self._conversations[response_id] = state

        logger.info(
            "glm_stream_end",
            response_id=response_id,
            tool_calls=len(assistant_tool_calls),
            usage=usage,
        )
        await record_ai_usage(
            provider="glm",
            model=model,
            usage=usage,
            metadata=metadata,
            duration_ms=int((time.perf_counter() - started_at) * 1000),
            reasoning_effort=_usage_reasoning_effort(model, extra_body),
        )
        yield ResponseCompleted(
            response_id=response_id,
            usage=usage,
            sources=[],
            continuation_state=state.to_continuation_state(),
        )

    @staticmethod
    def _process_stream_payload(
        data: Mapping[str, Any],
        *,
        tool_buffers: _ToolBuffers,
        usage: dict[str, int],
        max_tool_calls: int | None,
    ) -> list[ResponseStreamEvent]:
        events: list[ResponseStreamEvent] = []
        raw_usage = data.get("usage")
        if raw_usage is not None:
            usage.update(_coerce_usage(raw_usage))

        choices = data.get("choices")
        if not isinstance(choices, list):
            return events
        for choice in choices:
            if not isinstance(choice, Mapping):
                continue
            delta = choice.get("delta")
            if not isinstance(delta, Mapping):
                continue

            content = delta.get("content")
            if isinstance(content, str) and content:
                events.append(ResponseTextDelta(text=content))

            raw_tool_calls = delta.get("tool_calls")
            if isinstance(raw_tool_calls, list):
                for raw_tool_call in raw_tool_calls:
                    if isinstance(raw_tool_call, Mapping):
                        tool_buffers.apply_delta(raw_tool_call)
                for call_id, name, arguments in tool_buffers.pop_completed(
                    max_tool_calls=max_tool_calls
                ):
                    events.append(
                        ResponseToolCall(
                            call_id=call_id,
                            tool_name=name,
                            arguments=arguments,
                        )
                    )
        return events

    async def close(self) -> None:
        self._conversations.clear()
        if self._http and not self._http.is_closed:
            await self._http.aclose()
            self._http = None


__all__ = ["GLMResponsesClient"]
