"""DeepSeek V4 native Responses API client for Vestry's runtime."""

from __future__ import annotations

import asyncio
import copy
import hashlib
import json
import time
from collections.abc import AsyncGenerator, Iterable, Mapping, Sequence
from contextlib import aclosing
from dataclasses import dataclass, field
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Any, cast

import httpx

from vestry.config import settings
from vestry.infrastructure.ai_usage import (
    normalized_usage_dict,
    record_ai_usage,
    reported_active_context_tokens,
    resolve_ai_usage_context,
)
from vestry.infrastructure.clients.deepseek_output import StructuredResponseTransport
from vestry.infrastructure.clients.inference_transport import (
    inference_http_client,
    inference_unavailable_error,
)
from vestry.infrastructure.clients.provider_retry import ProviderRetryPolicy
from vestry.infrastructure.clients.responses_summary import ResponsesSummaryStream
from vestry.infrastructure.clients.responses_types import (
    UnexpectedAnswerToolCall,
    native_message_phase,
    AssistantMessagePhase,
    ResponseAssistantMessageDelta,
    ResponseAssistantMessageDone,
    ResponseAssistantMessageStart,
    ResponseCompleted,
    ResponseReasoningUpdate,
    ResponseStreamEvent,
    ResponseToolCall,
    ResponseWebSearchActivity,
    WebSearchActivityStatus,
    response_web_search_activity_from_item,
)
from vestry.infrastructure.clients.sse import iter_sse_data_payloads
from vestry.infrastructure.credit_costs import (
    ProviderUsageAttempt,
    mark_provider_usage_attempt_uncertain,
    start_provider_usage_attempt,
)
from vestry.logging import get_logger
from vestry.runtime.json_types import copy_json_value
from vestry.runtime.provider_credentials import (
    MeteredProviderCredential,
    resolve_metered_provider_credential,
)
from vestry.runtime.provider_tool_projection import (
    PreparedProviderTools,
    ProviderToolPolicy,
    resolve_provider_tool_policy,
)
from vestry.runtime.run_latency import run_id_from_metadata, run_latency_registry
from vestry.runtime.transcript_items import is_contextual_user_message

logger = get_logger(__name__)

_DEEPSEEK_RETRYABLE_HTTP_STATUSES = frozenset({429, 500, 503})
_DEEPSEEK_REASONING_EFFORT_ALIASES = {
    "none": "none",
    "minimal": "low",
    "low": "low",
    "medium": "high",
    "high": "high",
    "xhigh": "high",
    "max": "max",
}
_CONTINUATION_SCHEMA_VERSION = 3
_CONTINUATION_PROVIDER = "deepseek"
_uncertain_attempt_tasks: set[asyncio.Task[None]] = set()


class _DeepSeekUsageMissingError(RuntimeError):
    """The provider completed generation without billable usage evidence."""

    retryable = False
    max_attempts = 1


def _deepseek_error_code(code: str | None, message: str) -> str | None:
    if (
        "maximum context length" in message.lower()
        or "context window exceeded" in message.lower()
    ):
        return "context_length_exceeded"
    return code


class DeepSeekHTTPError(RuntimeError):
    """Structured DeepSeek HTTP failure for retry policy consumers."""

    provider = "deepseek"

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
        self.error_code = _deepseek_error_code(error_code, message)
        self.provider_request_id = provider_request_id
        self.retry_after_seconds = retry_after_seconds
        self.retryable = (
            status_code in _DEEPSEEK_RETRYABLE_HTTP_STATUSES
            and self.error_code
            not in {
                "insufficient_quota",
                "billing_hard_limit_reached",
                "context_length_exceeded",
            }
        )
        self.max_attempts = 3
        super().__init__(
            f"DeepSeek API error {status_code}"
            f"{f' ({self.error_code})' if self.error_code else ''}: {message}"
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
        self.error_code = _deepseek_error_code(error_code, message)
        self.usage_recorded = usage_recorded
        # A typed Responses terminal is an authoritative, potentially billable
        # outcome. Only transport/HTTP failures participate in request retry;
        # replaying a semantic terminal could charge for the same turn twice.
        self.retryable = False
        self.max_attempts = 1
        super().__init__(message)


class _DeepSeekStreamProtocolError(RuntimeError):
    """DeepSeek violated Vestry's native Responses protocol contract."""

    retryable = False
    max_attempts = 1

    def __init__(self, message: str, *, usage_recorded: bool = False) -> None:
        self.usage_recorded = usage_recorded
        super().__init__(message)


class _UnexpectedAnswerToolCall(_DeepSeekStreamProtocolError, UnexpectedAnswerToolCall):
    pass


@dataclass
class _AttemptObservation:
    provider_request_id: str
    provider_occurred_at: datetime
    provider_usage: dict[str, int] | None = None


@dataclass
class _AssistantItem:
    item_id: str
    output_index: int
    phase: AssistantMessagePhase = None
    text: str = ""
    started: bool = False
    completed: bool = False


@dataclass
class _ToolItem:
    call_id: str
    name: str
    output_index: int
    arguments: str = ""
    emitted: bool = False


@dataclass
class _WebSearchItem:
    item_id: str
    output_index: int | None
    snapshot: dict[str, Any] = field(default_factory=dict)
    started: bool = False
    completed: bool = False

    def activity(
        self,
        *,
        status: WebSearchActivityStatus,
    ) -> ResponseWebSearchActivity:
        activity = response_web_search_activity_from_item(
            self.snapshot,
            status=status,
            output_index=self.output_index,
        )
        if activity is None:
            raise _DeepSeekStreamProtocolError(
                "DeepSeek web-search lifecycle omitted its canonical item identity"
            )
        return activity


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
            retry_at = retry_at.replace(tzinfo=UTC)
        seconds = (retry_at - datetime.now(UTC)).total_seconds()
    return max(0.0, seconds)


def _deepseek_http_error(
    *,
    status_code: int,
    headers: Mapping[str, str],
    body: bytes,
) -> DeepSeekHTTPError:
    text = body.decode(errors="replace")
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
                error_code = raw_code
            raw_message = error.get("message")
            if isinstance(raw_message, str):
                message = raw_message
        elif isinstance(payload.get("message"), str):
            message = str(payload["message"])
    error = DeepSeekHTTPError(
        status_code=status_code,
        message=message,
        error_code=error_code,
        provider_request_id=provider_request_id,
        retry_after_seconds=_retry_after_seconds(headers),
    )
    error.response_body = payload if payload is not None else text
    error.response_headers = dict(headers)
    return error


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
            return datetime.fromtimestamp(raw, tz=UTC)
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


def _undeclared_custom_tool_error(
    *,
    usage_recorded: bool = False,
) -> _DeepSeekStreamProtocolError:
    return _DeepSeekStreamProtocolError(
        "DeepSeek emitted an undeclared custom tool call",
        usage_recorded=usage_recorded,
    )


def _reject_undeclared_custom_tool_item(
    item: object,
    *,
    usage_recorded: bool = False,
) -> None:
    if not isinstance(item, Mapping):
        return
    item_type = item.get("type")
    if item_type == "custom_tool_call":
        raise _undeclared_custom_tool_error(usage_recorded=usage_recorded)


def _allows_web_search(tool_policy: ProviderToolPolicy) -> bool:
    if tool_policy.selection in {"none", "specific"}:
        return False
    return any(
        declaration.get("type") in {"web_search", "deepseek_web_search"}
        for declaration in tool_policy.declarations
    )


def _validate_function_call_identity(
    item: Mapping[str, Any],
    *,
    tool_policy: ProviderToolPolicy,
    usage_recorded: bool = False,
) -> tuple[str, str]:
    name = item.get("name")
    if not isinstance(name, str) or not name.strip():
        raise _DeepSeekStreamProtocolError(
            "DeepSeek function call omitted its name",
            usage_recorded=usage_recorded,
        )
    # Ordinary function names are resolved by the shared tool dispatcher, which
    # returns correctable discovery/admission errors without running a handler.
    # Explicit none/specific selection still constrains the provider response.
    if (
        tool_policy.selection in {"none", "specific"}
        and name not in tool_policy.allowed_names
    ):
        error = _UnexpectedAnswerToolCall if tool_policy.selection == "none" else _DeepSeekStreamProtocolError
        raise error(
            f"DeepSeek emitted undeclared function call {name!r}",
            usage_recorded=usage_recorded,
        )
    call_id = item.get("call_id")
    if not isinstance(call_id, str) or not call_id.strip():
        raise _DeepSeekStreamProtocolError(
            f"DeepSeek function call {name!r} omitted its call id",
            usage_recorded=usage_recorded,
        )
    return call_id, name


def _validate_function_call_item(
    item: Mapping[str, Any],
    *,
    tool_policy: ProviderToolPolicy,
    usage_recorded: bool = False,
) -> tuple[str, str, str]:
    call_id, name = _validate_function_call_identity(
        item,
        tool_policy=tool_policy,
        usage_recorded=usage_recorded,
    )
    arguments = item.get("arguments")
    if not isinstance(arguments, str):
        raise _DeepSeekStreamProtocolError(
            f"DeepSeek function call {call_id!r} omitted string arguments",
            usage_recorded=usage_recorded,
        )
    # A sealed call with a string argument payload belongs to the shared
    # tool-input resolver, which reports correctable syntax/schema errors
    # without dispatching the business handler. Identity and stream completion
    # remain transport invariants here.
    return call_id, name, arguments


def _validate_response_function_call(
    item: Mapping[str, Any],
    *,
    tool_policy: ProviderToolPolicy,
    usage_recorded: bool,
) -> str:
    item_id = item.get("id")
    if not isinstance(item_id, str) or not item_id:
        raise _DeepSeekStreamProtocolError(
            "DeepSeek function call omitted its output item id",
            usage_recorded=usage_recorded,
        )
    call_id, _, _ = _validate_function_call_item(
        item,
        tool_policy=tool_policy,
        usage_recorded=usage_recorded,
    )
    return call_id


def _validate_response_message(
    item: Mapping[str, Any],
    *,
    usage_recorded: bool,
) -> bool:
    if item.get("role") != "assistant":
        raise _DeepSeekStreamProtocolError(
            "DeepSeek output message did not use the assistant role",
            usage_recorded=usage_recorded,
        )
    content = item.get("content")
    if not isinstance(content, list):
        raise _DeepSeekStreamProtocolError(
            "DeepSeek assistant message omitted its content list",
            usage_recorded=usage_recorded,
        )
    text_parts: list[str] = []
    for part in content:
        if not isinstance(part, Mapping) or part.get("type") != "output_text":
            raise _DeepSeekStreamProtocolError(
                "DeepSeek assistant message contained unsupported content",
                usage_recorded=usage_recorded,
            )
        text = part.get("text")
        if not isinstance(text, str):
            raise _DeepSeekStreamProtocolError(
                "DeepSeek assistant message omitted output text",
                usage_recorded=usage_recorded,
            )
        text_parts.append(text)
    return bool("".join(text_parts).strip())


def _validate_response_reasoning(
    item: Mapping[str, Any],
    *,
    usage_recorded: bool,
) -> None:
    content = item.get("content")
    if not isinstance(content, list):
        raise _DeepSeekStreamProtocolError(
            "DeepSeek reasoning output omitted its content list",
            usage_recorded=usage_recorded,
        )
    for part in content:
        if not isinstance(part, Mapping) or part.get("type") != "reasoning_text":
            raise _DeepSeekStreamProtocolError(
                "DeepSeek reasoning output contained unsupported content",
                usage_recorded=usage_recorded,
            )
        if not isinstance(part.get("text"), str):
            raise _DeepSeekStreamProtocolError(
                "DeepSeek reasoning output omitted reasoning text",
                usage_recorded=usage_recorded,
            )


def _claim_response_output_item(
    item: Mapping[str, Any],
    *,
    output_item_ids: set[str],
    usage_recorded: bool,
) -> None:
    item_type = item.get("type")
    item_id = item.get("id")
    if not isinstance(item_id, str) or not item_id.strip():
        raise _DeepSeekStreamProtocolError(
            f"DeepSeek {item_type!r} output omitted its item id",
            usage_recorded=usage_recorded,
        )
    if item_id in output_item_ids:
        raise _DeepSeekStreamProtocolError(
            f"DeepSeek emitted duplicate output item id {item_id!r}",
            usage_recorded=usage_recorded,
        )
    output_item_ids.add(item_id)


def _validate_response_function_output(
    item: Mapping[str, Any],
    *,
    tool_policy: ProviderToolPolicy,
    function_call_ids: set[str],
    usage_recorded: bool,
) -> None:
    call_id = _validate_response_function_call(
        item,
        tool_policy=tool_policy,
        usage_recorded=usage_recorded,
    )
    if call_id in function_call_ids:
        raise _DeepSeekStreamProtocolError(
            f"DeepSeek emitted duplicate function call id {call_id!r}",
            usage_recorded=usage_recorded,
        )
    function_call_ids.add(call_id)


def _validate_response_output_item(
    item: Mapping[str, Any],
    *,
    tool_policy: ProviderToolPolicy,
    output_item_ids: set[str],
    function_call_ids: set[str],
    usage_recorded: bool,
) -> tuple[bool, bool]:
    item_type = item.get("type")
    if item_type == "custom_tool_call":
        raise _undeclared_custom_tool_error(usage_recorded=usage_recorded)
    _claim_response_output_item(
        item,
        output_item_ids=output_item_ids,
        usage_recorded=usage_recorded,
    )
    if item_type == "message":
        return _validate_response_message(item, usage_recorded=usage_recorded), False
    if item_type == "reasoning":
        _validate_response_reasoning(item, usage_recorded=usage_recorded)
        return False, False
    if item_type == "function_call":
        _validate_response_function_output(
            item,
            tool_policy=tool_policy,
            function_call_ids=function_call_ids,
            usage_recorded=usage_recorded,
        )
        return False, True
    if item_type == "web_search_call" and _allows_web_search(tool_policy):
        return False, True
    if item_type == "web_search_call":
        raise _DeepSeekStreamProtocolError(
            "DeepSeek emitted an undeclared web-search call",
            usage_recorded=usage_recorded,
        )
    raise _DeepSeekStreamProtocolError(
        f"DeepSeek emitted unsupported output item type {item_type!r}",
        usage_recorded=usage_recorded,
    )


def _validate_response_output(
    output: object,
    *,
    tool_policy: ProviderToolPolicy,
    require_terminal_content: bool,
    usage_recorded: bool = False,
) -> bool:
    """Validate authoritative tool items and report whether one was used."""

    if not isinstance(output, list):
        raise _DeepSeekStreamProtocolError(
            "DeepSeek terminal output must be a list",
            usage_recorded=usage_recorded,
        )
    used_tool = False
    has_final_content = False
    output_item_ids: set[str] = set()
    function_call_ids: set[str] = set()
    for item in output:
        if not isinstance(item, Mapping):
            raise _DeepSeekStreamProtocolError(
                "DeepSeek terminal output items must be objects",
                usage_recorded=usage_recorded,
            )
        item_has_content, item_used_tool = _validate_response_output_item(
            item,
            tool_policy=tool_policy,
            output_item_ids=output_item_ids,
            function_call_ids=function_call_ids,
            usage_recorded=usage_recorded,
        )
        has_final_content = has_final_content or item_has_content
        used_tool = used_tool or item_used_tool
    if require_terminal_content and not has_final_content and not used_tool:
        raise _DeepSeekStreamProtocolError(
            "DeepSeek completed without final content or a valid tool call",
            usage_recorded=usage_recorded,
        )
    return used_tool


def _deepseek_tool_choice(tool_policy: ProviderToolPolicy) -> object | None:
    if not tool_policy.declarations:
        return None
    if tool_policy.selection == "specific":
        assert tool_policy.required_name is not None
        return {"type": "function", "name": tool_policy.required_name}
    return tool_policy.selection


_DEEPSEEK_STREAM_EVENT_HANDLERS = {
    "response.output_item.added": "_on_output_item_added",
    "response.output_text.delta": "_on_output_text_delta",
    "response.output_text.done": "_on_output_text_done",
    "response.reasoning_text.delta": "_on_reasoning_text",
    "response.reasoning_text.done": "_on_reasoning_text",
    "response.function_call_arguments.delta": "_on_function_arguments_delta",
    "response.function_call_arguments.done": "_on_function_arguments_done",
    "response.web_search_call.in_progress": "_on_web_search_event",
    "response.web_search_call.searching": "_on_web_search_event",
    "response.web_search_call.completed": "_on_web_search_event",
    "response.output_item.done": "_on_output_item_done",
    "response.completed": "_on_terminal",
    "response.incomplete": "_on_terminal",
    "response.failed": "_on_terminal",
    "error": "_on_error",
}


@dataclass
class _DeepSeekStreamAssembler:
    """Assemble one native Responses stream behind a small event interface."""

    tool_policy: ProviderToolPolicy
    structured_output: StructuredResponseTransport | None = None
    assistant_items: dict[str, _AssistantItem] = field(default_factory=dict)
    tool_items: dict[str, _ToolItem] = field(default_factory=dict)
    function_item_ids_by_call_id: dict[str, str] = field(default_factory=dict)
    web_search_items: dict[str, _WebSearchItem] = field(default_factory=dict)
    terminal_response: Mapping[str, Any] | None = None
    terminal_type: str | None = None
    content_filtered: bool = False
    reasoning_started: bool = False
    thoughts: ResponsesSummaryStream = field(default_factory=ResponsesSummaryStream)
    last_event_type: str | None = None
    received_output_event: bool = False

    @property
    def terminal_received(self) -> bool:
        return self.terminal_response is not None and self.terminal_type is not None

    def require_terminal(self) -> tuple[Mapping[str, Any], str]:
        if self.terminal_response is None or self.terminal_type is None:
            message = (
                "DeepSeek Responses stream ended without a terminal event "
                f"(last event: {self.last_event_type or 'none'})"
            )
            if not self.received_output_event:
                raise httpx.RemoteProtocolError(message)
            raise _DeepSeekStreamProtocolError(message)
        return self.terminal_response, self.terminal_type

    def accept(
        self,
        data: Mapping[str, Any],
    ) -> list[ResponseStreamEvent]:
        event_type = data.get("type") or data.get("event")
        if not isinstance(event_type, str):
            raise _DeepSeekStreamProtocolError(
                "DeepSeek Responses SSE event omitted its type"
            )
        lifecycle = event_type in {
            "response.created",
            "response.in_progress",
            "response.queued",
        }
        self.last_event_type = (
            event_type
            if lifecycle or event_type in _DEEPSEEK_STREAM_EVENT_HANDLERS
            else "other"
        )
        response = data.get("response")
        if not lifecycle or (
            isinstance(response, Mapping)
            and (response.get("output") or response.get("usage"))
        ):
            self.received_output_event = True
        if event_type.startswith("response.custom_tool_call"):
            raise _undeclared_custom_tool_error()
        handler_name = _DEEPSEEK_STREAM_EVENT_HANDLERS.get(event_type)
        if handler_name is None:
            return []
        handler = getattr(self, handler_name)
        return handler(data)

    def _message_item(
        self, item_id: str, output_index: int, item: Mapping[str, Any] | None = None
    ) -> _AssistantItem:
        tracked = self.assistant_items.setdefault(
            item_id, _AssistantItem(item_id=item_id, output_index=output_index)
        )
        # The reserved response-schema function fixes its semantic role at start.
        if self.structured_output and item_id in self.structured_output.item_ids:
            phase: AssistantMessagePhase = "final_answer"
        else:
            phase = native_message_phase(item.get("phase"), status=item.get("status")) if item else None
            if self.structured_output and phase == "final_answer":
                # This closes an ordinary message on the wire. The reserved
                # submission call owns the answer in this transport.
                phase = None
        if phase is not None:
            if tracked.phase is not None and tracked.phase != phase:
                raise _DeepSeekStreamProtocolError("Assistant message phase changed")
            tracked.phase = phase
        return tracked

    def _on_output_item_added(
        self,
        data: Mapping[str, Any],
    ) -> list[ResponseStreamEvent]:
        item = data.get("item")
        if not isinstance(item, Mapping):
            return []
        _reject_undeclared_custom_tool_item(item)
        item_id = item.get("id")
        if not isinstance(item_id, str) or not item_id:
            return []
        output_index = _event_output_index(data.get("output_index"))
        item_type = item.get("type")
        if item_type == "message":
            tracked = self._message_item(item_id, output_index, item)
            started = _assistant_message_start(tracked)
            return [started] if started is not None else []
        if item_type == "reasoning":
            if self.reasoning_started:
                return []
            self.reasoning_started = True
            return [ResponseReasoningUpdate(reasoning_tokens=0)]
        if item_type == "function_call":
            call_id, name = _validate_function_call_identity(
                item,
                tool_policy=self.tool_policy,
            )
            self._claim_function_identity(item_id, call_id)
            arguments = item.get("arguments")
            tracked = self.tool_items.get(item_id)
            if tracked is not None:
                self._reconcile_tool_identity(tracked, call_id, name)
                if isinstance(arguments, str) and arguments:
                    tracked.arguments = arguments
                return []
            self.tool_items[item_id] = _ToolItem(
                call_id=call_id,
                name=name,
                output_index=output_index,
                arguments=arguments if isinstance(arguments, str) else "",
            )
            return []
        if item_type == "web_search_call":
            self._require_web_search()
            tracked_search = _WebSearchItem(
                item_id=item_id,
                output_index=output_index,
                snapshot=dict(item),
                started=True,
            )
            self.web_search_items[item_id] = tracked_search
            return [tracked_search.activity(status="started")]
        return []

    def _on_output_text_delta(
        self,
        data: Mapping[str, Any],
    ) -> list[ResponseStreamEvent]:
        item_id = data.get("item_id")
        delta = data.get("delta")
        if not isinstance(item_id, str) or not item_id or not isinstance(delta, str):
            return []
        if not delta:
            return []
        tracked = self._message_item(item_id, _event_output_index(data.get("output_index")))
        events: list[ResponseStreamEvent] = []
        started = _assistant_message_start(tracked)
        if started is not None:
            events.append(started)
        tracked.text += delta
        events.append(
            ResponseAssistantMessageDelta(
                item_id=tracked.item_id,
                phase=tracked.phase,
                text=delta,
                output_index=tracked.output_index,
            )
        )
        return events

    def _on_output_text_done(
        self,
        data: Mapping[str, Any],
    ) -> list[ResponseStreamEvent]:
        item_id = data.get("item_id")
        text = data.get("text")
        tracked = (
            self.assistant_items.get(item_id) if isinstance(item_id, str) else None
        )
        if tracked is None or not isinstance(text, str):
            return []
        reconciled = _reconcile_message_text(tracked, text)
        return [reconciled] if reconciled is not None else []

    def _on_reasoning_text(
        self,
        data: Mapping[str, Any],
    ) -> list[ResponseStreamEvent]:
        snapshot = (
            data.get("type") or data.get("event")
        ) == "response.reasoning_text.done"
        return self._thought_part(
            data.get("item_id"),
            data.get("content_index", 0),
            data.get("text" if snapshot else "delta"),
            snapshot=snapshot,
        )

    def _thought_part(
        self, item_id: object, index: object, text: object, *, snapshot: bool
    ) -> list[ResponseStreamEvent]:
        # DeepSeek's chat protocol designates its thinking block for display.
        # Other Responses providers require their own public summary field.
        events: list[ResponseStreamEvent] = list(
            self.thoughts.append_part(item_id, index, text, snapshot=snapshot)
        )
        if events and not self.reasoning_started:
            self.reasoning_started = True
            events.insert(0, ResponseReasoningUpdate(reasoning_tokens=0))
        return events

    def _complete_thought_item(
        self, item: Mapping[str, Any]
    ) -> list[ResponseStreamEvent]:
        content = item.get("content")
        if not isinstance(content, list):
            return []
        events: list[ResponseStreamEvent] = []
        for index, part in enumerate(content):
            if isinstance(part, Mapping) and part.get("type") == "reasoning_text":
                events.extend(
                    self._thought_part(
                        item.get("id"), index, part.get("text"), snapshot=True
                    )
                )
        return events

    def _on_function_arguments_delta(
        self,
        data: Mapping[str, Any],
    ) -> list[ResponseStreamEvent]:
        item_id = data.get("item_id")
        delta = data.get("delta")
        tracked = self.tool_items.get(item_id) if isinstance(item_id, str) else None
        if tracked is not None and isinstance(delta, str):
            tracked.arguments += delta
        return []

    def _on_function_arguments_done(
        self,
        data: Mapping[str, Any],
    ) -> list[ResponseStreamEvent]:
        item_id = data.get("item_id")
        tracked = self.tool_items.get(item_id) if isinstance(item_id, str) else None
        if tracked is None or tracked.emitted:
            return []
        authoritative = data.get("arguments")
        if isinstance(authoritative, str):
            tracked.arguments = authoritative
        call_id, name, arguments = _validate_function_call_item(
            {
                "type": "function_call",
                "call_id": tracked.call_id,
                "name": tracked.name,
                "arguments": tracked.arguments,
            },
            tool_policy=self.tool_policy,
        )
        tracked.emitted = True
        return [
            ResponseToolCall(
                call_id=call_id,
                tool_name=name,
                arguments=arguments,
                item_id=item_id,
                output_index=tracked.output_index,
            )
        ]

    def _on_web_search_event(
        self,
        data: Mapping[str, Any],
    ) -> list[ResponseStreamEvent]:
        item_id = data.get("item_id")
        if not isinstance(item_id, str) or not item_id:
            return []
        self._require_web_search()
        tracked = self.web_search_items.setdefault(
            item_id,
            _WebSearchItem(
                item_id=item_id,
                output_index=_event_output_index(data.get("output_index")),
                snapshot={"type": "web_search_call", "id": item_id},
            ),
        )
        raw_item = data.get("item")
        if isinstance(raw_item, Mapping):
            tracked.snapshot.update(dict(raw_item))
        raw_action = data.get("action")
        if isinstance(raw_action, Mapping):
            tracked.snapshot["action"] = dict(raw_action)
        events: list[ResponseStreamEvent] = []
        if not tracked.started:
            tracked.started = True
            events.append(tracked.activity(status="started"))
        return events

    def _on_output_item_done(
        self,
        data: Mapping[str, Any],
    ) -> list[ResponseStreamEvent]:
        item = data.get("item")
        if not isinstance(item, Mapping):
            return []
        _reject_undeclared_custom_tool_item(item)
        item_id = item.get("id")
        if not isinstance(item_id, str) or not item_id:
            return []
        item_type = item.get("type")
        if item_type == "message":
            return self._complete_message_item(item_id, item, data)
        if item_type == "reasoning":
            return self._complete_thought_item(item)
        if item_type == "function_call":
            return self._complete_function_item(item_id, item, data)
        if item_type == "web_search_call":
            return self._complete_web_search_item(item_id, item, data)
        return []

    def _complete_message_item(
        self,
        item_id: str,
        item: Mapping[str, Any],
        data: Mapping[str, Any],
    ) -> list[ResponseStreamEvent]:
        tracked = self._message_item(item_id, _event_output_index(data.get("output_index")), item)
        return list(
            _assistant_message_done(tracked, _message_text(item) or tracked.text)
        )

    def _complete_function_item(
        self,
        item_id: str,
        item: Mapping[str, Any],
        data: Mapping[str, Any],
    ) -> list[ResponseStreamEvent]:
        call_id, name, arguments = _validate_function_call_item(
            item,
            tool_policy=self.tool_policy,
        )
        self._claim_function_identity(item_id, call_id)
        tracked = self.tool_items.setdefault(
            item_id,
            _ToolItem(
                call_id=call_id,
                name=name,
                output_index=_event_output_index(data.get("output_index")),
            ),
        )
        self._reconcile_tool_identity(tracked, call_id, name)
        if tracked.emitted:
            self._reconcile_tool_arguments(tracked, arguments)
            return []
        tracked.emitted = True
        tracked.arguments = arguments
        return [
            ResponseToolCall(
                call_id=tracked.call_id,
                tool_name=tracked.name,
                arguments=arguments,
                item_id=item_id,
                output_index=tracked.output_index,
            )
        ]

    def _complete_web_search_item(
        self,
        item_id: str,
        item: Mapping[str, Any],
        data: Mapping[str, Any],
    ) -> list[ResponseStreamEvent]:
        self._require_web_search()
        tracked = self.web_search_items.setdefault(
            item_id,
            _WebSearchItem(
                item_id=item_id,
                output_index=_event_output_index(data.get("output_index")),
            ),
        )
        tracked.snapshot.update(dict(item))
        events: list[ResponseStreamEvent] = []
        if not tracked.started:
            tracked.started = True
            events.append(tracked.activity(status="started"))
        if not tracked.completed:
            tracked.completed = True
            events.append(tracked.activity(status="completed"))
        return events

    def _on_terminal(self, data: Mapping[str, Any]) -> list[ResponseStreamEvent]:
        response = data.get("response")
        event_type = data.get("type") or data.get("event")
        if not isinstance(response, Mapping) or not isinstance(event_type, str):
            raise _DeepSeekStreamProtocolError(
                "DeepSeek terminal event omitted its response snapshot"
            )
        expected_status = event_type.removeprefix("response.")
        if response.get("status") != expected_status:
            raise _DeepSeekStreamProtocolError(
                "DeepSeek terminal event disagreed with its response status"
            )
        self.content_filtered = (
            expected_status == "incomplete"
            and _incomplete_finish_reason(response) == "content_filter"
        )
        if self.content_filtered:
            response = {
                **response,
                "output": _refused_response_output(response.get("output")),
            }
        self.terminal_response = response
        self.terminal_type = event_type
        return []

    @staticmethod
    def _on_error(data: Mapping[str, Any]) -> list[ResponseStreamEvent]:
        error = data.get("error")
        message = (
            error.get("message")
            if isinstance(error, Mapping)
            else "DeepSeek Responses stream failed"
        )
        failure = _DeepSeekResponseError(str(message))
        failure.provider = "deepseek"
        failure.response_body = dict(data)
        raise failure

    def terminal_events(self, response_output: object) -> list[ResponseStreamEvent]:
        if self.content_filtered and isinstance(response_output, list):
            # The provider withdrew provisional text and calls. A refusal part
            # stays on the terminal receipt; only executed web activity replays.
            response_output = [
                item
                for item in response_output
                if item.get("type") == "web_search_call"
            ]
        used_tool = _validate_response_output(
            response_output,
            tool_policy=self.tool_policy,
            require_terminal_content=self.terminal_type == "response.completed",
            usage_recorded=True,
        )
        if (
            self.terminal_type == "response.completed"
            and self.tool_policy.requires_call
            and not used_tool
        ):
            raise _DeepSeekStreamProtocolError(
                "DeepSeek returned final content when a tool call was required",
                usage_recorded=True,
            )
        events, terminal_function_ids = self._terminal_output_events(response_output)
        if not self.content_filtered:
            self._validate_terminal_function_set(terminal_function_ids)
        events.extend(self._failed_web_search_events())
        return events

    def _terminal_output_events(
        self,
        response_output: object,
    ) -> tuple[list[ResponseStreamEvent], set[str]]:
        events: list[ResponseStreamEvent] = []
        terminal_function_ids: set[str] = set()
        if not isinstance(response_output, list):
            return events, terminal_function_ids
        for output_index, item in enumerate(response_output):
            if not isinstance(item, Mapping):
                continue
            item_id = item.get("id")
            if not isinstance(item_id, str) or not item_id:
                continue
            item_type = item.get("type")
            if item_type == "reasoning":
                events.extend(self._complete_thought_item(item))
            elif item_type == "message":
                events.extend(
                    self._terminal_message_events(item_id, item, output_index)
                )
            elif item_type == "function_call":
                terminal_function_ids.add(item_id)
                events.extend(
                    self._terminal_function_events(item_id, item, output_index)
                )
            elif item_type == "web_search_call":
                events.extend(
                    self._terminal_web_search_events(item_id, item, output_index)
                )
        return events, terminal_function_ids

    def _terminal_message_events(
        self,
        item_id: str,
        item: Mapping[str, Any],
        output_index: int,
    ) -> list[ResponseStreamEvent]:
        tracked = self._message_item(item_id, output_index, item)
        return list(
            _assistant_message_done(
                tracked,
                _message_text(item) or tracked.text,
                usage_recorded=True,
            )
        )

    def _terminal_function_events(
        self,
        item_id: str,
        item: Mapping[str, Any],
        output_index: int,
    ) -> list[ResponseStreamEvent]:
        call_id, name, arguments = _validate_function_call_item(
            item,
            tool_policy=self.tool_policy,
            usage_recorded=True,
        )
        self._claim_function_identity(item_id, call_id, usage_recorded=True)
        tracked = self.tool_items.setdefault(
            item_id,
            _ToolItem(call_id=call_id, name=name, output_index=output_index),
        )
        self._reconcile_tool_identity(tracked, call_id, name, usage_recorded=True)
        if tracked.emitted:
            self._reconcile_tool_arguments(
                tracked,
                arguments,
                usage_recorded=True,
            )
            return []
        tracked.emitted = True
        tracked.arguments = arguments
        return [
            ResponseToolCall(
                call_id=tracked.call_id,
                tool_name=tracked.name,
                arguments=arguments,
                item_id=item_id,
                output_index=tracked.output_index,
            )
        ]

    def _terminal_web_search_events(
        self,
        item_id: str,
        item: Mapping[str, Any],
        output_index: int,
    ) -> list[ResponseStreamEvent]:
        tracked = self.web_search_items.setdefault(
            item_id,
            _WebSearchItem(item_id=item_id, output_index=output_index),
        )
        tracked.snapshot.update(dict(item))
        events: list[ResponseStreamEvent] = []
        if not tracked.started:
            tracked.started = True
            events.append(tracked.activity(status="started"))
        if not tracked.completed:
            tracked.completed = True
            events.append(tracked.activity(status="completed"))
        return events

    @staticmethod
    def _reconcile_tool_identity(
        tracked: _ToolItem,
        call_id: str,
        name: str,
        *,
        usage_recorded: bool = False,
    ) -> None:
        if tracked.call_id == call_id and tracked.name == name:
            return
        raise _DeepSeekStreamProtocolError(
            "DeepSeek function-call identity diverged from its stream",
            usage_recorded=usage_recorded,
        )

    def _claim_function_identity(
        self,
        item_id: str,
        call_id: str,
        *,
        usage_recorded: bool = False,
    ) -> None:
        prior_item_id = self.function_item_ids_by_call_id.get(call_id)
        if prior_item_id is not None and prior_item_id != item_id:
            raise _DeepSeekStreamProtocolError(
                f"DeepSeek emitted duplicate function call id {call_id!r}",
                usage_recorded=usage_recorded,
            )
        self.function_item_ids_by_call_id[call_id] = item_id

    @staticmethod
    def _reconcile_tool_arguments(
        tracked: _ToolItem,
        arguments: str,
        *,
        usage_recorded: bool = False,
    ) -> None:
        if tracked.arguments == arguments:
            return
        raise _DeepSeekStreamProtocolError(
            "DeepSeek function-call arguments diverged from the emitted stream",
            usage_recorded=usage_recorded,
        )

    def _validate_terminal_function_set(self, terminal_ids: set[str]) -> None:
        for item_id, tracked in self.tool_items.items():
            if tracked.emitted and item_id not in terminal_ids:
                raise _DeepSeekStreamProtocolError(
                    "DeepSeek terminal output omitted an executed function call",
                    usage_recorded=True,
                )

    def _failed_web_search_events(self) -> list[ResponseStreamEvent]:
        events: list[ResponseStreamEvent] = []
        for tracked in self.web_search_items.values():
            if tracked.completed:
                continue
            tracked.completed = True
            tracked.snapshot.setdefault("status", "incomplete")
            events.append(tracked.activity(status="failed"))
        return events

    def _require_web_search(self) -> None:
        if not _allows_web_search(self.tool_policy):
            raise _DeepSeekStreamProtocolError(
                "DeepSeek emitted an undeclared web-search call"
            )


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
            items.append(cast(dict[str, Any], copy_json_value(item)))
        return items
    if isinstance(value, Mapping):
        return [cast(dict[str, Any], copy_json_value(value))]
    raise TypeError("DeepSeek Responses input must be text or an input-item list")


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
        # The request owns its input tree; only output is shared with the raw
        # response returned to collecting callers and needs a separate copy.
        "input": [*request_input, *output_items],
        "instructions": instructions,
    }


def _load_continuation_state(
    state: Mapping[str, Any],
) -> tuple[list[dict[str, Any]], str | None]:
    if state.get("provider") != _CONTINUATION_PROVIDER:
        raise ValueError("Continuation state belongs to a different provider")
    version = state.get("schema_version")
    if version != _CONTINUATION_SCHEMA_VERSION:
        raise ValueError("Unsupported DeepSeek continuation schema version")
    items = _input_items(state.get("input"))
    instructions = state.get("instructions")
    if instructions is not None and not isinstance(instructions, str):
        raise ValueError("DeepSeek continuation instructions must be text")
    return items, instructions


def _normalize_reasoning_effort(value: object) -> str:
    if value is None:
        return "high"
    if not isinstance(value, str):
        raise ValueError("DeepSeek reasoning effort must be a string")
    requested = value.strip().lower()
    try:
        return _DEEPSEEK_REASONING_EFFORT_ALIASES[requested]
    except KeyError as error:
        raise ValueError(
            "DeepSeek reasoning effort must be one of: "
            "none, minimal, low, medium, high, xhigh, max"
        ) from error


def resolve_deepseek_reasoning_effort(
    extra_body: Mapping[str, Any] | None,
    *,
    reasoning: Mapping[str, Any] | None = None,
) -> str:
    """Resolve the wire effort, including explicit Responses-option precedence."""
    raw_options = (extra_body or {}).get("provider_options")
    options = raw_options if isinstance(raw_options, Mapping) else {}
    effort = (
        "none"
        if options.get("thinking") is False
        else _normalize_reasoning_effort(options.get("reasoning_effort"))
    )
    if reasoning is not None and "effort" in reasoning:
        return _normalize_reasoning_effort(reasoning["effort"])
    return effort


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
    failure = _DeepSeekResponseError(
        message,
        error_code=code,
    )
    failure.provider = "deepseek"
    failure.response_body = dict(response)
    return failure


def _incomplete_finish_reason(response: Mapping[str, Any]) -> str:
    details = response.get("incomplete_details")
    reason = details.get("reason") if isinstance(details, Mapping) else None
    if reason in {"max_output_tokens", "max_tokens"}:
        return "length"
    if isinstance(reason, str) and reason:
        return reason
    return "incomplete"


def _refused_response_output(output: object) -> list[Mapping[str, Any]]:
    """DeepSeek retains executed searches and optional input-refusal explanations."""
    if not isinstance(output, list):
        return []
    retained: list[Mapping[str, Any]] = []
    for item in output:
        if not isinstance(item, Mapping):
            continue
        if item.get("type") == "web_search_call":
            retained.append(item)
        elif item.get("type") == "message" and isinstance(item.get("content"), list):
            refusals = [
                p
                for p in item["content"]
                if isinstance(p, Mapping) and p.get("type") == "refusal"
            ]
            if refusals:
                retained.append({**item, "content": refusals})
    return retained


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
            phase=tracked.phase,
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
        phase=tracked.phase,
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
                phase=tracked.phase,
                text=tracked.text,
                output_index=tracked.output_index,
            )
        )
    return tuple(events)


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


def _decode_deepseek_stream_event(raw_payload: str) -> Mapping[str, Any]:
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
    return data


def _decode_deepseek_response_json(response_body: bytes) -> dict[str, Any]:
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
    return dict(payload)


async def _iter_deepseek_stream_events(
    response: httpx.Response,
    *,
    run_id: str | None,
    model: str,
    idle_timeout: float = 300,
) -> AsyncGenerator[Mapping[str, Any], None]:
    first_byte_observed = False
    # HTTP read timeouts restart on every network chunk, including keepalives.
    # Bound the wait for a complete SSE data frame, as Codex does for stream.next().
    async with aclosing(iter_sse_data_payloads(response)) as payloads:
        while True:
            try:
                async with asyncio.timeout(idle_timeout):
                    raw_payload = await anext(payloads)
            except StopAsyncIteration:
                return
            except TimeoutError as exc:
                raise httpx.ReadTimeout(
                    "DeepSeek stream idle timeout waiting for SSE data"
                ) from exc
            if not first_byte_observed:
                first_byte_observed = True
                if run_id is not None:
                    run_latency_registry.mark(
                        run_id,
                        "first_provider_byte",
                        attributes={"provider": "deepseek", "model": model},
                    )
            yield _decode_deepseek_stream_event(raw_payload)


def _observe_deepseek_response_snapshot(
    data: Mapping[str, Any],
    observation: _AttemptObservation,
) -> None:
    snapshot = data.get("response")
    if not isinstance(snapshot, Mapping):
        return
    response_id = snapshot.get("id")
    if isinstance(response_id, str) and response_id:
        observation.provider_request_id = response_id
    observation.provider_occurred_at = _provider_occurred_at(
        snapshot,
        fallback=observation.provider_occurred_at,
    )


def _deepseek_terminal_response_id(
    terminal_response: Mapping[str, Any],
    observation: _AttemptObservation,
) -> str:
    response_id = terminal_response.get("id")
    if not isinstance(response_id, str) or not response_id:
        return observation.provider_request_id
    return response_id


def _deepseek_completed_event(
    *,
    response_id: str,
    raw_usage: object,
    continuation: Mapping[str, Any],
    terminal_response: Mapping[str, Any],
    terminal_type: str,
    structured: StructuredResponseTransport | None,
) -> ResponseCompleted:
    return ResponseCompleted(
        response_id=response_id,
        usage=normalized_usage_dict(raw_usage),
        terminal_status=(
            "incomplete" if terminal_type == "response.incomplete" else "completed"
        ),
        usage_reported=True,
        active_context_tokens=reported_active_context_tokens(raw_usage),
        continuation_state=continuation,
        provider_output=tuple(terminal_response.get("output") or ()),
        submitted_answer_item_ids=(
            frozenset(
                item["id"] for item in terminal_response.get("output") or ()
                if item.get("id") in structured.item_ids
                and item.get("status", "completed") == "completed"
            ) if structured else None
        ),
        finish_reason=(
            _incomplete_finish_reason(terminal_response)
            if terminal_type == "response.incomplete"
            else None
        ),
    )


class DeepSeekResponsesClient:
    """Call DeepSeek's native, stateless Responses API."""

    def __init__(
        self,
        *,
        api_key: str | None = None,
        base_url: str | None = None,
        timeout: int = 300,
    ) -> None:
        self._explicit_api_key = api_key
        self._base_url = (base_url or settings.deepseek_base_url).rstrip("/")
        self._timeout = timeout
        self._http: httpx.AsyncClient | None = None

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
            raise inference_unavailable_error(
                RuntimeError(
                    "DeepSeek API not configured. "
                    "Set DEEPSEEK_API_KEY in config/.env.local"
                )
            )
        return credential

    def _get_http(self) -> httpx.AsyncClient:
        if self._http is None or self._http.is_closed:
            self._http = inference_http_client(
                "deepseek",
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

    def _turn_input(
        self,
        *,
        input_payload: object,
        previous_response_id: str | None,
        continuation_state: Mapping[str, Any] | None,
        instructions: str | None,
    ) -> tuple[list[dict[str, Any]], str | None]:
        if continuation_state is None and previous_response_id is not None:
            raise RuntimeError(
                "DeepSeek continuation state is required for the prior response"
            )
        current_items = _input_items(input_payload)
        if continuation_state is None:
            return current_items, instructions
        prior_items, prior_instructions = _load_continuation_state(continuation_state)
        return [*prior_items, *current_items], prior_instructions

    def _request_body(
        self,
        *,
        model: str,
        input_payload: Sequence[Mapping[str, Any]],
        tool_policy: ProviderToolPolicy,
        stream: bool,
        reasoning: Mapping[str, Any] | None,
        instructions: str | None,
        temperature: float | None,
        max_output_tokens: int | None,
        text: Mapping[str, Any] | None,
        metadata: Mapping[str, Any] | None,
        extra_body: Mapping[str, Any] | None,
        prepared_tools: PreparedProviderTools | None = None,
    ) -> dict[str, Any]:
        effort = resolve_deepseek_reasoning_effort(extra_body, reasoning=reasoning)
        body: dict[str, Any] = {
            "model": model,
            "input": input_payload,
            "stream": stream,
            "reasoning": {"effort": effort},
        }
        if body["reasoning"]["effort"] == "none" and temperature is not None:
            body["temperature"] = temperature
        declarations = tool_policy.mutable_declarations()
        if declarations:
            function_count = (
                prepared_tools.function_count
                if prepared_tools
                else sum(item.get("type") == "function" for item in declarations)
            )
            schema_bytes = (
                prepared_tools.schema_bytes
                if prepared_tools
                else len(
                    json.dumps(
                        declarations,
                        ensure_ascii=False,
                        separators=(",", ":"),
                    ).encode("utf-8")
                )
            )
            logger.info(
                "deepseek_tool_schema_profile",
                tool_count=function_count,
                schema_bytes=schema_bytes,
                wire_format="responses",
            )
        optionals = {
            "tools": declarations or None,
            "tool_choice": _deepseek_tool_choice(tool_policy),
            "instructions": instructions,
            "max_output_tokens": max_output_tokens,
            "text": copy.deepcopy(dict(text)) if text is not None else None,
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
        # Native DeepSeek Responses does not support ``include`` and documents
        # both parallel/max tool-call request controls as ignored.  Keep those
        # fields off the wire; ModelToolLoop owns the corresponding execution
        # concurrency and call-budget invariants.
        _ = (include, parallel_tool_calls, max_tool_calls)
        # Selection is a native request control, not a locally simulated promise.
        # Unsupported combinations (e.g. required in thinking mode) are reported by
        # the provider; never silently send auto for a caller's required choice.
        raw_tools = (
            tools if isinstance(tools, PreparedProviderTools) else list(tools or ())
        )
        turn_input, effective_instructions = self._turn_input(
            input_payload=input,
            previous_response_id=previous_response_id,
            continuation_state=continuation_state,
            instructions=instructions,
        )
        # Automatic selection can end in unsubmitted prose. On the existing
        # recovery turn, require a business action or submission. DeepSeek
        # permits this choice only with functions. Normal turns keep web tools.
        if (
            raw_tools
            and tool_choice in (None, "auto")
            and (text or {}).get("format", {}).get("type") == "json_schema"
            and turn_input
            and is_contextual_user_message(
                turn_input[-1], expected_source="runtime_provider_output_recovery"
            )
        ):
            functions = [tool for tool in raw_tools if tool.get("type") == "function"]
            if functions:
                raw_tools = functions
        tool_policy = resolve_provider_tool_policy(
            "deepseek",
            raw_tools or (),
            tool_choice,
        )
        body = self._request_body(
            model=model,
            input_payload=turn_input,
            tool_policy=tool_policy,
            stream=stream,
            reasoning=reasoning,
            instructions=effective_instructions,
            temperature=temperature,
            max_output_tokens=max_output_tokens,
            text=text,
            metadata=metadata,
            extra_body=extra_body,
            prepared_tools=raw_tools
            if isinstance(raw_tools, PreparedProviderTools)
            and tool_policy.projection is raw_tools.projection
            else None,
        )
        if stream:
            return self._stream_turn(
                credential=credential,
                model=model,
                body=body,
                tool_policy=tool_policy,
                metadata=metadata,
            )
        return await self._create_non_stream(
            credential=credential,
            model=model,
            body=body,
            tool_policy=tool_policy,
            metadata=metadata,
        )

    async def _create_non_stream(
        self,
        *,
        credential: MeteredProviderCredential,
        model: str,
        body: dict[str, Any],
        tool_policy: ProviderToolPolicy,
        metadata: dict[str, str] | None,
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
                    tool_policy=tool_policy,
                    metadata=metadata,
                )
            except BaseException as exc:
                if (
                    _error_usage_recorded(exc)
                    and observation.provider_usage is not None
                ):
                    # Expose the already billed receipt to runtime summaries;
                    # the adapter remains the sole durable accounting owner.
                    exc.provider_usage = dict(observation.provider_usage)
                    exc.provider_usage_reported = True
                if not _error_usage_recorded(exc):
                    await _preserve_uncertain_attempt(
                        attempt,
                        exc,
                        provider_request_id=observation.provider_request_id,
                        provider_occurred_at=observation.provider_occurred_at,
                    )
                delay = (
                    ProviderRetryPolicy().delay_seconds(request_attempt, exc)
                    if getattr(exc, "retryable", False) is True
                    else None
                )
                if delay is not None:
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
        tool_policy: ProviderToolPolicy,
        metadata: dict[str, str] | None,
    ) -> dict[str, Any]:
        wire_body = dict(body)
        if "tools" in body:
            wire_body["tools"] = list(body["tools"])
        structured = StructuredResponseTransport.configure(wire_body)
        async with self._get_http().stream(
            "POST",
            self._url(),
            content=json.dumps(wire_body, ensure_ascii=False),
            headers=self._headers(credential.api_key),
        ) as response:
            if response.status_code != 200:
                error = _deepseek_http_error(
                    status_code=response.status_code,
                    headers=response.headers,
                    body=await response.aread(),
                )
                error.model = model
                error.request_body = body
                if error.provider_request_id is not None:
                    observation.provider_request_id = error.provider_request_id
                try:
                    response.raise_for_status()
                except httpx.HTTPStatusError as cause:
                    raise error from cause
                raise error
            response_body = await response.aread()
        response_payload = _decode_deepseek_response_json(response_body)
        if structured is not None:
            response_payload = structured.response(response_payload)
        raw_usage = response_payload.get("usage")
        if _has_billable_usage(raw_usage):
            observation.provider_usage = normalized_usage_dict(raw_usage)
        provider_request_id = response_payload.get("id")
        if not isinstance(provider_request_id, str) or not provider_request_id.strip():
            provider_request_id = attempt.fallback_provider_request_id
        observation.provider_request_id = provider_request_id
        observation.provider_occurred_at = _provider_occurred_at(
            response_payload,
            fallback=attempt.request_started_at,
        )
        await self._record_terminal_usage(
            credential=credential,
            attempt=attempt,
            observation=observation,
            started_at=started_at,
            model=model,
            terminal_response=response_payload,
            terminal_type=f"response.{response_payload.get('status')}",
            metadata=metadata,
            reasoning_effort=body["reasoning"]["effort"],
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
        used_tool = _validate_response_output(
            response_payload.get("output"),
            tool_policy=tool_policy,
            require_terminal_content=True,
            usage_recorded=True,
        )
        if tool_policy.requires_call and not used_tool:
            raise _DeepSeekStreamProtocolError(
                "DeepSeek returned final content when a tool call was required",
                usage_recorded=True,
            )
        continuation = _continuation_state(
            request_input=body["input"],
            response_output=response_payload.get("output"),
            instructions=body.get("instructions"),
        )
        response_payload["continuation_state"] = continuation
        response_payload["_provider_request_id"] = provider_request_id
        return response_payload

    async def _record_terminal_usage(
        self,
        *,
        credential: MeteredProviderCredential,
        attempt: ProviderUsageAttempt,
        observation: _AttemptObservation,
        started_at: float,
        model: str,
        terminal_response: Mapping[str, Any],
        terminal_type: str,
        metadata: dict[str, str] | None,
        reasoning_effort: str,
    ) -> object:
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
                    reasoning_effort=reasoning_effort,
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
            reasoning_effort=reasoning_effort,
        )
        return raw_usage

    async def _stream_turn(
        self,
        *,
        credential: MeteredProviderCredential,
        model: str,
        body: dict[str, Any],
        tool_policy: ProviderToolPolicy,
        metadata: dict[str, str] | None,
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
        usage_recorded = False
        try:
            async for event in self._stream_turn_accounted(
                credential=credential,
                attempt=attempt,
                observation=observation,
                started_at=time.perf_counter(),
                model=model,
                body=body,
                tool_policy=tool_policy,
                metadata=metadata,
            ):
                if isinstance(event, ResponseCompleted) and event.usage_reported:
                    usage_recorded = True
                yield event
        except BaseException as exc:
            if not usage_recorded and not _error_usage_recorded(exc):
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
        tool_policy: ProviderToolPolicy,
        metadata: dict[str, str] | None,
    ) -> AsyncGenerator[ResponseStreamEvent, None]:
        wire_body = dict(body)
        if "tools" in body:
            wire_body["tools"] = list(body["tools"])
        structured = StructuredResponseTransport.configure(wire_body)
        assembler = _DeepSeekStreamAssembler(tool_policy=tool_policy, structured_output=structured)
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
            content=json.dumps(wire_body, ensure_ascii=False),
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
                    body=await response.aread(),
                )
                error.model = model
                error.request_body = body
                if error.provider_request_id is not None:
                    observation.provider_request_id = error.provider_request_id
                try:
                    response.raise_for_status()
                except httpx.HTTPStatusError as cause:
                    raise error from cause
                raise error

            async for data in _iter_deepseek_stream_events(
                response,
                run_id=run_id,
                model=model,
                idle_timeout=self._timeout,
            ):
                if structured is not None:
                    data = structured.event(data)
                _observe_deepseek_response_snapshot(data, observation)
                for event in assembler.accept(data):
                    yield event
                if assembler.terminal_received:
                    break

        terminal_response, terminal_type = assembler.require_terminal()
        raw_usage = await self._record_terminal_usage(
            credential=credential,
            attempt=attempt,
            observation=observation,
            started_at=started_at,
            model=model,
            terminal_response=terminal_response,
            terminal_type=terminal_type,
            metadata=metadata,
            reasoning_effort=body["reasoning"]["effort"],
        )
        response_id = _deepseek_terminal_response_id(
            terminal_response,
            observation,
        )
        observation.provider_request_id = response_id
        response_output = terminal_response.get("output")
        for event in assembler.terminal_events(response_output):
            yield event
        continuation = _continuation_state(
            request_input=body["input"],
            response_output=response_output,
            instructions=body.get("instructions"),
        )
        usage = normalized_usage_dict(raw_usage)
        reasoning_tokens = usage.get("reasoning_tokens", 0)
        if assembler.reasoning_started and reasoning_tokens:
            yield ResponseReasoningUpdate(reasoning_tokens=reasoning_tokens)
        completed = _deepseek_completed_event(
            response_id=response_id,
            raw_usage=raw_usage,
            continuation=continuation,
            terminal_response=terminal_response,
            terminal_type=terminal_type,
            structured=structured,
        )
        logger.info(
            "deepseek_responses_stream_end",
            response_id=response_id,
            provider_request_id=observation.provider_request_id,
            finish_reason=completed.finish_reason,
            usage=usage,
        )
        yield completed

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
        reasoning_effort: str,
    ) -> None:
        await record_ai_usage(
            provider="deepseek",
            model=model,
            usage=usage,
            metadata=metadata,
            duration_ms=int((time.perf_counter() - started_at) * 1000),
            reasoning_effort=reasoning_effort,
            provider_request_id=observation.provider_request_id,
            provider_account_id=credential.provider_account_id,
            provider_occurred_at=observation.provider_occurred_at,
            provider_attempt=attempt,
            strict_credit_receipt=True,
        )

    async def close(self) -> None:
        if self._http is not None and not self._http.is_closed:
            await self._http.aclose()
            self._http = None


__all__ = [
    "DeepSeekHTTPError",
    "DeepSeekResponsesClient",
    "resolve_deepseek_reasoning_effort",
]
