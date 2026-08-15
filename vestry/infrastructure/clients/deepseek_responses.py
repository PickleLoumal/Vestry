"""DeepSeek V4 native Responses API client for Vestry's runtime."""

from __future__ import annotations

import asyncio
import copy
import hashlib
import json
import re
import time
from collections.abc import AsyncGenerator, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any

import httpx

from vestry.config import settings
from vestry.infrastructure.ai_usage import (
    normalized_usage_dict,
    record_ai_usage,
    reported_active_context_tokens,
    resolve_ai_usage_context,
)
from vestry.infrastructure.clients.responses_types import (
    ResponseAssistantMessageDelta,
    ResponseAssistantMessageDone,
    ResponseAssistantMessageStart,
    ResponseCompleted,
    ResponseReasoningDelta,
    ResponseReasoningUpdate,
    ResponseSource,
    ResponseStreamEvent,
    ResponseToolCall,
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
from vestry.runtime.provider_tool_projection import project_provider_tools
from vestry.runtime.run_latency import run_id_from_metadata, run_latency_registry

logger = get_logger(__name__)

_DEEPSEEK_RETRYABLE_HTTP_STATUSES = frozenset({429, 500, 503})
_DEEPSEEK_ERROR_BODY_MAX_BYTES = 64 * 1024
_DEEPSEEK_REASONING_EFFORT_ALIASES = {
    "none": "low",
    "low": "low",
    "medium": "high",
    "high": "high",
    "xhigh": "high",
    "max": "max",
}
_MAX_RETAINED_CONTINUATIONS = 64
_CONTINUATION_SCHEMA_VERSION = 3
_CONTINUATION_PROVIDER = "deepseek"
_SECRET_PATTERN = re.compile(r"\bsk-[A-Za-z0-9_-]{8,}\b")
_uncertain_attempt_tasks: set[asyncio.Task[None]] = set()


class _DeepSeekUsageMissingError(RuntimeError):
    """The provider completed generation without billable usage evidence."""

    retryable = False
    max_attempts = 1


class DeepSeekHTTPError(RuntimeError):
    """Structured, redacted DeepSeek HTTP failure for retry policy consumers."""

    def __init__(
        self,
        *,
        status_code: int,
        message: str,
        error_code: str | None,
        provider_request_id: str | None,
        retry_after_seconds: float | None,
    ) -> None:
        self.status_code = status_code
        self.error_code = error_code
        self.provider_request_id = provider_request_id
        self.retry_after_seconds = retry_after_seconds
        self.retryable = status_code in _DEEPSEEK_RETRYABLE_HTTP_STATUSES
        self.max_attempts = 3
        super().__init__(
            f"DeepSeek API error {status_code}"
            f"{f' ({error_code})' if error_code else ''}: {message}"
        )


class _DeepSeekResponseError(RuntimeError):
    """A semantic Responses terminal event reported provider failure."""

    def __init__(
        self,
        message: str,
        *,
        error_code: str | None = None,
        usage_recorded: bool = False,
    ) -> None:
        self.error_code = error_code
        self.usage_recorded = usage_recorded
        self.retryable = error_code in {
            "server_error",
            "insufficient_system_resource",
        }
        self.max_attempts = 3
        super().__init__(message)


class _DeepSeekStreamProtocolError(RuntimeError):
    """The semantic SSE stream ended without an authoritative terminal event."""

    retryable = False
    max_attempts = 1

    def __init__(self, message: str, *, usage_recorded: bool = False) -> None:
        self.usage_recorded = usage_recorded
        super().__init__(message)


@dataclass
class _SSEDataDecoder:
    """Incrementally decode SSE data frames across arbitrary HTTP chunks."""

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


@dataclass
class _AttemptObservation:
    provider_request_id: str
    provider_occurred_at: datetime


@dataclass
class _AssistantItem:
    item_id: str
    output_index: int
    text: str = ""
    started: bool = False
    completed: bool = False


@dataclass
class _ToolItem:
    item_type: str
    call_id: str
    name: str
    output_index: int
    arguments: str = ""
    emitted: bool = False


def _redact_provider_error_text(value: str) -> str:
    compact = " ".join(value.split())
    return _SECRET_PATTERN.sub("sk-<redacted>", compact)[:500] or "request failed"


def _retry_after_seconds(headers: Mapping[str, str]) -> float | None:
    raw = headers.get("retry-after")
    if not raw:
        return None
    try:
        seconds = float(raw)
    except ValueError:
        try:
            retry_at = parsedate_to_datetime(raw)
        except (TypeError, ValueError, OverflowError):
            return None
        if retry_at.tzinfo is None:
            retry_at = retry_at.replace(tzinfo=timezone.utc)
        seconds = (retry_at - datetime.now(timezone.utc)).total_seconds()
    return max(0.0, seconds)


def _deepseek_http_error(
    *,
    status_code: int,
    headers: Mapping[str, str],
    body: bytes,
) -> DeepSeekHTTPError:
    text = body[:_DEEPSEEK_ERROR_BODY_MAX_BYTES].decode(errors="replace")
    error_code: str | None = None
    provider_request_id = (
        headers.get("x-request-id")
        or headers.get("request-id")
        or headers.get("x-ds-request-id")
    )
    message = text
    try:
        payload = json.loads(text)
    except json.JSONDecodeError:
        payload = None
    if isinstance(payload, Mapping):
        raw_request_id = payload.get("request_id") or payload.get("id")
        if isinstance(raw_request_id, str) and raw_request_id.strip():
            provider_request_id = raw_request_id.strip()
        error = payload.get("error")
        if isinstance(error, Mapping):
            raw_code = error.get("code") or error.get("type")
            if isinstance(raw_code, str) and raw_code.strip():
                error_code = _redact_provider_error_text(raw_code)[:128]
            raw_message = error.get("message")
            if isinstance(raw_message, str):
                message = raw_message
        elif isinstance(payload.get("message"), str):
            message = str(payload["message"])
    return DeepSeekHTTPError(
        status_code=status_code,
        message=_redact_provider_error_text(message),
        error_code=error_code,
        provider_request_id=provider_request_id,
        retry_after_seconds=_retry_after_seconds(headers),
    )


async def _read_bounded_response_body(
    response: httpx.Response,
    *,
    limit: int = _DEEPSEEK_ERROR_BODY_MAX_BYTES,
) -> bytes:
    """Retain only a bounded prefix of a provider error response."""

    retained = bytearray()
    async for chunk in response.aiter_bytes():
        remaining = limit - len(retained)
        if remaining <= 0:
            break
        retained.extend(chunk[:remaining])
        if len(retained) >= limit:
            break
    return bytes(retained)


def _has_billable_usage(payload: object) -> bool:
    if not isinstance(payload, Mapping):
        return False
    for field_name in ("input_tokens", "output_tokens"):
        value = payload.get(field_name)
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            return False
    return True


def _error_usage_recorded(error: BaseException) -> bool:
    return getattr(error, "usage_recorded", False) is True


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
    raw = payload.get("created_at") or payload.get("created")
    if isinstance(raw, int | float) and not isinstance(raw, bool):
        try:
            return datetime.fromtimestamp(raw, tz=timezone.utc)
        except (OverflowError, OSError, ValueError):
            pass
    return fallback


def _optional_nonnegative_int(value: object) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return None


def _event_output_index(value: object, *, fallback: int = 0) -> int:
    parsed = _optional_nonnegative_int(value)
    return fallback if parsed is None else parsed


def _input_items(value: object) -> list[dict[str, Any]]:
    if value is None:
        return []
    if isinstance(value, str):
        return [{"role": "user", "content": value}]
    if isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray)):
        items: list[dict[str, Any]] = []
        for item in value:
            if not isinstance(item, Mapping):
                raise TypeError("DeepSeek Responses input items must be objects")
            items.append(copy.deepcopy(dict(item)))
        return items
    if isinstance(value, Mapping):
        return [copy.deepcopy(dict(value))]
    raise TypeError("DeepSeek Responses input must be text or an input-item list")


def _legacy_messages_to_input(messages: object) -> list[dict[str, Any]]:
    """Migrate durable v1/v2 Chat continuation snapshots at read time."""

    if not isinstance(messages, list):
        raise ValueError("DeepSeek continuation state is missing input items")
    items: list[dict[str, Any]] = []
    for message in messages:
        if not isinstance(message, Mapping):
            raise ValueError("DeepSeek continuation contains an invalid message")
        role = message.get("role")
        if role == "assistant":
            reasoning = message.get("reasoning_content")
            if isinstance(reasoning, str) and reasoning:
                items.append({"type": "reasoning", "content": reasoning})
            content = message.get("content")
            if isinstance(content, str) and content:
                items.append({"role": "assistant", "content": content})
            for tool_call in message.get("tool_calls") or []:
                if not isinstance(tool_call, Mapping):
                    continue
                function = tool_call.get("function")
                if not isinstance(function, Mapping):
                    continue
                call_id = tool_call.get("id")
                name = function.get("name")
                arguments = function.get("arguments")
                if all(isinstance(value, str) for value in (call_id, name, arguments)):
                    items.append(
                        {
                            "type": "function_call",
                            "call_id": call_id,
                            "name": name,
                            "arguments": arguments,
                        }
                    )
            continue
        if role == "tool":
            call_id = message.get("tool_call_id")
            if isinstance(call_id, str):
                items.append(
                    {
                        "type": "function_call_output",
                        "call_id": call_id,
                        "output": message.get("content", ""),
                    }
                )
            continue
        content = message.get("content")
        if role in {"system", "user"} and isinstance(content, str):
            items.append({"role": role, "content": content})
    return items


def _continuation_state(
    *,
    request_input: Sequence[Mapping[str, Any]],
    response_output: object,
    instructions: str | None,
) -> dict[str, Any]:
    output_items = (
        [
            copy.deepcopy(dict(item))
            for item in response_output
            if isinstance(item, Mapping)
        ]
        if isinstance(response_output, list)
        else []
    )
    return {
        "schema_version": _CONTINUATION_SCHEMA_VERSION,
        "provider": _CONTINUATION_PROVIDER,
        "input": [
            *(copy.deepcopy(dict(item)) for item in request_input),
            *output_items,
        ],
        "instructions": instructions,
    }


def _load_continuation_state(
    state: Mapping[str, Any],
) -> tuple[list[dict[str, Any]], str | None]:
    if state.get("provider") != _CONTINUATION_PROVIDER:
        raise ValueError("Continuation state belongs to a different provider")
    version = state.get("schema_version")
    if version in {1, 2}:
        items = _legacy_messages_to_input(state.get("messages"))
        return items, None
    if version != _CONTINUATION_SCHEMA_VERSION:
        raise ValueError("Unsupported DeepSeek continuation schema version")
    items = _input_items(state.get("input"))
    instructions = state.get("instructions")
    if instructions is not None and not isinstance(instructions, str):
        raise ValueError("DeepSeek continuation instructions must be text")
    return items, instructions


def _reasoning_effort(extra_body: Mapping[str, Any] | None) -> str:
    raw_options = (extra_body or {}).get("provider_options")
    options = raw_options if isinstance(raw_options, Mapping) else {}
    if options.get("thinking") is False:
        # Read-time migration for callers persisted before DeepSeek exposed its
        # native Responses API, whose lightest supported mode is low.
        return "low"
    value = options.get("reasoning_effort")
    if not isinstance(value, str):
        return "high"
    return _DEEPSEEK_REASONING_EFFORT_ALIASES.get(value.strip().lower(), "high")


def _usage_reasoning_effort(extra_body: Mapping[str, Any] | None) -> str:
    return _reasoning_effort(extra_body)


def _response_failure(response: Mapping[str, Any]) -> _DeepSeekResponseError:
    error = response.get("error")
    code: str | None = None
    message = "DeepSeek Responses generation failed"
    if isinstance(error, Mapping):
        raw_code = error.get("code") or error.get("type")
        code = (
            raw_code.strip() if isinstance(raw_code, str) and raw_code.strip() else None
        )
        raw_message = error.get("message")
        if isinstance(raw_message, str) and raw_message.strip():
            message = raw_message
    elif isinstance(error, str) and error.strip():
        message = error
    return _DeepSeekResponseError(
        _redact_provider_error_text(message),
        error_code=code,
    )


def _incomplete_finish_reason(response: Mapping[str, Any]) -> str:
    details = response.get("incomplete_details")
    reason = details.get("reason") if isinstance(details, Mapping) else None
    if reason in {"max_output_tokens", "max_tokens"}:
        return "length"
    if isinstance(reason, str) and reason:
        return reason
    return "incomplete"


def _message_text(item: Mapping[str, Any]) -> str:
    parts: list[str] = []
    content = item.get("content")
    if not isinstance(content, list):
        return ""
    for part in content:
        if not isinstance(part, Mapping) or part.get("type") != "output_text":
            continue
        text = part.get("text")
        if isinstance(text, str):
            parts.append(text)
    return "".join(parts)


def _reconcile_message_text(
    tracked: _AssistantItem,
    authoritative_text: str,
    *,
    usage_recorded: bool = False,
) -> ResponseAssistantMessageDelta | None:
    """Emit only the suffix missing from an authoritative message snapshot."""

    if authoritative_text == tracked.text:
        return None
    if not authoritative_text.startswith(tracked.text):
        raise _DeepSeekStreamProtocolError(
            "DeepSeek message snapshot diverged from streamed output text",
            usage_recorded=usage_recorded,
        )
    suffix = authoritative_text[len(tracked.text) :]
    tracked.text = authoritative_text
    return (
        ResponseAssistantMessageDelta(
            item_id=tracked.item_id,
            phase=None,
            text=suffix,
            output_index=tracked.output_index,
        )
        if suffix
        else None
    )


def _assistant_message_start(
    tracked: _AssistantItem,
) -> ResponseAssistantMessageStart | None:
    if tracked.started:
        return None
    tracked.started = True
    return ResponseAssistantMessageStart(
        item_id=tracked.item_id,
        phase=None,
        output_index=tracked.output_index,
    )


def _assistant_message_done(
    tracked: _AssistantItem,
    authoritative_text: str,
    *,
    usage_recorded: bool = False,
) -> tuple[
    ResponseAssistantMessageStart
    | ResponseAssistantMessageDelta
    | ResponseAssistantMessageDone,
    ...,
]:
    events: list[
        ResponseAssistantMessageStart
        | ResponseAssistantMessageDelta
        | ResponseAssistantMessageDone
    ] = []
    started = _assistant_message_start(tracked)
    if started is not None:
        events.append(started)
    reconciled = _reconcile_message_text(
        tracked,
        authoritative_text,
        usage_recorded=usage_recorded,
    )
    if reconciled is not None:
        events.append(reconciled)
    if not tracked.completed:
        tracked.completed = True
        events.append(
            ResponseAssistantMessageDone(
                item_id=tracked.item_id,
                phase=None,
                text=tracked.text,
                output_index=tracked.output_index,
            )
        )
    return tuple(events)


def _collect_sources(
    item: Mapping[str, Any],
    sources: dict[str, ResponseSource],
) -> None:
    if item.get("type") != "web_search_call":
        return
    action = item.get("action")
    raw_sources = action.get("sources") if isinstance(action, Mapping) else None
    if not isinstance(raw_sources, list):
        return
    for raw_source in raw_sources:
        if not isinstance(raw_source, Mapping):
            continue
        url = raw_source.get("url")
        if not isinstance(url, str) or not url.strip():
            continue
        normalized_url = url.strip()
        if normalized_url in sources:
            continue
        title = raw_source.get("title")
        sources[normalized_url] = ResponseSource(
            url=normalized_url,
            title=title.strip() if isinstance(title, str) and title.strip() else None,
            source_type="web",
        )


def _observe_background_attempt_task(task: asyncio.Task[None]) -> None:
    _uncertain_attempt_tasks.discard(task)
    if task.cancelled():
        return
    error = task.exception()
    if error is not None:
        logger.error("deepseek_attempt_uncertain_persist_failed", error=str(error))


async def _preserve_uncertain_attempt(
    attempt: ProviderUsageAttempt,
    error: BaseException,
    *,
    provider_request_id: str | None = None,
    provider_occurred_at: datetime | None = None,
) -> None:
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


async def _iter_sse_payloads(response: httpx.Response) -> AsyncGenerator[str, None]:
    decoder = _SSEDataDecoder()
    async for chunk in response.aiter_text():
        for payload in decoder.feed(chunk):
            yield payload
    for payload in decoder.feed("", eof=True):
        yield payload


class DeepSeekResponsesClient:
    """Call DeepSeek's native, stateless Responses API."""

    def __init__(
        self,
        *,
        api_key: str | None = None,
        base_url: str | None = None,
        timeout: int = 300,
        max_tools: int | None = None,
        tool_schema_max_bytes: int | None = None,
    ) -> None:
        self._explicit_api_key = api_key
        self._base_url = (base_url or settings.deepseek_base_url).rstrip("/")
        self._timeout = timeout
        self._max_tools = (
            settings.deepseek_max_tools if max_tools is None else max_tools
        )
        self._tool_schema_max_bytes = (
            settings.deepseek_tool_schema_max_bytes
            if tool_schema_max_bytes is None
            else tool_schema_max_bytes
        )
        if not 1 <= self._max_tools <= 128:
            raise ValueError("DeepSeek max_tools must be between 1 and 128")
        if self._tool_schema_max_bytes < 1_024:
            raise ValueError("DeepSeek tool schema byte budget must be at least 1024")
        self._http: httpx.AsyncClient | None = None
        self._continuations: dict[str, dict[str, Any]] = {}

    @property
    def enabled(self) -> bool:
        return self._credential() is not None

    def _credential(self) -> MeteredProviderCredential | None:
        return resolve_metered_provider_credential(
            "deepseek",
            explicit=self._explicit_api_key,
            deployment_fallback=settings.deepseek_api_key,
            provider_account_id=settings.deepseek_provider_account_id,
        )

    def _require_enabled(self) -> MeteredProviderCredential:
        credential = self._credential()
        if credential is None:
            raise RuntimeError(
                "DeepSeek API not configured. Set DEEPSEEK_API_KEY in config/.env.local"
            )
        return credential

    def _get_http(self) -> httpx.AsyncClient:
        if self._http is None or self._http.is_closed:
            self._http = httpx.AsyncClient(
                timeout=httpx.Timeout(self._timeout, connect=30),
            )
        return self._http

    async def prewarm_transport(self) -> None:
        credential = self._credential()
        if credential is None:
            return
        response = await self._get_http().head(
            self._base_url,
            headers=self._headers(credential.api_key),
            timeout=httpx.Timeout(5.0, connect=5.0),
        )
        await response.aread()

    def _url(self) -> str:
        return f"{self._base_url}/responses"

    @staticmethod
    def _headers(api_key: str) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }

    def _project_tools(
        self,
        tools: list[dict[str, Any]] | None,
        *,
        emit_profile: bool = True,
    ) -> list[dict[str, Any]] | None:
        if not tools:
            return None
        declarations = project_provider_tools("deepseek", tools).mutable_declarations()
        function_count = sum(item.get("type") == "function" for item in declarations)
        if function_count > self._max_tools:
            raise ValueError(
                f"DeepSeek supports at most {self._max_tools} function tools; "
                f"received {function_count}"
            )
        schema_bytes = len(
            json.dumps(
                declarations,
                ensure_ascii=False,
                separators=(",", ":"),
            ).encode("utf-8")
        )
        if schema_bytes > self._tool_schema_max_bytes:
            raise ValueError(
                "DeepSeek tool declarations exceed the configured UTF-8 byte budget: "
                f"{schema_bytes} > {self._tool_schema_max_bytes}"
            )
        if emit_profile:
            logger.info(
                "deepseek_tool_schema_profile",
                tool_count=function_count,
                schema_bytes=schema_bytes,
                schema_byte_budget=self._tool_schema_max_bytes,
                wire_format="responses",
            )
        return declarations

    def _turn_input(
        self,
        *,
        input_payload: object,
        previous_response_id: str | None,
        continuation_state: Mapping[str, Any] | None,
        instructions: str | None,
    ) -> tuple[list[dict[str, Any]], str | None]:
        restored_state: Mapping[str, Any] | None = continuation_state
        if restored_state is None and previous_response_id is not None:
            restored_state = self._continuations.get(previous_response_id)
            if restored_state is None:
                raise RuntimeError(
                    "DeepSeek continuation state is unavailable for the prior response"
                )
        current_items = _input_items(input_payload)
        if restored_state is None:
            return current_items, instructions
        prior_items, prior_instructions = _load_continuation_state(restored_state)
        return [*prior_items, *current_items], instructions or prior_instructions

    def _request_body(
        self,
        *,
        model: str,
        input_payload: Sequence[Mapping[str, Any]],
        tools: list[dict[str, Any]] | None,
        stream: bool,
        reasoning: Mapping[str, Any] | None,
        instructions: str | None,
        temperature: float | None,
        max_output_tokens: int | None,
        text: Mapping[str, Any] | None,
        tool_choice: Any | None,
        metadata: Mapping[str, Any] | None,
        extra_body: Mapping[str, Any] | None,
    ) -> dict[str, Any]:
        # DeepSeek accepts temperature but it has no effect while reasoning is on.
        _ = temperature
        effort = _reasoning_effort(extra_body)
        body: dict[str, Any] = {
            "model": model,
            "input": [copy.deepcopy(dict(item)) for item in input_payload],
            "stream": stream,
            "reasoning": {"effort": effort},
        }
        if reasoning is not None and isinstance(reasoning.get("effort"), str):
            requested = str(reasoning["effort"]).strip().lower()
            body["reasoning"] = {
                "effort": _DEEPSEEK_REASONING_EFFORT_ALIASES.get(requested, effort)
            }
        optionals = {
            "tools": self._project_tools(tools),
            "instructions": instructions,
            "max_output_tokens": max_output_tokens,
            "text": copy.deepcopy(dict(text)) if text is not None else None,
            "tool_choice": tool_choice,
            "user": _provider_user_id(metadata),
        }
        body.update(
            {key: value for key, value in optionals.items() if value is not None}
        )
        return body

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
        _ = (include, parallel_tool_calls, max_tool_calls)
        raw_tools = list(tools) if tools is not None else None
        turn_input, effective_instructions = self._turn_input(
            input_payload=input,
            previous_response_id=previous_response_id,
            continuation_state=continuation_state,
            instructions=instructions,
        )
        body = self._request_body(
            model=model,
            input_payload=turn_input,
            tools=raw_tools,
            stream=stream,
            reasoning=reasoning,
            instructions=effective_instructions,
            temperature=temperature,
            max_output_tokens=max_output_tokens,
            text=text,
            tool_choice=tool_choice,
            metadata=metadata,
            extra_body=extra_body,
        )
        if stream:
            return self._stream_turn(
                credential=credential,
                model=model,
                body=body,
                metadata=metadata,
                extra_body=extra_body,
                previous_response_id=previous_response_id,
            )
        return await self._create_non_stream(
            credential=credential,
            model=model,
            body=body,
            metadata=metadata,
            extra_body=extra_body,
            previous_response_id=previous_response_id,
        )

    async def _create_non_stream(
        self,
        *,
        credential: MeteredProviderCredential,
        model: str,
        body: dict[str, Any],
        metadata: dict[str, str] | None,
        extra_body: Mapping[str, Any] | None,
        previous_response_id: str | None,
    ) -> dict[str, Any]:
        usage_context = resolve_ai_usage_context(metadata)
        request_attempt = 1
        while True:
            attempt = await start_provider_usage_attempt(
                provider="deepseek",
                provider_account_id=credential.provider_account_id,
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
            try:
                return await self._create_non_stream_accounted(
                    credential=credential,
                    attempt=attempt,
                    observation=observation,
                    started_at=time.perf_counter(),
                    model=model,
                    body=body,
                    metadata=metadata,
                    extra_body=extra_body,
                    previous_response_id=previous_response_id,
                )
            except BaseException as exc:
                if not _error_usage_recorded(exc):
                    await _preserve_uncertain_attempt(
                        attempt,
                        exc,
                        provider_request_id=observation.provider_request_id,
                        provider_occurred_at=observation.provider_occurred_at,
                    )
                max_attempts = getattr(exc, "max_attempts", 1)
                if (
                    isinstance(max_attempts, int)
                    and request_attempt < max_attempts
                    and getattr(exc, "retryable", False) is True
                ):
                    retry_after = getattr(exc, "retry_after_seconds", None)
                    delay = (
                        min(float(retry_after), 4.0)
                        if isinstance(retry_after, int | float) and retry_after >= 0
                        else min(0.25 * (2 ** (request_attempt - 1)), 4.0)
                    )
                    logger.warning(
                        "deepseek_non_stream_retry",
                        attempt=request_attempt,
                        delay_seconds=delay,
                        error_type=type(exc).__name__,
                    )
                    await asyncio.sleep(delay)
                    request_attempt += 1
                    continue
                raise

    async def _create_non_stream_accounted(
        self,
        *,
        credential: MeteredProviderCredential,
        attempt: ProviderUsageAttempt,
        observation: _AttemptObservation,
        started_at: float,
        model: str,
        body: dict[str, Any],
        metadata: dict[str, str] | None,
        extra_body: Mapping[str, Any] | None,
        previous_response_id: str | None,
    ) -> dict[str, Any]:
        async with self._get_http().stream(
            "POST",
            self._url(),
            content=json.dumps(body, ensure_ascii=False),
            headers=self._headers(credential.api_key),
        ) as response:
            if response.status_code != 200:
                error = _deepseek_http_error(
                    status_code=response.status_code,
                    headers=response.headers,
                    body=await _read_bounded_response_body(response),
                )
                if error.provider_request_id is not None:
                    observation.provider_request_id = error.provider_request_id
                raise error
            response_body = await response.aread()
        try:
            payload = json.loads(response_body)
        except json.JSONDecodeError as exc:
            raise _DeepSeekStreamProtocolError(
                "DeepSeek returned invalid Responses JSON"
            ) from exc
        if not isinstance(payload, Mapping):
            raise _DeepSeekStreamProtocolError(
                "DeepSeek returned a non-object Responses payload"
            )
        response_payload = dict(payload)
        provider_request_id = response_payload.get("id")
        if not isinstance(provider_request_id, str) or not provider_request_id.strip():
            provider_request_id = attempt.fallback_provider_request_id
        observation.provider_request_id = provider_request_id
        observation.provider_occurred_at = _provider_occurred_at(
            response_payload,
            fallback=attempt.request_started_at,
        )
        raw_usage = response_payload.get("usage")
        if response_payload.get("status") == "failed":
            usage_recorded = _has_billable_usage(raw_usage)
            if usage_recorded:
                await self._record_usage(
                    credential=credential,
                    attempt=attempt,
                    observation=observation,
                    started_at=started_at,
                    model=model,
                    usage=raw_usage,
                    metadata=metadata,
                    extra_body=extra_body,
                )
            error = _response_failure(response_payload)
            error.usage_recorded = usage_recorded
            raise error
        if not _has_billable_usage(raw_usage):
            raise _DeepSeekUsageMissingError(
                "DeepSeek response omitted required input/output token usage"
            )
        await self._record_usage(
            credential=credential,
            attempt=attempt,
            observation=observation,
            started_at=started_at,
            model=model,
            usage=raw_usage,
            metadata=metadata,
            extra_body=extra_body,
        )
        if response_payload.get("status") == "incomplete":
            reason = _incomplete_finish_reason(response_payload)
            raise _DeepSeekResponseError(
                f"DeepSeek Responses generation was incomplete: {reason}",
                error_code=reason,
                usage_recorded=True,
            )
        if response_payload.get("status") != "completed":
            raise _DeepSeekResponseError(
                "DeepSeek Responses generation returned an unexpected terminal status",
                error_code="invalid_response_status",
                usage_recorded=True,
            )
        continuation = _continuation_state(
            request_input=body["input"],
            response_output=response_payload.get("output"),
            instructions=body.get("instructions"),
        )
        self._commit_continuation(
            response_id=provider_request_id,
            state=continuation,
            previous_response_id=previous_response_id,
        )
        response_payload["continuation_state"] = continuation
        response_payload["_provider_request_id"] = provider_request_id
        return response_payload

    async def _stream_turn(
        self,
        *,
        credential: MeteredProviderCredential,
        model: str,
        body: dict[str, Any],
        metadata: dict[str, str] | None,
        extra_body: Mapping[str, Any] | None,
        previous_response_id: str | None,
    ) -> AsyncGenerator[ResponseStreamEvent, None]:
        usage_context = resolve_ai_usage_context(metadata)
        attempt = await start_provider_usage_attempt(
            provider="deepseek",
            provider_account_id=credential.provider_account_id,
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
        try:
            async for event in self._stream_turn_accounted(
                credential=credential,
                attempt=attempt,
                observation=observation,
                started_at=time.perf_counter(),
                model=model,
                body=body,
                metadata=metadata,
                extra_body=extra_body,
                previous_response_id=previous_response_id,
            ):
                yield event
        except BaseException as exc:
            if not _error_usage_recorded(exc):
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
        credential: MeteredProviderCredential,
        attempt: ProviderUsageAttempt,
        observation: _AttemptObservation,
        started_at: float,
        model: str,
        body: dict[str, Any],
        metadata: dict[str, str] | None,
        extra_body: Mapping[str, Any] | None,
        previous_response_id: str | None,
    ) -> AsyncGenerator[ResponseStreamEvent, None]:
        assistant_items: dict[str, _AssistantItem] = {}
        tool_items: dict[str, _ToolItem] = {}
        sources: dict[str, ResponseSource] = {}
        terminal_response: Mapping[str, Any] | None = None
        terminal_type: str | None = None
        reasoning_started = False
        run_id = run_id_from_metadata(metadata)

        logger.info(
            "deepseek_responses_stream_start",
            model=model,
            input_items=len(body["input"]),
            has_tools=bool(body.get("tools")),
            reasoning_effort=body["reasoning"]["effort"],
        )
        async with self._get_http().stream(
            "POST",
            self._url(),
            content=json.dumps(body, ensure_ascii=False),
            headers=self._headers(credential.api_key),
        ) as response:
            if run_id is not None:
                run_latency_registry.mark(
                    run_id,
                    "provider_headers",
                    attributes={"provider": "deepseek", "model": model},
                )
            if response.status_code != 200:
                error = _deepseek_http_error(
                    status_code=response.status_code,
                    headers=response.headers,
                    body=await _read_bounded_response_body(response),
                )
                if error.provider_request_id is not None:
                    observation.provider_request_id = error.provider_request_id
                raise error

            first_byte_observed = False
            async for raw_payload in _iter_sse_payloads(response):
                if not first_byte_observed:
                    first_byte_observed = True
                    if run_id is not None:
                        run_latency_registry.mark(
                            run_id,
                            "first_provider_byte",
                            attributes={"provider": "deepseek", "model": model},
                        )
                try:
                    data = json.loads(raw_payload)
                except json.JSONDecodeError as exc:
                    raise _DeepSeekStreamProtocolError(
                        "DeepSeek emitted invalid Responses SSE JSON"
                    ) from exc
                if not isinstance(data, Mapping):
                    raise _DeepSeekStreamProtocolError(
                        "DeepSeek emitted a non-object Responses SSE event"
                    )
                event_type = data.get("type") or data.get("event")
                if not isinstance(event_type, str):
                    raise _DeepSeekStreamProtocolError(
                        "DeepSeek Responses SSE event omitted its type"
                    )
                response_snapshot = data.get("response")
                if isinstance(response_snapshot, Mapping):
                    response_id = response_snapshot.get("id")
                    if isinstance(response_id, str) and response_id:
                        observation.provider_request_id = response_id
                    observation.provider_occurred_at = _provider_occurred_at(
                        response_snapshot,
                        fallback=observation.provider_occurred_at,
                    )

                if event_type == "response.output_item.added":
                    item = data.get("item")
                    if not isinstance(item, Mapping):
                        continue
                    item_id = item.get("id")
                    if not isinstance(item_id, str) or not item_id:
                        continue
                    output_index = _event_output_index(data.get("output_index"))
                    item_type = item.get("type")
                    if item_type == "message":
                        tracked = _AssistantItem(
                            item_id=item_id,
                            output_index=output_index,
                        )
                        assistant_items[item_id] = tracked
                        started = _assistant_message_start(tracked)
                        if started is not None:
                            yield started
                    elif item_type == "reasoning" and not reasoning_started:
                        reasoning_started = True
                        yield ResponseReasoningUpdate(reasoning_tokens=0)
                    elif item_type in {"function_call", "custom_tool_call"}:
                        name = item.get("name")
                        call_id = item.get("call_id") or item_id
                        if isinstance(name, str) and isinstance(call_id, str):
                            tool_items[item_id] = _ToolItem(
                                item_type=str(item_type),
                                call_id=call_id,
                                name=name,
                                output_index=output_index,
                                arguments=str(
                                    item.get("arguments") or item.get("input") or ""
                                ),
                            )
                    _collect_sources(item, sources)
                    continue

                if event_type == "response.output_text.delta":
                    item_id = data.get("item_id")
                    delta = data.get("delta")
                    if (
                        not isinstance(item_id, str)
                        or not item_id
                        or not isinstance(delta, str)
                        or not delta
                    ):
                        continue
                    item = assistant_items.get(item_id)
                    if item is None:
                        item = _AssistantItem(
                            item_id=item_id,
                            output_index=_event_output_index(
                                data.get("output_index")
                            ),
                        )
                        assistant_items[item_id] = item
                    started = _assistant_message_start(item)
                    if started is not None:
                        yield started
                    item.text += delta
                    yield ResponseAssistantMessageDelta(
                        item_id=item.item_id,
                        phase=None,
                        text=delta,
                        output_index=item.output_index,
                    )
                    continue

                if event_type == "response.output_text.done":
                    item_id = data.get("item_id")
                    text = data.get("text")
                    item = (
                        assistant_items.get(item_id)
                        if isinstance(item_id, str)
                        else None
                    )
                    if item is not None and isinstance(text, str):
                        reconciled = _reconcile_message_text(item, text)
                        if reconciled is not None:
                            yield reconciled
                    continue

                if event_type == "response.reasoning_text.delta":
                    delta = data.get("delta")
                    if isinstance(delta, str) and delta:
                        if not reasoning_started:
                            reasoning_started = True
                            yield ResponseReasoningUpdate(reasoning_tokens=0)
                        yield ResponseReasoningDelta(text=delta)
                    continue

                if event_type in {
                    "response.function_call_arguments.delta",
                    "response.custom_tool_call_input.delta",
                }:
                    item_id = data.get("item_id")
                    delta = data.get("delta")
                    item = tool_items.get(item_id) if isinstance(item_id, str) else None
                    if item is not None and isinstance(delta, str):
                        item.arguments += delta
                    continue

                if event_type in {
                    "response.function_call_arguments.done",
                    "response.custom_tool_call_input.done",
                }:
                    item_id = data.get("item_id")
                    item = tool_items.get(item_id) if isinstance(item_id, str) else None
                    if item is None or item.emitted:
                        continue
                    authoritative = data.get("arguments") or data.get("input")
                    if isinstance(authoritative, str):
                        item.arguments = authoritative
                    if item.arguments:
                        item.emitted = True
                        yield ResponseToolCall(
                            call_id=item.call_id,
                            tool_name=item.name,
                            arguments=item.arguments,
                            item_id=item_id,
                            output_index=item.output_index,
                        )
                    continue

                if event_type == "response.output_item.done":
                    item = data.get("item")
                    if not isinstance(item, Mapping):
                        continue
                    item_id = item.get("id")
                    if not isinstance(item_id, str) or not item_id:
                        continue
                    _collect_sources(item, sources)
                    if item.get("type") == "message":
                        tracked = assistant_items.get(item_id)
                        if tracked is None:
                            tracked = _AssistantItem(
                                item_id=item_id,
                                output_index=_event_output_index(
                                    data.get("output_index")
                                ),
                            )
                            assistant_items[item_id] = tracked
                        authoritative_text = _message_text(item) or tracked.text
                        for message_event in _assistant_message_done(
                            tracked,
                            authoritative_text,
                        ):
                            yield message_event
                    elif item.get("type") in {"function_call", "custom_tool_call"}:
                        tracked_tool = tool_items.get(item_id)
                        if tracked_tool is None:
                            name = item.get("name")
                            call_id = item.get("call_id") or item_id
                            if isinstance(name, str) and isinstance(call_id, str):
                                tracked_tool = _ToolItem(
                                    item_type=str(item.get("type")),
                                    call_id=call_id,
                                    name=name,
                                    output_index=_event_output_index(
                                        data.get("output_index")
                                    ),
                                )
                                tool_items[item_id] = tracked_tool
                        if tracked_tool is not None and not tracked_tool.emitted:
                            arguments = item.get("arguments") or item.get("input")
                            if isinstance(arguments, str) and arguments:
                                tracked_tool.emitted = True
                                tracked_tool.arguments = arguments
                                yield ResponseToolCall(
                                    call_id=tracked_tool.call_id,
                                    tool_name=tracked_tool.name,
                                    arguments=arguments,
                                    item_id=item_id,
                                    output_index=tracked_tool.output_index,
                                )
                    continue

                if event_type in {
                    "response.completed",
                    "response.incomplete",
                    "response.failed",
                }:
                    terminal_type = event_type
                    terminal_response = (
                        response_snapshot
                        if isinstance(response_snapshot, Mapping)
                        else {}
                    )
                    break

                if event_type == "error":
                    error = data.get("error")
                    message = (
                        error.get("message")
                        if isinstance(error, Mapping)
                        else "DeepSeek Responses stream failed"
                    )
                    raise _DeepSeekResponseError(
                        _redact_provider_error_text(str(message))
                    )

        if terminal_response is None or terminal_type is None:
            raise _DeepSeekStreamProtocolError(
                "DeepSeek Responses stream ended without a terminal event"
            )
        raw_usage = terminal_response.get("usage")
        if terminal_type == "response.failed":
            usage_recorded = _has_billable_usage(raw_usage)
            if usage_recorded:
                await self._record_usage(
                    credential=credential,
                    attempt=attempt,
                    observation=observation,
                    started_at=started_at,
                    model=model,
                    usage=raw_usage,
                    metadata=metadata,
                    extra_body=extra_body,
                )
            error = _response_failure(terminal_response)
            error.usage_recorded = usage_recorded
            raise error
        if not _has_billable_usage(raw_usage):
            raise _DeepSeekUsageMissingError(
                "DeepSeek response omitted required input/output token usage"
            )
        await self._record_usage(
            credential=credential,
            attempt=attempt,
            observation=observation,
            started_at=started_at,
            model=model,
            usage=raw_usage,
            metadata=metadata,
            extra_body=extra_body,
        )
        response_id = terminal_response.get("id")
        if not isinstance(response_id, str) or not response_id:
            response_id = observation.provider_request_id
        observation.provider_request_id = response_id
        response_output = terminal_response.get("output")
        if isinstance(response_output, list):
            for item in response_output:
                if not isinstance(item, Mapping):
                    continue
                _collect_sources(item, sources)
                item_id = item.get("id")
                if not isinstance(item_id, str) or not item_id:
                    continue
                item_type = item.get("type")
                if item_type == "message":
                    tracked = assistant_items.setdefault(
                        item_id,
                        _AssistantItem(item_id=item_id, output_index=0),
                    )
                    for message_event in _assistant_message_done(
                        tracked,
                        _message_text(item) or tracked.text,
                        usage_recorded=True,
                    ):
                        yield message_event
                elif item_type in {"function_call", "custom_tool_call"}:
                    tracked_tool = tool_items.get(item_id)
                    name = item.get("name")
                    call_id = item.get("call_id") or item_id
                    if tracked_tool is None and isinstance(name, str):
                        tracked_tool = _ToolItem(
                            item_type=str(item_type),
                            call_id=str(call_id),
                            name=name,
                            output_index=0,
                        )
                        tool_items[item_id] = tracked_tool
                    arguments = item.get("arguments") or item.get("input")
                    if (
                        tracked_tool is not None
                        and not tracked_tool.emitted
                        and isinstance(arguments, str)
                        and arguments
                    ):
                        tracked_tool.emitted = True
                        tracked_tool.arguments = arguments
                        yield ResponseToolCall(
                            call_id=tracked_tool.call_id,
                            tool_name=tracked_tool.name,
                            arguments=arguments,
                            item_id=item_id,
                            output_index=tracked_tool.output_index,
                        )
        continuation = _continuation_state(
            request_input=body["input"],
            response_output=response_output,
            instructions=body.get("instructions"),
        )
        self._commit_continuation(
            response_id=response_id,
            state=continuation,
            previous_response_id=previous_response_id,
        )
        usage = normalized_usage_dict(raw_usage)
        reasoning_tokens = usage.get("reasoning_tokens", 0)
        if reasoning_started and reasoning_tokens:
            yield ResponseReasoningUpdate(reasoning_tokens=reasoning_tokens)
        finish_reason = (
            _incomplete_finish_reason(terminal_response)
            if terminal_type == "response.incomplete"
            else None
        )
        logger.info(
            "deepseek_responses_stream_end",
            response_id=response_id,
            provider_request_id=observation.provider_request_id,
            finish_reason=finish_reason,
            usage=usage,
        )
        yield ResponseCompleted(
            response_id=response_id,
            usage=usage,
            sources=list(sources.values()),
            usage_reported=True,
            active_context_tokens=reported_active_context_tokens(raw_usage),
            continuation_state=continuation,
            finish_reason=finish_reason,
        )

    async def _record_usage(
        self,
        *,
        credential: MeteredProviderCredential,
        attempt: ProviderUsageAttempt,
        observation: _AttemptObservation,
        started_at: float,
        model: str,
        usage: object,
        metadata: dict[str, str] | None,
        extra_body: Mapping[str, Any] | None,
    ) -> None:
        await record_ai_usage(
            provider="deepseek",
            model=model,
            usage=usage,
            metadata=metadata,
            duration_ms=int((time.perf_counter() - started_at) * 1000),
            reasoning_effort=_usage_reasoning_effort(extra_body),
            provider_request_id=observation.provider_request_id,
            provider_account_id=credential.provider_account_id,
            provider_occurred_at=observation.provider_occurred_at,
            provider_attempt=attempt,
            strict_credit_receipt=True,
        )

    def _commit_continuation(
        self,
        *,
        response_id: str,
        state: dict[str, Any],
        previous_response_id: str | None,
    ) -> None:
        self._continuations[response_id] = copy.deepcopy(state)
        if previous_response_id is not None:
            self._continuations.pop(previous_response_id, None)
        while len(self._continuations) > _MAX_RETAINED_CONTINUATIONS:
            self._continuations.pop(next(iter(self._continuations)))

    async def close(self) -> None:
        self._continuations.clear()
        if self._http is not None and not self._http.is_closed:
            await self._http.aclose()
            self._http = None


__all__ = ["DeepSeekHTTPError", "DeepSeekResponsesClient"]
