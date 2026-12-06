"""
GLM/ZhipuAI Responses-compatible client for the Vestry Loop runtime.

GLM exposes an OpenAI-compatible ``/chat/completions`` API, while Vestry's
orchestrator consumes a small Responses-like duck type. This module owns that
translation end-to-end: message replay, streaming deltas, tool calls, tool
outputs, reasoning text, usage, and non-streaming structured output.
"""

from __future__ import annotations

import asyncio
import copy
import json
import re
import time
import uuid
from collections.abc import AsyncGenerator, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

import httpx

from vestry.config import settings
from vestry.infrastructure.ai_usage import (
    normalized_usage_dict,
    record_ai_usage,
    reported_active_context_tokens,
    resolve_ai_usage_context,
)
from vestry.infrastructure.clients.inference_transport import (
    inference_http_client,
    inference_unavailable_error,
)
from vestry.infrastructure.clients.response_turn_adapter import (
    responses_input_to_openai_chat,
)
from vestry.infrastructure.clients.responses_types import (
    native_message_phase,
    AssistantMessagePhase,
    ResponseAssistantMessageDelta,
    ResponseAssistantMessageDone,
    ResponseAssistantMessageStart,
    ResponseCompleted,
    ResponseReasoningDelta,
    ResponseReasoningUpdate,
    ResponseStreamEvent,
    ResponseToolCall,
    ResponseWebSearchActivity,
    ResponseWebSearchSource,
    merge_web_search_source,
)
from vestry.infrastructure.clients.sse import iter_sse_data_payloads
from vestry.infrastructure.clients.streaming_tool_calls import (
    StreamingToolCallBuffers,
    ToolCallProtocolError,
    parse_openai_chat_tool_calls,
)
from vestry.infrastructure.credit_costs import (
    ProviderUsageAttempt,
    mark_provider_usage_attempt_uncertain,
    start_provider_usage_attempt,
)
from vestry.logging import get_logger
from vestry.runtime.provider_credentials import (
    MeteredProviderCredential,
    resolve_metered_provider_credential,
)
from vestry.runtime.provider_tool_projection import (
    ProviderToolPolicy,
    resolve_provider_tool_policy,
)
from vestry.runtime.run_latency import run_id_from_metadata, run_latency_registry

logger = get_logger(__name__)
_GLM_MAX_TOKENS = 100_000
_uncertain_attempt_tasks: set[asyncio.Task[None]] = set()


_CONTINUATION_SCHEMA_VERSION = 1
_CONTINUATION_PROVIDER = "glm"
_GLM_REASONING_EFFORT_ALIASES = {
    "none": "none",
    "minimal": "none",
    "low": "high",
    "medium": "high",
    "high": "high",
    "xhigh": "max",
    "max": "max",
}


class _GLMRetryableProtocolError(RuntimeError):
    """A structurally invalid terminal generation that is safe to retry."""

    retryable = True


class _GLMUsageMissingError(RuntimeError):
    """The provider completed generation without billable usage evidence."""

    retryable = False


def _supports_reasoning_effort(model: str) -> bool:
    """Z.AI docs: ``reasoning_effort`` is only supported by GLM-5.2 and above."""
    return model.strip().lower().startswith("glm-5.2")


def _reasoning_effort(extra_body: Mapping[str, Any] | None) -> str | None:
    """Effort sent on the wire; only meaningful when thinking is enabled."""
    options = _provider_options(extra_body)
    if options.get("thinking") is not True:
        return None
    raw = options.get("reasoning_effort")
    if raw is None:
        # Omit the field when the caller did not choose a profile. Z.AI's
        # documented GLM-5.2 default is ``max``; the transport must not invent a
        # different hidden default.
        return None
    if isinstance(raw, str):
        normalized = raw.strip().lower()
        if normalized in _GLM_REASONING_EFFORT_ALIASES:
            return _GLM_REASONING_EFFORT_ALIASES[normalized]
    raise ValueError(
        "GLM reasoning effort must be one of: "
        "none, minimal, low, medium, high, xhigh, max"
    )


def _usage_reasoning_effort(
    model: str,
    extra_body: Mapping[str, Any] | None,
) -> str | None:
    """Persist the effective none/high/max effort sent to GLM."""
    options = _provider_options(extra_body)
    if not options:
        return None
    if options.get("thinking") is False:
        return "none"
    if options.get("thinking") is not True:
        return None
    if _supports_reasoning_effort(model):
        return _reasoning_effort(extra_body) or "max"
    return None


@dataclass
class _GLMConversationState:
    messages: list[dict[str, Any]]

    def to_continuation_state(self) -> dict[str, Any]:
        return {
            "schema_version": _CONTINUATION_SCHEMA_VERSION,
            "provider": _CONTINUATION_PROVIDER,
            # Z.AI requires preserved-thinking blocks to be returned complete,
            # unmodified, and in order for interleaved tool use. This private
            # continuation copy is independent from the dedicated, replayable
            # Thinking event stream rendered by the client.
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
class _AttemptObservation:
    provider_request_id: str
    provider_occurred_at: datetime


def _coerce_usage(raw: object | None) -> dict[str, int]:
    return normalized_usage_dict(raw)


def _has_billable_usage(raw: object | None) -> bool:
    if not isinstance(raw, Mapping):
        return False
    for input_key, output_key in (
        ("prompt_tokens", "completion_tokens"),
        ("input_tokens", "output_tokens"),
    ):
        values = (raw.get(input_key), raw.get(output_key))
        if all(
            isinstance(value, int) and not isinstance(value, bool) and value >= 0
            for value in values
        ):
            return True
    return False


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
        phase = native_message_phase(delta.get("phase") or choice.get("phase"))
        if phase is not None:
            return phase
    return None


def _raw_reasoning_text(data: Mapping[str, Any]) -> str:
    """Read the provider reasoning block exactly as streamed."""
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


def _finish_reason(data: Mapping[str, Any]) -> str | None:
    choices = data.get("choices")
    if not isinstance(choices, list):
        return None
    for choice in choices:
        if not isinstance(choice, Mapping):
            continue
        raw = choice.get("finish_reason")
        if isinstance(raw, str) and raw.strip():
            return raw.strip()
    return None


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


def _observe_background_attempt_task(task: asyncio.Task[None]) -> None:
    _uncertain_attempt_tasks.discard(task)
    if task.cancelled():
        return
    error = task.exception()
    if error is not None:
        logger.error(
            "glm_attempt_uncertain_persist_failed",
            error=str(error),
        )


async def _preserve_uncertain_attempt(
    attempt: ProviderUsageAttempt,
    error: BaseException,
    *,
    provider_request_id: str | None = None,
    provider_occurred_at: datetime | None = None,
) -> None:
    """Never let task cancellation erase the durable pre-call attempt."""

    kwargs = {
        "error_code": type(error).__name__,
        "error_message": str(error) or type(error).__name__,
        "provider_request_id": provider_request_id,
        "provider_occurred_at": provider_occurred_at,
    }
    if isinstance(error, asyncio.CancelledError):
        task = asyncio.create_task(
            mark_provider_usage_attempt_uncertain(attempt, **kwargs)
        )
        _uncertain_attempt_tasks.add(task)
        task.add_done_callback(_observe_background_attempt_task)
        return
    await mark_provider_usage_attempt_uncertain(attempt, **kwargs)


def _decode_glm_stream_payload(payload: str) -> Mapping[str, Any] | None:
    if payload == "[DONE]":
        return None
    try:
        data = json.loads(payload)
    except json.JSONDecodeError as exc:
        raise _GLMRetryableProtocolError(
            "GLM emitted invalid Chat Completions SSE JSON"
        ) from exc
    if not isinstance(data, Mapping):
        raise _GLMRetryableProtocolError(
            "GLM emitted a non-object Chat Completions SSE event"
        )
    return data


async def _iter_glm_stream_payloads(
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
                    attributes={"provider": "glm", "model": model},
                )
        decoded = _decode_glm_stream_payload(payload)
        if decoded is not None:
            yield decoded


def _observe_glm_stream_payload(
    data: Mapping[str, Any],
    observation: _AttemptObservation,
) -> None:
    request_id = data.get("id")
    if isinstance(request_id, str) and request_id.strip():
        observation.provider_request_id = request_id.strip()
    observation.provider_occurred_at = _provider_occurred_at(
        data,
        fallback=observation.provider_occurred_at,
    )


def _empty_runtime_usage() -> dict[str, int]:
    return {
        "input_tokens": 0,
        "cached_input_tokens": 0,
        "output_tokens": 0,
        "reasoning_tokens": 0,
    }


@dataclass
class _GLMStreamAssembler:
    """Own GLM delta assembly, validation, and assistant replay state."""

    response_id: str
    tool_policy: ProviderToolPolicy
    search_sources: dict[str, ResponseWebSearchSource] = field(default_factory=dict)
    search_references: dict[str, set[str]] = field(default_factory=dict)
    assistant_content: str = ""
    assistant_reasoning_content: str = ""
    reasoning_started: bool = False
    tool_buffers: StreamingToolCallBuffers = field(
        default_factory=StreamingToolCallBuffers
    )
    usage: dict[str, int] = field(default_factory=_empty_runtime_usage)
    usage_reported: bool = False
    active_context_tokens: int | None = None
    assistant_message_phase: AssistantMessagePhase | None = None
    assistant_message_started: bool = False
    emitted_tool_call_count: int = 0
    finish_reason: str | None = None

    @property
    def assistant_item_id(self) -> str:
        return f"glm_message_{self.response_id}_0"

    def accept(self, data: Mapping[str, Any]) -> list[ResponseStreamEvent]:
        for result in data.get("web_search") or ():
            if isinstance(result, Mapping):
                merge_web_search_source(
                    self.search_sources,
                    url=result.get("link"),
                    title=result.get("title"),
                    snippet=result.get("content"),
                    source=result.get("media"), published_at=result.get("publish_date"),
                )
                ref, url = result.get("refer"), result.get("link")
                if isinstance(ref, str) and isinstance(url, str) and url in self.search_sources:
                    self.search_references.setdefault(ref, set()).add(url)
        self.finish_reason = _finish_reason(data) or self.finish_reason
        self._accept_usage(data.get("usage"))
        events = self._reasoning_events(data)
        native_phase = _native_assistant_phase(data)
        choices = data.get("choices")
        if not isinstance(choices, list):
            return events
        for choice in choices:
            events.extend(self._choice_events(choice, native_phase))
        return events

    def _accept_usage(self, raw_usage: object) -> None:
        if not _has_billable_usage(raw_usage):
            return
        self.usage_reported = True
        self.active_context_tokens = reported_active_context_tokens(raw_usage)
        self.usage.update(_coerce_usage(raw_usage))

    def _reasoning_events(
        self,
        data: Mapping[str, Any],
    ) -> list[ResponseStreamEvent]:
        raw_reasoning = _raw_reasoning_text(data)
        if not raw_reasoning:
            return []
        self.assistant_reasoning_content += raw_reasoning
        events: list[ResponseStreamEvent] = []
        if not self.reasoning_started:
            self.reasoning_started = True
            events.append(ResponseReasoningUpdate(reasoning_tokens=0))
        events.append(ResponseReasoningDelta(text=raw_reasoning))
        return events

    def _choice_events(
        self,
        choice: object,
        native_phase: AssistantMessagePhase | None,
    ) -> list[ResponseStreamEvent]:
        if not isinstance(choice, Mapping):
            return []
        delta = choice.get("delta")
        if not isinstance(delta, Mapping):
            return []
        events = self._content_events(delta.get("content"), native_phase)
        events.extend(self._tool_delta_events(delta.get("tool_calls")))
        return events

    def _content_events(
        self,
        content: object,
        native_phase: AssistantMessagePhase | None,
    ) -> list[ResponseStreamEvent]:
        if not isinstance(content, str) or not content:
            return []
        self.assistant_content += content
        if self.assistant_message_phase is None and native_phase is not None:
            self.assistant_message_phase = native_phase
        events: list[ResponseStreamEvent] = []
        if not self.assistant_message_started:
            self.assistant_message_started = True
            events.append(
                ResponseAssistantMessageStart(
                    item_id=self.assistant_item_id,
                    phase=self.assistant_message_phase,
                    output_index=0,
                )
            )
        events.append(
            ResponseAssistantMessageDelta(
                item_id=self.assistant_item_id,
                phase=self.assistant_message_phase,
                text=content,
                output_index=0,
            )
        )
        return events

    def _tool_delta_events(self, raw_tool_calls: object) -> list[ResponseStreamEvent]:
        self.tool_buffers.apply_deltas(raw_tool_calls)
        # Execution is terminal-gated, so keep the provider index as the sole
        # ordering source instead of emitting whichever parallel call happens
        # to finish assembling first.
        return []

    def _new_tool_events(self) -> list[ResponseStreamEvent]:
        calls = self.tool_buffers.pop_completed(
            allowed_tool_names=self.tool_policy.allowed_names,
        )
        events: list[ResponseStreamEvent] = []
        for call in calls:
            self.emitted_tool_call_count += 1
            events.append(
                ResponseToolCall(
                    call_id=call.call_id,
                    tool_name=call.name,
                    arguments=call.arguments,
                    item_id=f"glm_tool_{self.response_id}_{call.provider_index + 1}",
                    output_index=call.provider_index + 1,
                )
            )
        return events

    def finalize(self) -> tuple[list[ResponseStreamEvent], dict[str, Any]]:
        events = self._new_tool_events()
        protocol_error = self.tool_buffers.terminal_protocol_error(
            allowed_tool_names=self.tool_policy.allowed_names,
        )
        if protocol_error is not None:
            raise _GLMRetryableProtocolError(f"GLM {protocol_error}")
        if self.search_sources:
            events.append(
                ResponseWebSearchActivity(
                    item_id=f"glm_search_{self.response_id}",
                    status="completed",
                    sources=tuple(self.search_sources.values()),
                )
            )
        events.extend(self._assistant_done_events())
        events.extend(self._reasoning_done_events())
        tool_calls = self.tool_buffers.assistant_tool_calls_openai(
            emitted_only=True,
            allowed_tool_names=self.tool_policy.allowed_names,
        )
        self._validate_terminal_content(tool_calls)
        return events, self._assistant_message(tool_calls)

    def annotated_message(self) -> tuple[dict, ...]:
        annotations = []
        for match in re.finditer(r"\[(?:(?:来源|來源|source)\s*[:：]\s*)?(ref_\d+)\]", self.assistant_content, re.I):
            urls = self.search_references.get(match[1], ())
            if len(urls) == 1:
                annotations.append(dict(type="url_citation", url=next(iter(urls)),
                                        start_index=match.start(), end_index=match.end()))
        if not annotations:
            return ()
        return ({"type": "message", "role": "assistant", "id": self.assistant_item_id,
                 "content": [{"type": "output_text", "text": self.assistant_content,
                              "annotations": annotations}]},)

    def _assistant_done_events(self) -> list[ResponseStreamEvent]:
        if not self.assistant_message_started:
            return []
        return [
            ResponseAssistantMessageDone(
                item_id=self.assistant_item_id,
                phase=self.assistant_message_phase,
                text=self.assistant_content,
                output_index=0,
            )
        ]

    def _reasoning_done_events(self) -> list[ResponseStreamEvent]:
        reasoning_tokens = self.usage.get("reasoning_tokens", 0)
        if not self.reasoning_started or reasoning_tokens <= 0:
            return []
        return [ResponseReasoningUpdate(reasoning_tokens=reasoning_tokens)]

    def _validate_terminal_content(self, tool_calls: list[dict[str, Any]]) -> None:
        if self.tool_policy.requires_call and not tool_calls:
            raise _GLMRetryableProtocolError(
                "GLM returned final content when a tool call was required"
            )
        if not self.assistant_content.strip() and not tool_calls:
            raise _GLMRetryableProtocolError(
                "GLM returned a completion without final content or a valid tool call"
            )

    def _assistant_message(
        self,
        tool_calls: list[dict[str, Any]],
    ) -> dict[str, Any]:
        message: dict[str, Any] = {
            "role": "assistant",
            "content": self.assistant_content or None,
        }
        if self.assistant_reasoning_content:
            message["reasoning_content"] = self.assistant_reasoning_content
        if tool_calls:
            message["tool_calls"] = tool_calls
        elif message["content"] is None:
            message["content"] = ""
        return message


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

    @property
    def enabled(self) -> bool:
        return self._credential() is not None

    def _credential(self) -> MeteredProviderCredential | None:
        return resolve_metered_provider_credential(
            "glm",
            explicit=self._explicit_api_key,
            deployment_fallback=settings.glm_api_key,
            provider_account_id=settings.glm_provider_account_id,
        )

    def _api_key(self) -> str | None:
        credential = self._credential()
        return credential.api_key if credential is not None else None

    def _require_enabled(self) -> MeteredProviderCredential:
        credential = self._credential()
        if credential is None:
            raise inference_unavailable_error(
                RuntimeError(
                    "GLM API not configured. Set GLM_API_KEY, ZAI_API_KEY, or "
                    "ZHIPU_API_KEY in config/.env.local"
                )
            )
        return credential

    def _get_http(self) -> httpx.AsyncClient:
        if self._http is None or self._http.is_closed:
            self._http = inference_http_client(
                "glm",
                timeout=httpx.Timeout(self._timeout, connect=30),
            )
        return self._http

    async def prewarm_transport(self) -> None:
        """Open the reusable provider HTTP/TLS connection without a model call."""

        if not self.enabled:
            return
        response = await self._get_http().head(
            self._base_url,
            headers=self._headers(),
            timeout=httpx.Timeout(5.0, connect=5.0),
        )
        await response.aread()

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
    def _response_format(text: dict[str, Any] | None) -> dict[str, Any] | None:
        if not isinstance(text, dict):
            return None
        fmt = text.get("format")
        if not isinstance(fmt, Mapping):
            return None
        fmt_type = fmt.get("type")
        if fmt_type == "json_schema":
            return {
                "type": "json_schema",
                "json_schema": {
                    key: value for key, value in fmt.items() if key != "type"
                },
            }
        if fmt_type == "json_object":
            return {"type": "json_object"}
        return None

    @staticmethod
    def _thinking_config(extra_body: Mapping[str, Any] | None) -> dict[str, str | bool]:
        options = _provider_options(extra_body)
        enabled = options.get("thinking") is True
        thinking: dict[str, str | bool] = {"type": "enabled" if enabled else "disabled"}
        raw_clear = options.get("clear_thinking")
        if isinstance(raw_clear, bool):
            thinking["clear_thinking"] = raw_clear
        elif enabled:
            # Agent/tool turns use Z.AI's preserved-thinking contract. Keeping
            # this false is required for complete interleaved tool behaviour;
            # the provider continuation keeps an exact copy while the runtime
            # separately emits the dedicated raw-thinking event protocol.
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

    def _initial_state(
        self,
        input_payload: Any,
        *,
        instructions: str | None,
    ) -> _GLMConversationState:
        if not isinstance(input_payload, list):
            raise TypeError("GLM expected list input on first turn")
        messages = self._messages_to_openai(input_payload)
        if instructions is not None:
            messages.insert(0, {"role": "system", "content": instructions})
        return _GLMConversationState(messages=messages)

    def _state_for_turn(
        self,
        *,
        input_payload: Any,
        previous_response_id: str | None,
        continuation_state: dict[str, Any] | None = None,
        instructions: str | None = None,
    ) -> _GLMConversationState:
        if continuation_state is not None:
            state = _GLMConversationState.from_continuation_state(continuation_state)
            if isinstance(input_payload, list):
                state.messages.extend(self._messages_to_openai(input_payload))
            return state
        if previous_response_id is not None:
            raise RuntimeError(
                "GLM continuation state is required for the prior response"
            )
        return self._initial_state(input_payload, instructions=instructions)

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
        credential = self._require_enabled()
        # GLM exposes neither parallel-call nor max-call request controls.
        # ModelToolLoop owns the cross-turn limit and must observe every call.
        _ = (
            include,
            reasoning,
            parallel_tool_calls,
            max_tool_calls,
        )
        raw_tools = list(tools) if tools is not None else None
        tool_policy = resolve_provider_tool_policy("glm", raw_tools or (), tool_choice)
        started_at = time.perf_counter()
        if not stream:
            usage_context = resolve_ai_usage_context(metadata)
            attempt = await start_provider_usage_attempt(
                provider="glm",
                provider_account_id=credential.provider_account_id,
                model=model,
                usage_kind="inference",
                input_type=None,
                user_id=usage_context.user_id,
                scenario=usage_context.scenario or "other",
                run_id=usage_context.run_id,
                session_id=usage_context.session_id,
            )
            provider_request_id: str | None = None
            occurred_at = attempt.request_started_at
            try:
                response = await self._create_non_stream(
                    model=model,
                    input_payload=input,
                    tool_policy=tool_policy,
                    previous_response_id=previous_response_id,
                    continuation_state=continuation_state,
                    instructions=instructions,
                    temperature=temperature,
                    max_output_tokens=max_output_tokens,
                    text=text,
                    extra_body=extra_body,
                    provider_occurred_fallback=attempt.request_started_at,
                )
                provider_request_id = str(response["_provider_request_id"])
                occurred_at = response["_provider_occurred_at"]
                raw_usage = response.get("usage_metadata")
                if not _has_billable_usage(raw_usage):
                    raise _GLMUsageMissingError(
                        "GLM response omitted required prompt/completion token usage"
                    )
                await record_ai_usage(
                    provider="glm",
                    model=model,
                    usage=raw_usage,
                    metadata=metadata,
                    duration_ms=int((time.perf_counter() - started_at) * 1000),
                    reasoning_effort=_usage_reasoning_effort(model, extra_body),
                    provider_request_id=provider_request_id,
                    provider_account_id=credential.provider_account_id,
                    provider_occurred_at=occurred_at,
                    provider_attempt=attempt,
                    strict_credit_receipt=True,
                )
                response.pop("_provider_occurred_at", None)
                return response
            except BaseException as exc:
                await _preserve_uncertain_attempt(
                    attempt,
                    exc,
                    provider_request_id=provider_request_id,
                    provider_occurred_at=occurred_at,
                )
                raise
        return self._stream_turn(
            model=model,
            input_payload=input,
            tool_policy=tool_policy,
            previous_response_id=previous_response_id,
            temperature=temperature,
            max_output_tokens=max_output_tokens,
            extra_body=extra_body,
            continuation_state=continuation_state,
            instructions=instructions,
            text=text,
            metadata=metadata,
            provider_account_id=credential.provider_account_id,
        )

    def _request_body(
        self,
        *,
        model: str,
        messages: list[dict[str, Any]],
        tool_policy: ProviderToolPolicy,
        stream: bool,
        temperature: float | None,
        max_output_tokens: int | None,
        text: dict[str, Any] | None,
        extra_body: Mapping[str, Any] | None,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "stream": stream,
            "thinking": self._thinking_config(extra_body),
        }
        if _supports_reasoning_effort(model):
            reasoning_effort = _reasoning_effort(extra_body)
            if reasoning_effort is not None:
                body["reasoning_effort"] = reasoning_effort
        if tool_policy.declarations:
            body["tools"] = tool_policy.mutable_declarations()
            body["tool_choice"] = "auto"
            if stream:
                body["tool_stream"] = True
        if temperature is not None:
            body["temperature"] = temperature
        top_p = self._provider_float_option(extra_body, "top_p")
        if top_p is not None:
            body["top_p"] = top_p
        body["max_tokens"] = (
            max_output_tokens if max_output_tokens is not None else _GLM_MAX_TOKENS
        )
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
        tool_policy: ProviderToolPolicy,
        previous_response_id: str | None,
        continuation_state: dict[str, Any] | None,
        instructions: str | None,
        temperature: float | None,
        max_output_tokens: int | None,
        text: dict[str, Any] | None,
        extra_body: Mapping[str, Any] | None,
        provider_occurred_fallback: datetime,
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
            extra_body=extra_body,
        )
        response = await self._get_http().post(
            self._url(),
            content=json.dumps(body, ensure_ascii=False),
            headers=self._headers(),
        )
        response.raise_for_status()
        try:
            payload = response.json()
        except json.JSONDecodeError as exc:
            raise _GLMRetryableProtocolError(
                "GLM returned invalid Chat Completions JSON"
            ) from exc
        if not isinstance(payload, Mapping):
            raise _GLMRetryableProtocolError(
                "GLM returned a non-object Chat Completions payload"
            )
        message = self._message_from_completion(
            payload,
            allowed_tool_names=tool_policy.allowed_names,
        )
        if tool_policy.requires_call and not message.get("tool_calls"):
            raise _GLMRetryableProtocolError(
                "GLM returned final content when a tool call was required"
            )
        if not str(message.get("content") or "").strip() and not message.get(
            "tool_calls"
        ):
            raise _GLMRetryableProtocolError(
                "GLM returned a completion without final content or a valid tool call"
            )
        state.messages.append(message)
        response_id = str(uuid.uuid4())
        response_shape = self._responses_shape_from_completion(
            payload,
            message=message,
        )
        response_shape["id"] = response_id
        response_shape["continuation_state"] = state.to_continuation_state()
        response_shape["_provider_occurred_at"] = _provider_occurred_at(
            payload,
            fallback=provider_occurred_fallback,
        )
        return response_shape

    @staticmethod
    def _message_from_completion(
        payload: Mapping[str, Any],
        *,
        allowed_tool_names: frozenset[str],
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
        raw_content = raw_message.get("content")
        message: dict[str, Any] = {
            "role": "assistant",
            "content": raw_content if isinstance(raw_content, str) else "",
        }
        reasoning_content = raw_message.get("reasoning_content")
        if isinstance(reasoning_content, str):
            message["reasoning_content"] = reasoning_content
        try:
            tool_calls = [
                call.to_openai_chat()
                for call in parse_openai_chat_tool_calls(
                    raw_message.get("tool_calls"),
                    allowed_tool_names=allowed_tool_names,
                )
            ]
        except ToolCallProtocolError as exc:
            raise _GLMRetryableProtocolError(f"GLM returned {exc}") from exc
        if tool_calls:
            message["tool_calls"] = tool_calls
            if not message["content"]:
                message["content"] = None
        return message

    @staticmethod
    def _responses_shape_from_completion(
        payload: Mapping[str, Any],
        *,
        message: Mapping[str, Any],
    ) -> dict[str, Any]:
        text = message.get("content")
        output: list[dict[str, Any]] = []
        if isinstance(text, str) and text.strip():
            output.append(
                {
                    "type": "message",
                    "content": [{"type": "output_text", "text": text}],
                }
            )
        raw_tool_calls = message.get("tool_calls")
        if isinstance(raw_tool_calls, list):
            for raw_call in raw_tool_calls:
                if not isinstance(raw_call, Mapping):
                    continue
                function = raw_call.get("function")
                if not isinstance(function, Mapping):
                    continue
                output.append(
                    {
                        "type": "function_call",
                        "call_id": raw_call["id"],
                        "name": function["name"],
                        "arguments": function["arguments"],
                    }
                )
        provider_request_id = payload.get("id")
        if not isinstance(provider_request_id, str) or not provider_request_id.strip():
            provider_request_id = f"glm:{uuid.uuid4()}"
        return {
            "output": output,
            "usage": _coerce_usage(payload.get("usage")),
            "usage_metadata": payload.get("usage") or {},
            "_provider_request_id": provider_request_id,
        }

    async def _stream_turn(
        self,
        *,
        provider_account_id: str,
        model: str,
        metadata: dict[str, str] | None,
        **kwargs: Any,
    ) -> AsyncGenerator[ResponseStreamEvent, None]:
        usage_context = resolve_ai_usage_context(metadata)
        attempt = await start_provider_usage_attempt(
            provider="glm",
            provider_account_id=provider_account_id,
            model=model,
            usage_kind="inference",
            input_type=None,
            user_id=usage_context.user_id,
            scenario=usage_context.scenario or "other",
            run_id=usage_context.run_id,
            session_id=usage_context.session_id,
        )
        observation = _AttemptObservation(
            provider_request_id=attempt.fallback_provider_request_id,
            provider_occurred_at=attempt.request_started_at,
        )
        usage_recorded = False
        try:
            async for event in self._stream_turn_accounted(
                attempt=attempt,
                provider_account_id=provider_account_id,
                model=model,
                metadata=metadata,
                started_at=time.perf_counter(),
                observation=observation,
                **kwargs,
            ):
                if isinstance(event, ResponseCompleted) and event.usage_reported:
                    usage_recorded = True
                yield event
        except BaseException as exc:
            if not usage_recorded:
                await _preserve_uncertain_attempt(
                    attempt,
                    exc,
                    provider_request_id=observation.provider_request_id,
                    provider_occurred_at=observation.provider_occurred_at,
                )
            raise

    async def _stream_turn_accounted(
        self,
        *,
        model: str,
        input_payload: Any,
        tool_policy: ProviderToolPolicy,
        previous_response_id: str | None,
        temperature: float | None,
        max_output_tokens: int | None,
        extra_body: Mapping[str, Any] | None,
        continuation_state: dict[str, Any] | None,
        instructions: str | None,
        text: dict[str, Any] | None,
        metadata: dict[str, str] | None,
        started_at: float,
        attempt: ProviderUsageAttempt,
        provider_account_id: str,
        observation: _AttemptObservation,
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
            extra_body=extra_body,
        )
        response_id = str(uuid.uuid4())
        assembler = _GLMStreamAssembler(
            response_id=response_id,
            tool_policy=tool_policy,
        )
        logger.info(
            "glm_stream_start",
            model=model,
            url=self._url(),
            messages_len=len(state.messages),
            has_tools=bool(tool_policy.declarations),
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
                    attributes={"provider": "glm", "model": model},
                )
            if response.status_code != 200:
                error_body = await response.aread()
                raise httpx.HTTPStatusError(
                    f"GLM API error {response.status_code}: "
                    f"{error_body.decode(errors='replace')}",
                    request=response.request,
                    response=response,
                )
            async for data in _iter_glm_stream_payloads(
                response,
                run_id=run_id,
                model=model,
            ):
                _observe_glm_stream_payload(data, observation)
                for event in assembler.accept(data):
                    yield event

        terminal_events, assistant_message = assembler.finalize()
        for event in terminal_events:
            yield event
        state.messages.append(assistant_message)
        logger.info(
            "glm_stream_end",
            response_id=response_id,
            tool_calls=assembler.emitted_tool_call_count,
            usage=assembler.usage,
        )
        if not assembler.usage_reported:
            raise _GLMUsageMissingError(
                "GLM response omitted required prompt/completion token usage"
            )
        await record_ai_usage(
            provider="glm",
            model=model,
            usage=assembler.usage,
            metadata=metadata,
            duration_ms=int((time.perf_counter() - started_at) * 1000),
            reasoning_effort=_usage_reasoning_effort(model, extra_body),
            provider_request_id=observation.provider_request_id,
            provider_account_id=provider_account_id,
            provider_occurred_at=observation.provider_occurred_at,
            provider_attempt=attempt,
            strict_credit_receipt=True,
        )
        yield ResponseCompleted(
            response_id=response_id,
            usage=assembler.usage,
            usage_reported=True,
            active_context_tokens=assembler.active_context_tokens,
            continuation_state=state.to_continuation_state(),
            finish_reason=assembler.finish_reason,
            provider_output=assembler.annotated_message(),
        )

    async def close(self) -> None:
        if self._http and not self._http.is_closed:
            await self._http.aclose()
            self._http = None


__all__ = ["GLMResponsesClient"]
