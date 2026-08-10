"""DeepSeek V4 Chat Completions adapter for Vestry's Responses-like runtime."""

from __future__ import annotations

import asyncio
import copy
import hashlib
import json
import re
import time
import uuid
from collections.abc import AsyncGenerator, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any

import httpx
from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError, ValidationError

from vestry.config import settings
from vestry.infrastructure.ai_usage import (
    normalized_usage_dict,
    record_ai_usage,
    reported_active_context_tokens,
    resolve_ai_usage_context,
)
from vestry.infrastructure.clients.response_turn_adapter import (
    responses_input_to_openai_chat,
)
from vestry.infrastructure.clients.responses_types import (
    AssistantMessagePhase,
    ResponseAssistantMessageDelta,
    ResponseAssistantMessageDone,
    ResponseAssistantMessageStart,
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
from vestry.runtime.run_latency import run_id_from_metadata, run_latency_registry

logger = get_logger(__name__)
_uncertain_attempt_tasks: set[asyncio.Task[None]] = set()


class _DeepSeekUsageMissingError(RuntimeError):
    """The provider completed generation without billable usage evidence."""

    retryable = True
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
        super().__init__(
            f"DeepSeek API error {status_code}"
            f"{f' ({error_code})' if error_code else ''}: {message}"
        )


class _DeepSeekOutputProtocolError(RuntimeError):
    """A billed response was unusable and may be retried exactly once."""

    retryable = True
    max_attempts = 2
    usage_recorded = True


class _DeepSeekTerminalCompletionError(RuntimeError):
    """A billed non-stream completion ended in a provider failure state."""

    usage_recorded = True

    def __init__(self, finish_reason: str) -> None:
        self.finish_reason = finish_reason
        self.retryable = finish_reason == "insufficient_system_resource"
        self.max_attempts = 3
        super().__init__(f"DeepSeek generation failed: {finish_reason}")


def _has_billable_usage(payload: object) -> bool:
    if not isinstance(payload, Mapping):
        return False
    for field_name in ("prompt_tokens", "completion_tokens"):
        value = payload.get(field_name)
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            return False
    return True


def _error_usage_recorded(error: BaseException) -> bool:
    return getattr(error, "usage_recorded", False) is True


_SECRET_PATTERN = re.compile(r"\bsk-[A-Za-z0-9_-]{8,}\b")
_DEEPSEEK_RETRYABLE_HTTP_STATUSES = frozenset({429, 500, 503})
_DEEPSEEK_ERROR_BODY_MAX_BYTES = 64 * 1024
_DEEPSEEK_ERROR_FINISH_REASONS = frozenset(
    {"content_filter", "insufficient_system_resource"}
)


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


_MAX_RETAINED_CONVERSATIONS = 64
_CONTINUATION_SCHEMA_VERSION = 2
_CONTINUATION_PROVIDER = "deepseek"
_DEEPSEEK_REASONING_EFFORT_ALIASES = {
    "low": "high",
    "medium": "high",
    "high": "high",
    "xhigh": "max",
    "max": "max",
}
_DSML_FULLWIDTH_PIPE = "\uff5c"
_DSML_CANONICAL_TOKEN = f"{_DSML_FULLWIDTH_PIPE}DSML{_DSML_FULLWIDTH_PIPE}"
_DSML_PIPE_PATTERN = r"[|\uFF5C]{1,2}"
_DSML_OPEN_PATTERN = re.compile(
    rf"<\s*{_DSML_PIPE_PATTERN}\s*DSML\s*{_DSML_PIPE_PATTERN}\s*tool_calls\s*>",
    re.IGNORECASE,
)
_DSML_TAG_PATTERN = re.compile(
    rf"<\s*(/?)\s*{_DSML_PIPE_PATTERN}\s*DSML\s*"
    rf"{_DSML_PIPE_PATTERN}\s*([A-Za-z_][\w.-]*)(?=[\s>])",
    re.IGNORECASE,
)
_DSML_BLOCK_PATTERN = re.compile(
    rf"<{re.escape(_DSML_CANONICAL_TOKEN)}tool_calls>\s*"
    rf"(?P<body>.*?)\s*</{re.escape(_DSML_CANONICAL_TOKEN)}tool_calls>\s*",
    re.DOTALL,
)
_DSML_INVOKE_OPEN_PATTERN = re.compile(
    rf"<{re.escape(_DSML_CANONICAL_TOKEN)}invoke\s+"
    rf'name="(?P<name>[^"]+)">\s*',
    re.DOTALL,
)
_DSML_INVOKE_CLOSE_PATTERN = re.compile(
    rf"</{re.escape(_DSML_CANONICAL_TOKEN)}invoke>\s*",
    re.DOTALL,
)
_DSML_TOOL_CALLS_CLOSE_PATTERN = re.compile(
    rf"</{re.escape(_DSML_CANONICAL_TOKEN)}tool_calls>\s*",
    re.DOTALL,
)
_DSML_PARAMETER_PATTERN = re.compile(
    rf"<{re.escape(_DSML_CANONICAL_TOKEN)}parameter\s+"
    r'name="(?P<name>[^"]+)"\s+'
    r'string="(?P<string>true|false)">(?P<value>.*?)'
    rf"</{re.escape(_DSML_CANONICAL_TOKEN)}parameter>\s*",
    re.DOTALL,
)
_DSML_START_TOKENS = tuple(
    f"<{left}DSML{right}tool_calls>"
    for left in (
        "|",
        "||",
        _DSML_FULLWIDTH_PIPE,
        _DSML_FULLWIDTH_PIPE * 2,
    )
    for right in (
        "|",
        "||",
        _DSML_FULLWIDTH_PIPE,
        _DSML_FULLWIDTH_PIPE * 2,
    )
)


@dataclass
class _SSEDataDecoder:
    """Incremental SSE decoder with optional-space and EOF-tail support."""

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


@dataclass(frozen=True)
class _RecoveredToolCall:
    name: str
    arguments: str


def _tool_call_key(name: str, arguments: str) -> tuple[str, str]:
    parsed = json.loads(arguments)
    return (
        name,
        json.dumps(parsed, ensure_ascii=False, sort_keys=True, separators=(",", ":")),
    )


@dataclass
class _DSMLContentDecoder:
    """Incrementally recover complete DeepSeek V4 DSML invocations."""

    allowed_tool_names: frozenset[str]
    buffer: str = ""
    candidate_started: bool = False
    candidate_closed: bool = False
    saw_candidate: bool = False
    raw_candidate: str = ""
    emitted_calls: int = 0
    candidate_invalid: bool = False

    def feed(
        self,
        chunk: str,
        *,
        eof: bool = False,
    ) -> tuple[list[str], list[_RecoveredToolCall]]:
        if self.candidate_started:
            self.buffer += chunk
            self.raw_candidate += chunk
        else:
            self.buffer += chunk
        visible: list[str] = []
        if not self.candidate_started:
            match = _DSML_OPEN_PATTERN.search(self.buffer)
            if match is not None:
                prefix = self.buffer[: match.start()]
                if prefix:
                    visible.append(prefix)
                self.raw_candidate = self.buffer[match.start() :]
                self.buffer = self.buffer[match.end() :]
                self.candidate_started = True
                self.saw_candidate = True
            elif eof:
                if self.buffer:
                    visible.append(self.buffer)
                self.buffer = ""
                return visible, []
            else:
                hold_chars = _dsml_start_suffix_length(self.buffer)
                if hold_chars:
                    prefix = self.buffer[:-hold_chars]
                    if prefix:
                        visible.append(prefix)
                    self.buffer = self.buffer[-hold_chars:]
                elif self.buffer:
                    visible.append(self.buffer)
                    self.buffer = ""
                return visible, []

        self.buffer = _normalize_dsml_tags(self.buffer)
        recovered: list[_RecoveredToolCall] = []
        while not self.candidate_closed and not self.candidate_invalid:
            self.buffer = self.buffer.lstrip()
            close_match = _DSML_TOOL_CALLS_CLOSE_PATTERN.match(self.buffer)
            if close_match is not None:
                self.buffer = self.buffer[close_match.end() :]
                self.candidate_closed = True
                break
            try:
                parsed = _parse_dsml_invocation_prefix(
                    self.buffer,
                    allowed_tool_names=self.allowed_tool_names,
                )
            except _DeepSeekOutputProtocolError:
                if self.emitted_calls:
                    raise
                self.candidate_invalid = True
                break
            if parsed is None:
                break
            call, consumed = parsed
            recovered.append(call)
            self.emitted_calls += 1
            self.buffer = self.buffer[consumed:]

        if self.candidate_closed:
            if not self.emitted_calls:
                self.candidate_invalid = True
                self.buffer = ""
                return visible, recovered
            if self.buffer.strip():
                if self.emitted_calls:
                    raise _DeepSeekOutputProtocolError(
                        "DeepSeek emitted trailing content after streamed DSML calls"
                    )
            return visible, recovered

        if eof:
            if self.emitted_calls:
                raise _DeepSeekOutputProtocolError(
                    "DeepSeek ended an incomplete DSML tool-call block"
                )
            # DSML is provider control syntax, including on a tool-free final
            # synthesis turn. Once a candidate starts, never downgrade an
            # undeclared, malformed, or incomplete invocation into answer
            # prose. The caller records usage before raising the retryable
            # protocol error below.
            self.candidate_invalid = True
            self.buffer = ""
        return visible, recovered


def _parse_dsml_invocation_prefix(
    text: str,
    *,
    allowed_tool_names: frozenset[str],
) -> tuple[_RecoveredToolCall, int] | None:
    """Return one fully closed invocation without waiting for the outer block."""

    open_match = _DSML_INVOKE_OPEN_PATTERN.match(text)
    if open_match is None:
        return None
    tool_name = open_match.group("name")
    if tool_name not in allowed_tool_names:
        raise _DeepSeekOutputProtocolError(
            f"DeepSeek emitted an undeclared DSML tool: {tool_name}"
        )

    arguments: dict[str, Any] = {}
    position = open_match.end()
    while position < len(text):
        close_match = _DSML_INVOKE_CLOSE_PATTERN.match(text, position)
        if close_match is not None:
            return (
                _RecoveredToolCall(
                    name=tool_name,
                    arguments=json.dumps(
                        arguments,
                        ensure_ascii=False,
                        separators=(",", ":"),
                    ),
                ),
                close_match.end(),
            )
        parameter_match = _DSML_PARAMETER_PATTERN.match(text, position)
        if parameter_match is None:
            return None
        parameter_name = parameter_match.group("name")
        if parameter_name in arguments:
            raise _DeepSeekOutputProtocolError(
                f"DeepSeek repeated DSML parameter: {parameter_name}"
            )
        raw_value = parameter_match.group("value")
        if parameter_match.group("string") == "true":
            arguments[parameter_name] = raw_value
        else:
            try:
                arguments[parameter_name] = json.loads(raw_value)
            except json.JSONDecodeError as exc:
                raise _DeepSeekOutputProtocolError(
                    "DeepSeek emitted invalid JSON for DSML parameter: "
                    f"{parameter_name}"
                ) from exc
        position = parameter_match.end()
    return None


def _dsml_start_suffix_length(text: str) -> int:
    last_open = text.rfind("<")
    if last_open < 0:
        return 0
    suffix = text[last_open:]
    folded_suffix = suffix.casefold()
    if any(token.casefold().startswith(folded_suffix) for token in _DSML_START_TOKENS):
        return len(suffix)
    return 0


def _normalize_dsml_tags(text: str) -> str:
    return _DSML_TAG_PATTERN.sub(
        lambda match: (
            f"<{match.group(1)}{_DSML_CANONICAL_TOKEN}{match.group(2).lower()}"
        ),
        text,
    )


def _parse_dsml_tool_calls(
    text: str,
    *,
    allowed_tool_names: frozenset[str],
) -> list[_RecoveredToolCall] | None:
    """Parse one terminal DSML block, rejecting ambiguous or unsafe variants."""

    normalized = _normalize_dsml_tags(text)
    block_match = _DSML_BLOCK_PATTERN.fullmatch(normalized)
    if block_match is None:
        return None

    body = block_match.group("body")
    calls: list[_RecoveredToolCall] = []
    position = 0
    while position < len(body):
        open_match = _DSML_INVOKE_OPEN_PATTERN.match(body, position)
        if open_match is None:
            return None
        tool_name = open_match.group("name")
        if tool_name not in allowed_tool_names:
            return None

        arguments: dict[str, Any] = {}
        parameter_position = open_match.end()
        close_match: re.Match[str] | None = None
        while parameter_position < len(body):
            close_match = _DSML_INVOKE_CLOSE_PATTERN.match(body, parameter_position)
            if close_match is not None:
                break
            parameter_match = _DSML_PARAMETER_PATTERN.match(
                body,
                parameter_position,
            )
            if parameter_match is None:
                return None
            parameter_name = parameter_match.group("name")
            if parameter_name in arguments:
                return None
            raw_value = parameter_match.group("value")
            if parameter_match.group("string") == "true":
                arguments[parameter_name] = raw_value
            else:
                try:
                    arguments[parameter_name] = json.loads(raw_value)
                except json.JSONDecodeError:
                    return None
            parameter_position = parameter_match.end()
        if close_match is None:
            return None

        calls.append(
            _RecoveredToolCall(
                name=tool_name,
                arguments=json.dumps(
                    arguments,
                    ensure_ascii=False,
                    separators=(",", ":"),
                ),
            )
        )
        position = close_match.end()

    return calls or None


def _plain_tool_candidate(
    text: str,
    *,
    allowed_tool_names: frozenset[str],
) -> bool:
    candidate = text.lstrip()
    for tool_name in allowed_tool_names:
        if not candidate.startswith(tool_name):
            continue
        remainder = candidate[len(tool_name) :].lstrip()
        if remainder.startswith("{"):
            return True
    return False


def _plain_tool_prefix_possible(
    text: str,
    *,
    allowed_tool_names: frozenset[str],
) -> bool:
    candidate = text.lstrip()
    if not candidate:
        return True
    for tool_name in allowed_tool_names:
        if tool_name.startswith(candidate):
            return True
        if candidate.startswith(tool_name):
            remainder = candidate[len(tool_name) :].lstrip()
            if not remainder or remainder.startswith("{"):
                return True
    return False


def _parse_plain_tool_call(
    text: str,
    *,
    allowed_tool_names: frozenset[str],
) -> _RecoveredToolCall | None:
    candidate = text.strip()
    matches: list[_RecoveredToolCall] = []
    decoder = json.JSONDecoder()
    for tool_name in allowed_tool_names:
        if not candidate.startswith(tool_name):
            continue
        remainder = candidate[len(tool_name) :].lstrip()
        if not remainder.startswith("{"):
            continue
        try:
            arguments, end = decoder.raw_decode(remainder)
        except json.JSONDecodeError:
            continue
        if not isinstance(arguments, dict) or remainder[end:].strip():
            continue
        matches.append(
            _RecoveredToolCall(
                name=tool_name,
                arguments=json.dumps(
                    arguments,
                    ensure_ascii=False,
                    separators=(",", ":"),
                ),
            )
        )
    return matches[0] if len(matches) == 1 else None


@dataclass
class _PlainToolContentDecoder:
    """Hold only an exact terminal tool-name/JSON candidate until EOF."""

    allowed_tool_names: frozenset[str]
    buffer: str = ""
    passthrough: bool = False
    saw_candidate: bool = False

    def feed(
        self,
        chunk: str,
        *,
        eof: bool = False,
    ) -> tuple[list[str], _RecoveredToolCall | None, bool]:
        if self.passthrough or not self.allowed_tool_names:
            return ([chunk] if chunk else []), None, False

        self.buffer += chunk
        self.saw_candidate = self.saw_candidate or _plain_tool_candidate(
            self.buffer,
            allowed_tool_names=self.allowed_tool_names,
        )
        if not eof and _plain_tool_prefix_possible(
            self.buffer,
            allowed_tool_names=self.allowed_tool_names,
        ):
            return [], None, False

        if eof:
            recovered = _parse_plain_tool_call(
                self.buffer,
                allowed_tool_names=self.allowed_tool_names,
            )
            if recovered is not None:
                self.buffer = ""
                return [], recovered, False
            if self.saw_candidate:
                self.buffer = ""
                return [], None, True

        visible = self.buffer
        self.buffer = ""
        self.passthrough = True
        return ([visible] if visible else []), None, False


async def _iter_sse_payloads(response: httpx.Response) -> AsyncGenerator[str, None]:
    decoder = _SSEDataDecoder()
    async for chunk in response.aiter_text():
        for payload in decoder.feed(chunk):
            yield payload
    for payload in decoder.feed("", eof=True):
        yield payload


def _provider_options(extra_body: Mapping[str, Any] | None) -> Mapping[str, Any]:
    if not isinstance(extra_body, Mapping):
        return {}
    raw = extra_body.get("provider_options")
    return raw if isinstance(raw, Mapping) else {}


def _thinking_enabled(extra_body: Mapping[str, Any] | None) -> bool:
    return _provider_options(extra_body).get("thinking") is not False


def _reasoning_effort(extra_body: Mapping[str, Any] | None) -> str | None:
    if not _thinking_enabled(extra_body):
        return None
    raw = _provider_options(extra_body).get("reasoning_effort")
    if not isinstance(raw, str):
        return None
    return _DEEPSEEK_REASONING_EFFORT_ALIASES.get(raw.strip().lower())


def _usage_reasoning_effort(extra_body: Mapping[str, Any] | None) -> str:
    if not _thinking_enabled(extra_body):
        return "none"
    return _reasoning_effort(extra_body) or "high"


@dataclass(frozen=True, slots=True)
class _JsonOutputContract:
    schema: dict[str, Any] | None
    name: str | None


def _json_output_contract(
    text: Mapping[str, Any] | None,
) -> _JsonOutputContract | None:
    if not isinstance(text, Mapping):
        return None
    raw_format = text.get("format")
    if not isinstance(raw_format, Mapping):
        return None
    format_type = raw_format.get("type")
    if format_type == "json_object":
        return _JsonOutputContract(schema=None, name=None)
    if format_type != "json_schema":
        return None
    raw_schema = raw_format.get("schema")
    if not isinstance(raw_schema, Mapping):
        raise ValueError("DeepSeek json_schema output requires an object schema")
    schema = copy.deepcopy(dict(raw_schema))
    try:
        Draft202012Validator.check_schema(schema)
    except SchemaError as exc:
        raise ValueError(f"Invalid DeepSeek output JSON Schema: {exc.message}") from exc
    raw_name = raw_format.get("name")
    name = raw_name.strip() if isinstance(raw_name, str) and raw_name.strip() else None
    return _JsonOutputContract(schema=schema, name=name)


def _json_example(schema: Mapping[str, Any] | None, *, depth: int = 0) -> Any:
    if schema is None or depth > 6:
        return {}
    if "example" in schema:
        return schema["example"]
    if "default" in schema:
        return schema["default"]
    enum = schema.get("enum")
    if isinstance(enum, list) and enum:
        return enum[0]
    schema_type = schema.get("type")
    if isinstance(schema_type, list):
        schema_type = next((value for value in schema_type if value != "null"), None)
    if schema_type == "object" or isinstance(schema.get("properties"), Mapping):
        properties = schema.get("properties")
        if not isinstance(properties, Mapping):
            return {}
        return {
            str(name): _json_example(value, depth=depth + 1)
            for name, value in properties.items()
            if isinstance(value, Mapping)
        }
    if schema_type == "array":
        items = schema.get("items")
        return (
            [_json_example(items, depth=depth + 1)]
            if isinstance(items, Mapping)
            else []
        )
    if schema_type in {"number", "integer"}:
        return 0
    if schema_type == "boolean":
        return False
    return ""


def _messages_with_json_contract(
    messages: list[dict[str, Any]],
    contract: _JsonOutputContract | None,
) -> list[dict[str, Any]]:
    if contract is None:
        return messages
    schema_json = (
        json.dumps(contract.schema, ensure_ascii=False, separators=(",", ":"))
        if contract.schema is not None
        else '{"type":"object"}'
    )
    example_json = json.dumps(
        _json_example(contract.schema),
        ensure_ascii=False,
        separators=(",", ":"),
    )
    name_clause = f" for contract {contract.name!r}" if contract.name else ""
    instruction = (
        f"Return exactly one JSON object{name_clause}. Do not use Markdown or prose. "
        f"The JSON must satisfy this JSON Schema: {schema_json}\n"
        f"Example JSON shape: {example_json}"
    )
    request_messages = copy.deepcopy(messages)
    insert_at = 0
    while (
        insert_at < len(request_messages)
        and request_messages[insert_at].get("role") == "system"
    ):
        insert_at += 1
    request_messages.insert(insert_at, {"role": "system", "content": instruction})
    return request_messages


def _validate_json_output(
    content: str,
    *,
    contract: _JsonOutputContract | None,
    finish_reason: str | None,
) -> None:
    if contract is None:
        return
    if finish_reason == "length":
        raise _DeepSeekOutputProtocolError(
            "DeepSeek JSON output was truncated by the token limit"
        )
    if not content.strip():
        raise _DeepSeekOutputProtocolError("DeepSeek JSON output was empty")
    try:
        payload = json.loads(content)
    except json.JSONDecodeError as exc:
        raise _DeepSeekOutputProtocolError(
            f"DeepSeek JSON output was invalid at offset {exc.pos}"
        ) from exc
    if not isinstance(payload, dict):
        raise _DeepSeekOutputProtocolError(
            "DeepSeek JSON output must be one JSON object"
        )
    if contract.schema is None:
        return
    try:
        Draft202012Validator(contract.schema).validate(payload)
    except ValidationError as exc:
        path = ".".join(str(part) for part in exc.absolute_path) or "<root>"
        raise _DeepSeekOutputProtocolError(
            f"DeepSeek JSON output violated schema at {path}: {exc.message}"
        ) from exc


_STRICT_UNSUPPORTED_SCHEMA_KEYS = frozenset(
    {
        "allOf",
        "contains",
        "dependentRequired",
        "dependentSchemas",
        "if",
        "maxItems",
        "maxLength",
        "minItems",
        "minLength",
        "not",
        "oneOf",
        "patternProperties",
        "prefixItems",
        "propertyNames",
        "then",
        "unevaluatedItems",
        "unevaluatedProperties",
    }
)
_STRICT_SUPPORTED_TYPES = frozenset(
    {"array", "boolean", "integer", "number", "object", "string"}
)


def _strict_schema_compatible(schema: object) -> bool:
    if not isinstance(schema, Mapping):
        return False
    if any(key in schema for key in _STRICT_UNSUPPORTED_SCHEMA_KEYS):
        return False
    schema_type = schema.get("type")
    if isinstance(schema_type, str) and schema_type not in _STRICT_SUPPORTED_TYPES:
        return False
    if isinstance(schema_type, list):
        return False
    properties = schema.get("properties")
    if schema_type == "object" or isinstance(properties, Mapping):
        if not isinstance(properties, Mapping):
            return False
        required = schema.get("required")
        if not isinstance(required, list) or set(required) != set(properties):
            return False
        if schema.get("additionalProperties") is not False:
            return False
        if not all(_strict_schema_compatible(value) for value in properties.values()):
            return False
    items = schema.get("items")
    if items is not None and not _strict_schema_compatible(items):
        return False
    any_of = schema.get("anyOf")
    if any_of is not None and (
        not isinstance(any_of, list)
        or not all(_strict_schema_compatible(value) for value in any_of)
    ):
        return False
    definitions = schema.get("$defs")
    return not (
        definitions is not None
        and (
            not isinstance(definitions, Mapping)
            or not all(
                _strict_schema_compatible(value) for value in definitions.values()
            )
        )
    )


def _provider_user_id(metadata: Mapping[str, Any] | None) -> str | None:
    """Return a stable, privacy-safe cache/safety isolation id."""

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


def _native_assistant_phase(
    data: Mapping[str, Any],
) -> AssistantMessagePhase | None:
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


def _raw_reasoning_text(data: Mapping[str, Any]) -> str:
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
        reasoning = delta.get("reasoning_content")
        if isinstance(reasoning, str) and reasoning:
            parts.append(reasoning)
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


@dataclass
class _DeepSeekState:
    messages: list[dict[str, Any]]

    def to_continuation_state(self) -> dict[str, Any]:
        return {
            "schema_version": _CONTINUATION_SCHEMA_VERSION,
            "provider": _CONTINUATION_PROVIDER,
            # DeepSeek V4 requires exact reasoning_content replay after every
            # assistant tool-call turn. This state is private runtime data.
            "messages": copy.deepcopy(self.messages),
        }

    @classmethod
    def from_continuation_state(cls, raw: dict[str, Any]) -> _DeepSeekState:
        # Version 1 omitted reasoning_content. It remains readable for
        # non-tool continuations created before the V4 adapter rollout.
        if raw.get("schema_version") not in {1, _CONTINUATION_SCHEMA_VERSION}:
            raise ValueError("Unsupported DeepSeek continuation schema version")
        if raw.get("provider") != _CONTINUATION_PROVIDER:
            raise ValueError("Continuation state belongs to a different provider")
        messages = raw.get("messages")
        if not isinstance(messages, list) or not all(
            isinstance(message, dict) for message in messages
        ):
            raise ValueError("DeepSeek continuation state is missing messages")
        return cls(messages=copy.deepcopy(messages))


@dataclass
class _AttemptObservation:
    provider_request_id: str
    provider_occurred_at: datetime


def _observe_background_attempt_task(task: asyncio.Task[None]) -> None:
    _uncertain_attempt_tasks.discard(task)
    if task.cancelled():
        return
    error = task.exception()
    if error is not None:
        logger.error(
            "deepseek_attempt_uncertain_persist_failed",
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


class DeepSeekResponsesClient:
    """Translate DeepSeek V4 chat completions into Vestry runtime events."""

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
        self._conversations: dict[str, _DeepSeekState] = {}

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
        return f"{self._base_url}/chat/completions"

    @staticmethod
    def _headers(api_key: str) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }

    def _tools_to_openai(
        self,
        tools: list[dict[str, Any]] | None,
        *,
        emit_profile: bool = True,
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
        if not declarations:
            return None
        tool_count = len(declarations)
        if tool_count > self._max_tools:
            raise ValueError(
                f"DeepSeek supports at most {self._max_tools} function tools; "
                f"received {tool_count}"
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
        strict_compatible_count = sum(
            int(_strict_schema_compatible(item["function"]["parameters"]))
            for item in declarations
        )
        if emit_profile:
            logger.info(
                "deepseek_tool_schema_profile",
                tool_count=tool_count,
                schema_bytes=schema_bytes,
                schema_byte_budget=self._tool_schema_max_bytes,
                strict_compatible_count=strict_compatible_count,
                strict_beta_enabled=False,
            )
        return declarations

    @staticmethod
    def _messages_to_deepseek(
        input_payload: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        messages = responses_input_to_openai_chat(input_payload)
        for message in messages:
            if (
                message.get("role") == "assistant"
                and message.get("tool_calls")
                and message.get("content") is None
            ):
                message["content"] = ""
        return messages

    def _state_for_turn(
        self,
        *,
        input_payload: Any,
        previous_response_id: str | None,
        continuation_state: dict[str, Any] | None,
    ) -> _DeepSeekState:
        if continuation_state is not None:
            state = _DeepSeekState.from_continuation_state(continuation_state)
            if isinstance(input_payload, list):
                state.messages.extend(self._messages_to_deepseek(input_payload))
            return state
        if previous_response_id and previous_response_id in self._conversations:
            # Borrow, then consume only after success so retry keeps the exact
            # tool/reasoning chain required by DeepSeek V4.
            state = copy.deepcopy(self._conversations[previous_response_id])
            if isinstance(input_payload, list):
                state.messages.extend(self._messages_to_deepseek(input_payload))
            return state
        if previous_response_id is not None:
            raise RuntimeError(
                "DeepSeek continuation state is unavailable for the prior response"
            )
        if not isinstance(input_payload, list):
            raise TypeError("DeepSeek expected list input on first turn")
        return _DeepSeekState(messages=self._messages_to_deepseek(input_payload))

    def _commit_conversation(
        self,
        *,
        response_id: str,
        state: _DeepSeekState,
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
        text: dict[str, Any] | None,
        tool_choice: Any | None,
        parallel_tool_calls: bool | None,
        metadata: Mapping[str, Any] | None,
        extra_body: Mapping[str, Any] | None,
    ) -> dict[str, Any]:
        thinking = _thinking_enabled(extra_body)
        json_contract = _json_output_contract(text)
        body: dict[str, Any] = {
            "model": model,
            "messages": _messages_with_json_contract(messages, json_contract),
            "stream": stream,
            "thinking": {"type": "enabled" if thinking else "disabled"},
        }
        if stream:
            body["stream_options"] = {"include_usage": True}
        openai_tools = self._tools_to_openai(tools)
        if openai_tools:
            body["tools"] = openai_tools
        effort = _reasoning_effort(extra_body)
        if effort is not None:
            body["reasoning_effort"] = effort
        # V4 thinking ignores sampling controls and rejects tool_choice.
        if not thinking:
            if temperature is not None:
                body["temperature"] = temperature
            if tool_choice is not None:
                body["tool_choice"] = tool_choice
        if max_output_tokens is not None:
            body["max_tokens"] = max_output_tokens
        if parallel_tool_calls is not None:
            body["parallel_tool_calls"] = parallel_tool_calls
        provider_user_id = _provider_user_id(metadata)
        if provider_user_id is not None:
            body["user_id"] = provider_user_id
        if json_contract is not None:
            # DeepSeek has JSON Object mode, not native json_schema output.
            # The schema is carried in the prompt and enforced locally.
            body["response_format"] = {"type": "json_object"}
        return body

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
        return message

    async def _create_non_stream(
        self,
        *,
        credential: MeteredProviderCredential,
        attempt: ProviderUsageAttempt,
        observation: _AttemptObservation,
        started_at: float,
        model: str,
        input_payload: Any,
        tools: list[dict[str, Any]] | None,
        previous_response_id: str | None,
        temperature: float | None,
        max_output_tokens: int | None,
        text: dict[str, Any] | None,
        tool_choice: Any | None,
        parallel_tool_calls: bool | None,
        metadata: dict[str, str] | None,
        extra_body: Mapping[str, Any] | None,
        continuation_state: dict[str, Any] | None,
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
        response = await self._get_http().post(
            self._url(),
            content=json.dumps(body, ensure_ascii=False),
            headers=self._headers(credential.api_key),
        )
        if response.status_code != 200:
            error = _deepseek_http_error(
                status_code=response.status_code,
                headers=response.headers,
                body=response.content,
            )
            if error.provider_request_id is not None:
                observation.provider_request_id = error.provider_request_id
            raise error
        payload = response.json()
        if not isinstance(payload, Mapping):
            raise RuntimeError("DeepSeek returned a non-object completion payload")
        provider_request_id = payload.get("id")
        if not isinstance(provider_request_id, str) or not provider_request_id.strip():
            provider_request_id = attempt.fallback_provider_request_id
        observation.provider_request_id = provider_request_id
        observation.provider_occurred_at = _provider_occurred_at(
            payload,
            fallback=attempt.request_started_at,
        )
        raw_usage = payload.get("usage")
        if not _has_billable_usage(raw_usage):
            raise _DeepSeekUsageMissingError(
                "DeepSeek completion omitted required prompt/completion token usage"
            )
        message = self._message_from_completion(payload)
        allowed_tool_names = frozenset(
            name
            for tool in tools or ()
            if isinstance((name := tool.get("name")), str) and name
        )
        content = message.get("content")
        content_text = content if isinstance(content, str) else ""
        native_tool_calls = message.get("tool_calls")
        rejected_plain_candidate = False
        if not native_tool_calls and _plain_tool_candidate(
            content_text,
            allowed_tool_names=allowed_tool_names,
        ):
            recovered = _parse_plain_tool_call(
                content_text,
                allowed_tool_names=allowed_tool_names,
            )
            if recovered is None:
                rejected_plain_candidate = True
            else:
                message["content"] = ""
                message["tool_calls"] = [
                    {
                        "id": f"call_plain_{uuid.uuid4().hex}",
                        "type": "function",
                        "function": {
                            "name": recovered.name,
                            "arguments": recovered.arguments,
                        },
                    }
                ]
                logger.warning(
                    "deepseek_plain_tool_call_recovered",
                    provider_request_id=observation.provider_request_id,
                    tool_name=recovered.name,
                    source="non_stream_content",
                )
        if (
            _thinking_enabled(extra_body)
            and message.get("tool_calls")
            and "reasoning_content" not in message
        ):
            message["reasoning_content"] = ""
        response_id = str(uuid.uuid4())
        usage = normalized_usage_dict(raw_usage)
        await record_ai_usage(
            provider="deepseek",
            model=model,
            usage=raw_usage,
            metadata=metadata,
            duration_ms=int((time.perf_counter() - started_at) * 1000),
            reasoning_effort=_usage_reasoning_effort(extra_body),
            provider_request_id=observation.provider_request_id,
            provider_account_id=credential.provider_account_id,
            provider_occurred_at=observation.provider_occurred_at,
            provider_attempt=attempt,
            strict_credit_receipt=True,
        )
        if rejected_plain_candidate:
            logger.warning(
                "deepseek_plain_tool_call_rejected",
                provider_request_id=observation.provider_request_id,
                source="non_stream_content",
            )
            raise _DeepSeekOutputProtocolError(
                "DeepSeek emitted an ambiguous plain-text tool call"
            )
        finish_reason = _finish_reason(payload)
        if finish_reason in _DEEPSEEK_ERROR_FINISH_REASONS:
            raise _DeepSeekTerminalCompletionError(finish_reason)
        content = message.get("content")
        content_text = content if isinstance(content, str) else ""
        _validate_json_output(
            content_text,
            contract=_json_output_contract(text),
            finish_reason=finish_reason,
        )
        state.messages.append(message)
        self._commit_conversation(
            response_id=response_id,
            state=state,
            previous_response_id=previous_response_id,
        )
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
            "usage": usage,
            "usage_metadata": raw_usage or {},
            "continuation_state": state.to_continuation_state(),
            "_provider_request_id": observation.provider_request_id,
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
        credential = self._require_enabled()
        _ = (include, reasoning, instructions)
        raw_tools = list(tools) if tools is not None else None
        # Reject local request-contract defects before opening a billable attempt.
        self._tools_to_openai(raw_tools, emit_profile=False)
        _json_output_contract(text)
        if not stream:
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
                    return await self._create_non_stream(
                        credential=credential,
                        attempt=attempt,
                        observation=observation,
                        started_at=time.perf_counter(),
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
                except BaseException as exc:
                    if not _error_usage_recorded(exc):
                        await _preserve_uncertain_attempt(
                            attempt,
                            exc,
                            provider_request_id=observation.provider_request_id,
                            provider_occurred_at=observation.provider_occurred_at,
                        )
                    max_attempts = getattr(exc, "max_attempts", 3)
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
        return self._stream_turn(
            credential=credential,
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
        credential: MeteredProviderCredential,
        model: str,
        metadata: dict[str, str] | None,
        **kwargs: Any,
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
                metadata=metadata,
                **kwargs,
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
        input_payload: Any,
        tools: list[dict[str, Any]] | None,
        previous_response_id: str | None,
        temperature: float | None,
        max_output_tokens: int | None,
        text: dict[str, Any] | None,
        tool_choice: Any | None,
        parallel_tool_calls: bool | None,
        max_tool_calls: int | None,
        metadata: dict[str, str] | None,
        extra_body: Mapping[str, Any] | None,
        continuation_state: dict[str, Any] | None,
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
        assistant_content = ""
        assistant_reasoning_content = ""
        assistant_phase: AssistantMessagePhase | None = None
        assistant_started = False
        assistant_item_id = f"deepseek_message_{response_id}_0"
        reasoning_started = False
        tool_buffers = StreamingToolCallBuffers()
        allowed_tool_names = frozenset(
            name
            for tool in tools or ()
            if isinstance((name := tool.get("name")), str) and name
        )
        content_decoder = _DSMLContentDecoder(allowed_tool_names)
        plain_content_decoder = _PlainToolContentDecoder(allowed_tool_names)
        reasoning_decoder = _DSMLContentDecoder(allowed_tool_names)
        emitted_tool_calls = 0
        canonical_tool_calls: list[ResponseToolCall] = []
        source_call_counts: dict[str, dict[tuple[str, str], int]] = {}
        canonical_call_counts: dict[tuple[str, str], int] = {}
        recovered_sources: set[str] = set()
        mirrored_call_count = 0
        usage = {
            "input_tokens": 0,
            "cached_input_tokens": 0,
            "output_tokens": 0,
            "reasoning_tokens": 0,
        }
        usage_reported = False
        active_context_tokens: int | None = None
        finish_reason: str | None = None

        def admit_tool_call(
            *,
            source: str,
            call_id: str | None,
            name: str,
            arguments: str,
        ) -> ResponseToolCall | None:
            nonlocal emitted_tool_calls, mirrored_call_count, finish_reason
            key = _tool_call_key(name, arguments)
            counts = source_call_counts.setdefault(source, {})
            source_count = counts.get(key, 0) + 1
            counts[key] = source_count
            if source_count <= canonical_call_counts.get(key, 0):
                mirrored_call_count += 1
                return None
            if max_tool_calls is not None and emitted_tool_calls >= max_tool_calls:
                return None
            canonical_call_counts[key] = source_count
            emitted_tool_calls += 1
            if source != "native":
                recovered_sources.add(source)
                finish_reason = "tool_calls"
            event = ResponseToolCall(
                call_id=(
                    call_id or f"call_recovered_{response_id}_{emitted_tool_calls}"
                ),
                tool_name=name,
                arguments=arguments,
                item_id=f"deepseek_tool_{response_id}_{emitted_tool_calls}",
                output_index=emitted_tool_calls,
            )
            canonical_tool_calls.append(event)
            return event

        async def emit_content_chunks(
            chunks: Iterable[str],
            *,
            phase: AssistantMessagePhase | None,
        ) -> AsyncGenerator[ResponseStreamEvent, None]:
            nonlocal assistant_content, assistant_phase, assistant_started
            for visible_chunk in chunks:
                assistant_content += visible_chunk
                if phase is None:
                    yield ResponseTextDelta(text=visible_chunk)
                    continue
                assistant_phase = assistant_phase or phase
                if not assistant_started:
                    assistant_started = True
                    yield ResponseAssistantMessageStart(
                        item_id=assistant_item_id,
                        phase=assistant_phase,
                        output_index=0,
                    )
                yield ResponseAssistantMessageDelta(
                    item_id=assistant_item_id,
                    phase=assistant_phase,
                    text=visible_chunk,
                    output_index=0,
                )

        logger.info(
            "deepseek_stream_start",
            model=model,
            messages_len=len(state.messages),
            has_tools=bool(tools),
            thinking=_thinking_enabled(extra_body),
        )
        async with self._get_http().stream(
            "POST",
            self._url(),
            content=json.dumps(body, ensure_ascii=False),
            headers=self._headers(credential.api_key),
        ) as response:
            run_id = run_id_from_metadata(metadata)
            if run_id is not None:
                run_latency_registry.mark(
                    run_id,
                    "provider_headers",
                    attributes={"provider": "deepseek", "model": model},
                )
            if response.status_code != 200:
                error_body_parts: list[bytes] = []
                retained_error_bytes = 0
                async for chunk in response.aiter_bytes():
                    remaining = _DEEPSEEK_ERROR_BODY_MAX_BYTES - retained_error_bytes
                    if remaining <= 0:
                        break
                    retained = chunk[:remaining]
                    error_body_parts.append(retained)
                    retained_error_bytes += len(retained)
                error = _deepseek_http_error(
                    status_code=response.status_code,
                    headers=response.headers,
                    body=b"".join(error_body_parts),
                )
                if error.provider_request_id is not None:
                    observation.provider_request_id = error.provider_request_id
                raise error

            provider_byte_observed = False
            async for payload in _iter_sse_payloads(response):
                if not provider_byte_observed:
                    provider_byte_observed = True
                    if run_id is not None:
                        run_latency_registry.mark(
                            run_id,
                            "first_provider_byte",
                            attributes={"provider": "deepseek", "model": model},
                        )
                if payload == "[DONE]":
                    continue
                try:
                    data = json.loads(payload)
                except json.JSONDecodeError:
                    logger.warning(
                        "deepseek_invalid_sse_chunk",
                        preview=payload[:200],
                    )
                    continue
                if not isinstance(data, Mapping):
                    continue

                native_request_id = data.get("id")
                if isinstance(native_request_id, str) and native_request_id.strip():
                    observation.provider_request_id = native_request_id.strip()
                observation.provider_occurred_at = _provider_occurred_at(
                    data,
                    fallback=observation.provider_occurred_at,
                )
                finish_reason = _finish_reason(data) or finish_reason
                raw_usage = data.get("usage")
                if _has_billable_usage(raw_usage):
                    usage.update(normalized_usage_dict(raw_usage))
                    usage_reported = True
                    active_context_tokens = reported_active_context_tokens(raw_usage)

                reasoning_text = _raw_reasoning_text(data)
                if reasoning_text:
                    reasoning_chunks, reasoning_calls = reasoning_decoder.feed(
                        reasoning_text
                    )
                    for reasoning_chunk in reasoning_chunks:
                        assistant_reasoning_content += reasoning_chunk
                        if not reasoning_started:
                            reasoning_started = True
                            yield ResponseReasoningUpdate(reasoning_tokens=0)
                        yield ResponseReasoningDelta(text=reasoning_chunk)
                    for recovered in reasoning_calls:
                        event = admit_tool_call(
                            source="reasoning_content",
                            call_id=None,
                            name=recovered.name,
                            arguments=recovered.arguments,
                        )
                        if event is not None:
                            yield event

                choices = data.get("choices")
                if not isinstance(choices, list):
                    continue
                native_phase = _native_assistant_phase(data)
                for choice in choices:
                    if not isinstance(choice, Mapping):
                        continue
                    delta = choice.get("delta")
                    if not isinstance(delta, Mapping):
                        continue
                    content = delta.get("content")
                    if isinstance(content, str) and content:
                        content_chunks, content_calls = content_decoder.feed(content)
                        for content_chunk in content_chunks:
                            visible_chunks, _, _ = plain_content_decoder.feed(
                                content_chunk
                            )
                            async for visible_event in emit_content_chunks(
                                visible_chunks,
                                phase=native_phase,
                            ):
                                yield visible_event
                        for recovered in content_calls:
                            event = admit_tool_call(
                                source="content",
                                call_id=None,
                                name=recovered.name,
                                arguments=recovered.arguments,
                            )
                            if event is not None:
                                yield event
                    raw_tool_calls = delta.get("tool_calls")
                    if isinstance(raw_tool_calls, list):
                        for raw_tool_call in raw_tool_calls:
                            if isinstance(raw_tool_call, Mapping):
                                tool_buffers.apply_delta(raw_tool_call)
                        for call_id, name, arguments in tool_buffers.pop_completed(
                            max_tool_calls=(
                                None
                                if max_tool_calls is None
                                else max(0, max_tool_calls - emitted_tool_calls)
                            )
                        ):
                            event = admit_tool_call(
                                source="native",
                                call_id=call_id,
                                name=name,
                                arguments=arguments,
                            )
                            if event is not None:
                                yield event

        final_reasoning_chunks, final_reasoning_calls = reasoning_decoder.feed(
            "",
            eof=True,
        )
        for reasoning_chunk in final_reasoning_chunks:
            assistant_reasoning_content += reasoning_chunk
            if not reasoning_started:
                reasoning_started = True
                yield ResponseReasoningUpdate(reasoning_tokens=0)
            yield ResponseReasoningDelta(text=reasoning_chunk)
        for recovered in final_reasoning_calls:
            event = admit_tool_call(
                source="reasoning_content",
                call_id=None,
                name=recovered.name,
                arguments=recovered.arguments,
            )
            if event is not None:
                yield event

        final_content_chunks, final_content_calls = content_decoder.feed("", eof=True)
        for content_chunk in final_content_chunks:
            visible_chunks, _, _ = plain_content_decoder.feed(content_chunk)
            async for visible_event in emit_content_chunks(
                visible_chunks,
                phase=assistant_phase,
            ):
                yield visible_event
        for recovered in final_content_calls:
            event = admit_tool_call(
                source="content",
                call_id=None,
                name=recovered.name,
                arguments=recovered.arguments,
            )
            if event is not None:
                yield event
        (
            final_plain_chunks,
            plain_recovered,
            plain_candidate_rejected,
        ) = plain_content_decoder.feed("", eof=True)
        async for visible_event in emit_content_chunks(
            final_plain_chunks,
            phase=assistant_phase,
        ):
            yield visible_event

        if plain_recovered is not None:
            event = admit_tool_call(
                source="plain_content",
                call_id=None,
                name=plain_recovered.name,
                arguments=plain_recovered.arguments,
            )
            if event is not None:
                yield event
            logger.warning(
                "deepseek_plain_tool_call_recovered",
                response_id=response_id,
                provider_request_id=observation.provider_request_id,
                tool_name=plain_recovered.name,
                source="stream_content",
            )
        if canonical_tool_calls:
            finish_reason = "tool_calls"
        if recovered_sources:
            logger.warning(
                "deepseek_tool_calls_recovered",
                response_id=response_id,
                count=sum(
                    1
                    for call in canonical_tool_calls
                    if call.call_id.startswith("call_recovered_")
                ),
                sources=sorted(recovered_sources),
            )
        if mirrored_call_count:
            logger.info(
                "deepseek_dsml_tool_calls_deduplicated",
                response_id=response_id,
                mirrored_count=mirrored_call_count,
            )

        rejected_dsml_sources: list[str] = []
        for source, decoder in (
            ("content", content_decoder),
            ("reasoning_content", reasoning_decoder),
        ):
            if decoder.candidate_invalid or (
                decoder.saw_candidate and not decoder.candidate_closed
            ):
                rejected_dsml_sources.append(source)
                logger.warning(
                    "deepseek_dsml_candidate_rejected",
                    response_id=response_id,
                    source=source,
                )

        for call_id, name, arguments in tool_buffers.pop_completed(
            max_tool_calls=(
                None
                if max_tool_calls is None
                else max(0, max_tool_calls - emitted_tool_calls)
            )
        ):
            event = admit_tool_call(
                source="native",
                call_id=call_id,
                name=name,
                arguments=arguments,
            )
            if event is not None:
                yield event
        if assistant_phase is not None:
            yield ResponseAssistantMessageDone(
                item_id=assistant_item_id,
                phase=assistant_phase,
                text=assistant_content,
                output_index=0,
            )
        if reasoning_started and usage["reasoning_tokens"] > 0:
            yield ResponseReasoningUpdate(reasoning_tokens=usage["reasoning_tokens"])

        if not usage_reported:
            raise _DeepSeekUsageMissingError(
                "DeepSeek stream omitted required prompt/completion token usage"
            )

        assistant_message: dict[str, Any] = {
            "role": "assistant",
            # DeepSeek compatibility tables require non-null assistant content
            # on tool-call turns even when no visible text was produced.
            "content": assistant_content or "",
        }
        assistant_tool_calls = [
            {
                "id": call.call_id,
                "type": "function",
                "function": {
                    "name": call.tool_name,
                    "arguments": call.arguments,
                },
            }
            for call in canonical_tool_calls
        ]
        if assistant_reasoning_content or (
            _thinking_enabled(extra_body) and assistant_tool_calls
        ):
            assistant_message["reasoning_content"] = assistant_reasoning_content
        if assistant_tool_calls:
            assistant_message["tool_calls"] = assistant_tool_calls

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
        if rejected_dsml_sources:
            raise _DeepSeekOutputProtocolError(
                "DeepSeek emitted an invalid DSML tool-call block"
            )
        if finish_reason == "tool_calls" and not assistant_tool_calls:
            raise _DeepSeekOutputProtocolError(
                "DeepSeek finished with tool_calls without a complete valid tool call"
            )
        if plain_candidate_rejected:
            logger.warning(
                "deepseek_plain_tool_call_rejected",
                response_id=response_id,
                provider_request_id=observation.provider_request_id,
                source="stream_content",
            )
            raise _DeepSeekOutputProtocolError(
                "DeepSeek emitted an ambiguous plain-text tool call"
            )
        _validate_json_output(
            assistant_content,
            contract=_json_output_contract(text),
            finish_reason=finish_reason,
        )
        state.messages.append(assistant_message)

        self._commit_conversation(
            response_id=response_id,
            state=state,
            previous_response_id=previous_response_id,
        )
        logger.info(
            "deepseek_stream_end",
            response_id=response_id,
            provider_request_id=observation.provider_request_id,
            tool_calls=len(assistant_tool_calls),
            finish_reason=finish_reason,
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


__all__ = ["DeepSeekHTTPError", "DeepSeekResponsesClient"]
