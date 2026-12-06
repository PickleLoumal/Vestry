"""
Gemini Responses-compatible client.

Implements the same duck-type interface as XAIResponsesClient so that
ModelToolLoop can use either client transparently.

Key differences from xAI:
- Gemini API is stateless; multi-turn context is managed client-side.
- With `includeThoughts: true`, text parts marked `thought: true` carry summaries.
- Thought signatures must be preserved across tool-calling turns.
"""

from __future__ import annotations

import copy
import json
import time
import uuid
from collections.abc import AsyncGenerator, Iterable
from dataclasses import dataclass, field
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
    inference_unavailable_error,
)
from vestry.infrastructure.clients.response_turn_adapter import (
    responses_input_to_gemini,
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
    ResponseWebSearchAction,
    ResponseWebSearchActivity,
    ResponseWebSearchSource,
    merge_web_search_query,
    merge_web_search_source,
)
from vestry.logging import get_logger
from vestry.runtime.provider_credentials import resolve_provider_api_key
from vestry.runtime.provider_tool_projection import (
    project_provider_tools,
    requires_gemini_json_schema,
    sanitize_gemini_schema,
)
from vestry.runtime.run_latency import run_id_from_metadata, run_latency_registry

logger = get_logger(__name__)

_GOOGLE_AI_BASE = "https://generativelanguage.googleapis.com/v1beta"
_NATIVE_GEMINI_SEARCH_TOOL_NAMES = frozenset({"google_search", "googleSearch"})
_GEMINI_3X_STREAM_MAX_OUTPUT_TOKEN_FLOOR = 16_384
_CONTINUATION_SCHEMA_VERSION = 1
_CONTINUATION_PROVIDER = "gemini"

_GEMINI_FUNCTION_CALLING_MODES = {
    "none": "NONE",
    "auto": "AUTO",
    "required": "ANY",
}


def _is_gemini_3x(model: str) -> bool:
    return "gemini-3" in model.lower()


def _should_omit_sampling_params(model: str) -> bool:
    # Gemini 3.x reasoning models are tuned for default sampling; Google
    # recommends omitting temperature/top_p/top_k instead of overriding them.
    return _is_gemini_3x(model)


def _stream_max_output_tokens(model: str, requested: int | None) -> int | None:
    if requested is None:
        return None
    if _is_gemini_3x(model):
        # Gemini counts thinking tokens against maxOutputTokens. The previous
        # 4k cap left only ~150 answer tokens after a deep thinking pass.
        return max(requested, _GEMINI_3X_STREAM_MAX_OUTPUT_TOKEN_FLOOR)
    return requested


def _function_calling_config(tool_choice: Any | None) -> dict[str, str] | None:
    if tool_choice is None:
        return None
    if not isinstance(tool_choice, str):
        raise ValueError("Gemini tool_choice must be none, auto, or required")
    mode = _GEMINI_FUNCTION_CALLING_MODES.get(tool_choice.strip().lower())
    if mode is None:
        raise ValueError("Gemini tool_choice must be none, auto, or required")
    return {"mode": mode}


def _apply_function_calling_mode(
    tools: list[dict[str, Any]] | None,
    function_calling_config: dict[str, str] | None,
) -> list[dict[str, Any]] | None:
    if function_calling_config != {"mode": "NONE"}:
        return tools
    function_declarations = [
        tool for tool in tools or () if "functionDeclarations" in tool
    ]
    return function_declarations or None


def _native_assistant_phase(data: dict[str, Any]) -> AssistantMessagePhase | None:
    """Read a native visible-message phase when a compatible endpoint sends one."""
    for candidate in data.get("candidates") or []:
        if not isinstance(candidate, dict):
            continue
        content = candidate.get("content") or {}
        if not isinstance(content, dict):
            continue
        content_phase = native_message_phase(content.get("phase"))
        if content_phase is not None:
            return content_phase
        for part in content.get("parts") or []:
            if not isinstance(part, dict) or part.get("thought"):
                continue
            if "text" not in part:
                continue
            part_phase = native_message_phase(part.get("phase"))
            if part_phase is not None:
                return part_phase
    return None


def _typed_assistant_turn_events(
    *,
    response_id: str,
    buffered_events: list[tuple[ResponseStreamEvent, AssistantMessagePhase | None]],
) -> list[ResponseStreamEvent]:
    """Preserve Gemini's native optional assistant phase on one item lifecycle."""
    native_phase = next(
        (
            phase
            for event, phase in buffered_events
            if isinstance(event, ResponseAssistantMessageDelta) and phase is not None
        ),
        None,
    )
    phase = native_phase
    assistant_item_id = f"gemini_message_{response_id}_0"
    assistant_output_index: int | None = None
    assistant_text_parts: list[str] = []
    next_output_index = 0
    results: list[ResponseStreamEvent] = []

    for event, _ in buffered_events:
        if isinstance(event, ResponseAssistantMessageDelta):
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
                    item_id=(
                        event.item_id or f"gemini_tool_{response_id}_{output_index}"
                    ),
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


def _coerce_gemini_usage(usage_meta: dict[str, Any] | None) -> dict[str, int]:
    return normalized_usage_dict(usage_meta)


@dataclass(slots=True)
class _WebSearchAggregate:
    sources: dict[str, ResponseWebSearchSource]
    queries: dict[str, None]
    observed: bool = False
    started: bool = False

    # Streaming grounding indices address the entire candidate, including
    # non-web chunks and chunks delivered in earlier events.
    chunk_urls: list[str | None] = field(default_factory=list)
    supports: list[tuple[dict[str, Any], int]] = field(default_factory=list)

    def annotated_message(self, parts: list[dict], item_id: str) -> tuple[dict, ...]:
        visible = [part.get("text", "") if not part.get("thought") else "" for part in parts]
        text = "".join(visible)
        annotations = {}
        for segment, chunk_index in self.supports:
            if not 0 <= chunk_index < len(self.chunk_urls):
                continue
            url = self.chunk_urls[chunk_index]
            if not url:
                continue
            start, end = segment.get("startIndex", 0), segment.get("endIndex")
            index = segment.get("partIndex", 0)
            if type(index) is not int or not 0 <= index < len(parts):
                continue
            if type(start) is not int or type(end) is not int or not 0 <= start < end:
                continue
            quote = segment.get("text")
            # Offsets are UTF-8 byte offsets. Stream chunks can split one
            # logical text part. Validate the quote before mapping across chunks.
            candidates = [(visible[index], sum(map(len, visible[:index])))]
            if index == 0 and quote and len(parts) > 1:
                candidates.append((text, 0))
            for value, offset in candidates:
                data = value.encode("utf-8")
                if end > len(data):
                    continue
                try:
                    before = data[:start].decode("utf-8")
                    selected = data[start:end].decode("utf-8")
                except UnicodeDecodeError:
                    continue
                if quote is not None and quote != selected:
                    continue
                left = offset + len(before)
                right = left + len(selected)
                annotations[left, right, url] = dict(type="url_citation", url=url,
                                                      start_index=left, end_index=right)
                break
        if not annotations:
            return ()
        return ({"type": "message", "id": item_id, "role": "assistant", "content": [
            {"type": "output_text", "text": text, "annotations": list(annotations.values())}
        ]},)

    def add_query(self, value: Any) -> None:
        self.observed = merge_web_search_query(self.queries, value) or self.observed


def _collect_grounding_sources(
    grounding_metadata: dict[str, Any] | None,
    aggregate: _WebSearchAggregate,
) -> None:
    if not isinstance(grounding_metadata, dict):
        return
    queries = grounding_metadata.get("webSearchQueries")
    if isinstance(queries, list):
        for query in queries:
            aggregate.add_query(query)
    chunks = grounding_metadata.get("groundingChunks")
    for chunk in chunks if isinstance(chunks, list) else ():
        web = chunk.get("web") if isinstance(chunk, dict) else None
        url = web.get("uri") or web.get("url") if isinstance(web, dict) else None
        if isinstance(url, str):
            captured = merge_web_search_source(aggregate.sources, url=url, title=web.get("title"))
            aggregate.observed = aggregate.observed or captured
        aggregate.chunk_urls.append(url if isinstance(url, str) and url in aggregate.sources else None)

    for support in grounding_metadata.get("groundingSupports") or ():
        if not isinstance(support, dict) or not isinstance(support.get("segment"), dict):
            continue
        indices = support.get("groundingChunkIndices")
        if not isinstance(indices, list):
            continue
        for index in indices:
            if type(index) is int and index >= 0:
                aggregate.supports.append((support["segment"], index))


class _ConversationState:
    """Tracks multi-turn conversation context for Gemini's stateless API."""

    __slots__ = ("contents", "pending_function_calls", "system_instruction")

    def __init__(
        self,
        system_instruction: dict[str, Any] | None,
        contents: list[dict[str, Any]],
    ) -> None:
        self.system_instruction = system_instruction
        self.contents = contents
        self.pending_function_calls: list[dict[str, str]] = []

    def to_continuation_state(self) -> dict[str, Any]:
        return {
            "schema_version": _CONTINUATION_SCHEMA_VERSION,
            "provider": _CONTINUATION_PROVIDER,
            "system_instruction": copy.deepcopy(self.system_instruction),
            # Gemini requires every model Part, including thought text and its
            # signature, to be replayed byte-for-byte and in its original
            # position during function-calling continuation. This envelope is
            # private provider state and must never be projected into history.
            "contents": copy.deepcopy(self.contents),
            "pending_function_calls": copy.deepcopy(self.pending_function_calls),
        }

    @classmethod
    def from_continuation_state(cls, raw: dict[str, Any]) -> _ConversationState:
        if raw.get("schema_version") != _CONTINUATION_SCHEMA_VERSION:
            raise ValueError("Unsupported Gemini continuation schema version")
        if raw.get("provider") != _CONTINUATION_PROVIDER:
            raise ValueError("Continuation state belongs to a different provider")
        contents = raw.get("contents")
        system_instruction = raw.get("system_instruction")
        pending_calls = raw.get("pending_function_calls")
        if not isinstance(contents, list) or not all(
            isinstance(item, dict) for item in contents
        ):
            raise ValueError("Gemini continuation state is missing contents")
        if system_instruction is not None and not isinstance(system_instruction, dict):
            raise ValueError("Gemini continuation system instruction is invalid")
        state = cls(copy.deepcopy(system_instruction), copy.deepcopy(contents))
        if isinstance(pending_calls, list):
            state.pending_function_calls = [
                {str(key): str(value) for key, value in item.items()}
                for item in pending_calls
                if isinstance(item, dict)
            ]
        return state


class GeminiResponsesClient:
    def __init__(
        self,
        *,
        api_key: str | None = None,
        base_url: str | None = None,
        timeout: int = 300,
    ) -> None:
        self._explicit_api_key = api_key
        resolved_base = base_url or settings.gemini_base_url or _GOOGLE_AI_BASE
        self._base_url = resolved_base.rstrip("/")
        self._use_vertex = "aiplatform.googleapis.com" in self._base_url
        self._timeout = timeout
        self._http: httpx.AsyncClient | None = None
        self._conversations: dict[str, _ConversationState] = {}

    @property
    def enabled(self) -> bool:
        return bool(self._api_key())

    @property
    def tool_projection_variant(self) -> str:
        return "vertex" if self._use_vertex else "generative_language"

    def _api_key(self) -> str | None:
        return resolve_provider_api_key(
            "gemini",
            explicit=self._explicit_api_key,
            deployment_fallback=settings.gemini_api_key,
        )

    def _require_enabled(self) -> None:
        if not self.enabled:
            raise inference_unavailable_error(
                RuntimeError(
                    "Gemini API not configured. Set GEMINI_API_KEY in config/.env.local"
                )
            )

    def _get_http(self) -> httpx.AsyncClient:
        if self._http is None or self._http.is_closed:
            self._http = inference_http_client(
                "gemini",
                timeout=httpx.Timeout(self._timeout, connect=30),
            )
        return self._http

    async def prewarm_transport(self) -> None:
        """Open the reusable provider HTTP/TLS connection without a model call."""

        if not self.enabled:
            return
        response = await self._get_http().head(
            self._base_url,
            headers={"x-goog-api-key": self._api_key() or ""},
            timeout=httpx.Timeout(5.0, connect=5.0),
        )
        await response.aread()

    # ------------------------------------------------------------------
    # Format converters
    # ------------------------------------------------------------------

    @staticmethod
    def _messages_to_gemini(
        messages: list[dict[str, Any]],
    ) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
        return responses_input_to_gemini(messages)

    @staticmethod
    def _sanitize_schema(schema: dict[str, Any]) -> dict[str, Any]:
        return sanitize_gemini_schema(schema)

    @staticmethod
    def _requires_parameters_json_schema(schema: object) -> bool:
        return requires_gemini_json_schema(schema)

    def _tools_to_gemini(
        self,
        tools: list[dict[str, Any]] | None,
    ) -> list[dict[str, Any]] | None:
        if not tools:
            return None
        projected = project_provider_tools(
            "gemini",
            tools,
            gemini_vertex=self._use_vertex,
        ).mutable_declarations()
        return projected or None

    def _request_tools(
        self,
        tools: list[dict[str, Any]] | None,
        tool_choice: Any | None,
    ) -> dict[str, Any]:
        function_calling_config = _function_calling_config(tool_choice)
        gemini_tools = _apply_function_calling_mode(
            self._tools_to_gemini(tools),
            function_calling_config,
        )

        body: dict[str, Any] = {}
        if gemini_tools:
            body["tools"] = gemini_tools
            tool_config: dict[str, Any] = {}
            has_google_search = any(
                "google_search" in tool or "googleSearch" in tool
                for tool in gemini_tools
            )
            has_function_declarations = any(
                "functionDeclarations" in tool for tool in gemini_tools
            )
            if has_google_search and has_function_declarations and not self._use_vertex:
                tool_config["includeServerSideToolInvocations"] = True
            if function_calling_config is not None:
                tool_config["functionCallingConfig"] = function_calling_config
            if tool_config:
                body["toolConfig"] = tool_config
        return body

    @staticmethod
    def _structured_response_schema(
        text: dict[str, Any] | None,
    ) -> dict[str, Any] | None:
        if not isinstance(text, dict):
            return None
        fmt = text.get("format")
        if not isinstance(fmt, dict) or fmt.get("type") != "json_schema":
            return None
        schema = fmt.get("schema")
        if not isinstance(schema, dict):
            return None
        return dict(schema)

    @staticmethod
    def _extract_non_stream_text(payload: dict[str, Any]) -> str:
        parts: list[str] = []
        for candidate in payload.get("candidates") or []:
            if not isinstance(candidate, dict):
                continue
            content = candidate.get("content") or {}
            if not isinstance(content, dict):
                continue
            for part in content.get("parts") or []:
                if not isinstance(part, dict):
                    continue
                text = part.get("text")
                if not part.get("thought") and isinstance(text, str) and text:
                    parts.append(text)
        return "".join(parts).strip()

    @staticmethod
    def _responses_shape_from_generate_content(
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        text = GeminiResponsesClient._extract_non_stream_text(payload)
        usage = _coerce_gemini_usage(payload.get("usageMetadata"))
        return {
            "output": [
                {
                    "type": "message",
                    "content": [{"type": "output_text", "text": text}],
                }
            ],
            "usage": usage,
            "usage_metadata": payload.get("usageMetadata") or {},
        }

    @staticmethod
    def _structured_output_thinking_config(model: str) -> dict[str, Any]:
        normalized = model.lower()
        if _is_gemini_3x(normalized):
            level = "minimal" if "flash" in normalized else "low"
            return {"thinkingLevel": level}
        return {"thinkingBudget": 0}

    @staticmethod
    def _stream_thinking_config(model: str) -> dict[str, Any]:
        normalized = model.lower()
        if _is_gemini_3x(normalized):
            return {"includeThoughts": True, "thinkingLevel": "medium"}
        return {"includeThoughts": True}

    def _tool_outputs_to_gemini(
        self,
        outputs: list[dict[str, Any]],
        state: _ConversationState,
    ) -> list[dict[str, Any]]:
        call_id_to_call = {fc["call_id"]: fc for fc in state.pending_function_calls}
        parts: list[dict[str, Any]] = []
        for output in outputs:
            call_id = output.get("call_id", "")
            raw = output.get("output", "")
            pending_call = call_id_to_call.get(call_id, {})
            name = pending_call.get("name", "unknown")
            try:
                resp_data = json.loads(raw) if isinstance(raw, str) else raw
            except json.JSONDecodeError:
                resp_data = {"result": raw}
            if not isinstance(resp_data, dict):
                resp_data = {"result": resp_data}
            function_response = {"name": name, "response": resp_data}
            if gemini_id := pending_call.get("gemini_id"):
                function_response["id"] = gemini_id
            parts.append({"functionResponse": function_response})
        return parts

    @staticmethod
    def _resolve_max_function_calls(
        *,
        parallel_tool_calls: bool | None,
        max_tool_calls: int | None,
    ) -> int | None:
        resolved_limit = (
            max_tool_calls
            if isinstance(max_tool_calls, int) and max_tool_calls > 0
            else None
        )
        if parallel_tool_calls is False:
            return 1 if resolved_limit is None else min(resolved_limit, 1)
        return resolved_limit

    # ------------------------------------------------------------------
    # Public interface (duck-types XAIResponsesClient.create)
    # ------------------------------------------------------------------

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
        _ = (include, reasoning, extra_body)
        raw_tools = list(tools) if tools is not None else None
        started_at = time.perf_counter()
        if not stream:
            response = await self._create_non_stream(
                model=model,
                input=input,
                tools=raw_tools,
                previous_response_id=previous_response_id,
                instructions=instructions,
                temperature=temperature,
                max_output_tokens=max_output_tokens,
                text=text,
                tool_choice=tool_choice,
            )
            await record_ai_usage(
                provider="gemini",
                model=model,
                usage=response.get("usage_metadata") or response.get("usage"),
                metadata=metadata,
                duration_ms=int((time.perf_counter() - started_at) * 1000),
            )
            return response
        return self._stream_sse(
            model=model,
            input=input,
            tools=raw_tools,
            previous_response_id=previous_response_id,
            instructions=instructions,
            temperature=temperature,
            max_output_tokens=max_output_tokens,
            parallel_tool_calls=parallel_tool_calls,
            max_tool_calls=max_tool_calls,
            tool_choice=tool_choice,
            continuation_state=continuation_state,
            metadata=metadata,
            started_at=started_at,
        )

    async def _create_non_stream(
        self,
        *,
        model: str,
        input: Any,
        tools: list[dict[str, Any]] | None,
        previous_response_id: str | None,
        instructions: str | None,
        temperature: float | None,
        max_output_tokens: int | None,
        text: dict[str, Any] | None,
        tool_choice: Any | None,
    ) -> dict[str, Any]:
        if previous_response_id is not None:
            raise NotImplementedError(
                "Non-streaming Gemini create does not support previous_response_id"
            )
        system_instruction, contents = self._messages_to_gemini(input)
        if instructions:
            instruction_part = {"text": instructions}
            if system_instruction is None:
                system_instruction = {"parts": [instruction_part]}
            else:
                system_instruction.setdefault("parts", []).append(instruction_part)
        body: dict[str, Any] = {"contents": contents}
        if system_instruction:
            body["systemInstruction"] = system_instruction
        body.update(self._request_tools(tools, tool_choice))

        gen_config: dict[str, Any] = {}
        if temperature is not None and not _should_omit_sampling_params(model):
            gen_config["temperature"] = temperature
        if max_output_tokens is not None:
            gen_config["maxOutputTokens"] = max_output_tokens
        response_schema = self._structured_response_schema(text)
        if (
            response_schema is not None
            or (text or {}).get("format", {}).get("type") == "json_object"
        ):
            gen_config["responseMimeType"] = "application/json"
        if response_schema is not None:
            gen_config["responseJsonSchema"] = response_schema
            gen_config["thinkingConfig"] = self._structured_output_thinking_config(
                model
            )
        if gen_config:
            body["generationConfig"] = gen_config

        if self._use_vertex:
            model_path = f"publishers/google/models/{model}"
        else:
            model_path = f"models/{model}"
        url = f"{self._base_url}/{model_path}:generateContent"
        headers: dict[str, str] = {
            "Content-Type": "application/json",
            "x-goog-api-key": self._api_key() or "",
        }

        client = self._get_http()
        resp = await client.post(
            url,
            content=json.dumps(body),
            headers=headers,
        )
        if hasattr(resp, "raise_for_status"):
            resp.raise_for_status()
        return self._responses_shape_from_generate_content(resp.json())

    async def _stream_sse(
        self,
        *,
        model: str,
        input: Any,
        tools: list[dict[str, Any]] | None,
        previous_response_id: str | None,
        instructions: str | None,
        temperature: float | None,
        max_output_tokens: int | None,
        parallel_tool_calls: bool | None,
        max_tool_calls: int | None,
        tool_choice: Any | None,
        continuation_state: dict[str, Any] | None,
        metadata: dict[str, str] | None,
        started_at: float,
    ) -> AsyncGenerator[ResponseStreamEvent, None]:
        _ = instructions
        state = (
            _ConversationState.from_continuation_state(continuation_state)
            if continuation_state is not None
            else self._conversations.get(previous_response_id or "")
        )

        if previous_response_id is not None and state is None:
            raise RuntimeError(
                "Gemini continuation state is unavailable for the prior response"
            )

        if state is not None:
            func_resp_parts = self._tool_outputs_to_gemini(input, state)
            state.contents.append({"role": "user", "parts": func_resp_parts})
            system_instruction = state.system_instruction
            contents = state.contents
        else:
            system_instruction, contents = self._messages_to_gemini(input)
            state = _ConversationState(system_instruction, contents)

        body: dict[str, Any] = {"contents": contents}
        if system_instruction:
            body["systemInstruction"] = system_instruction
        body.update(self._request_tools(tools, tool_choice))

        gen_config: dict[str, Any] = {
            "thinkingConfig": self._stream_thinking_config(model),
        }
        if temperature is not None and not _should_omit_sampling_params(model):
            gen_config["temperature"] = temperature
        resolved_max_output_tokens = _stream_max_output_tokens(model, max_output_tokens)
        if resolved_max_output_tokens is not None:
            gen_config["maxOutputTokens"] = resolved_max_output_tokens
        body["generationConfig"] = gen_config

        if self._use_vertex:
            model_path = f"publishers/google/models/{model}"
        else:
            model_path = f"models/{model}"
        url = f"{self._base_url}/{model_path}:streamGenerateContent?alt=sse"
        headers: dict[str, str] = {
            "Content-Type": "application/json",
            "x-goog-api-key": self._api_key() or "",
        }

        logger.info(
            "gemini_stream_start",
            model=model,
            url=url,
            use_vertex=self._use_vertex,
            contents_len=len(contents),
            has_tools="tools" in body,
        )

        client = self._get_http()
        response_id = str(uuid.uuid4())
        model_parts: list[dict[str, Any]] = []
        function_calls: list[dict[str, str]] = []
        max_function_calls = self._resolve_max_function_calls(
            parallel_tool_calls=parallel_tool_calls,
            max_tool_calls=max_tool_calls,
        )
        usage: dict[str, int] = {
            "input_tokens": 0,
            "cached_input_tokens": 0,
            "output_tokens": 0,
            "reasoning_tokens": 0,
        }
        usage_reported = False
        active_context_tokens: int | None = None
        thinking_started = False
        web_search = _WebSearchAggregate(sources={}, queries={})
        buffered_output_events: list[
            tuple[ResponseStreamEvent, AssistantMessagePhase | None]
        ] = []

        async with client.stream(
            "POST",
            url,
            content=json.dumps(body),
            headers=headers,
        ) as resp:
            run_id = run_id_from_metadata(metadata)
            if run_id is not None:
                run_latency_registry.mark(
                    run_id,
                    "provider_headers",
                    attributes={"provider": "gemini", "model": model},
                )
            if resp.status_code != 200:
                await resp.aread()
                error = httpx.HTTPStatusError(
                    f"Gemini API error {resp.status_code}",
                    request=resp.request,
                    response=resp,
                )
                error.provider = "gemini"
                error.model = model
                raise error

            buffer = ""
            provider_byte_observed = False
            async for chunk in resp.aiter_text():
                if chunk and not provider_byte_observed:
                    provider_byte_observed = True
                    if run_id is not None:
                        run_latency_registry.mark(
                            run_id,
                            "first_provider_byte",
                            attributes={
                                "provider": "gemini",
                                "model": model,
                                "provider_byte_source": "raw_sse_chunk",
                            },
                        )
                buffer += chunk
                while "\n" in buffer:
                    line, buffer = buffer.split("\n", 1)
                    line = line.strip()
                    if not line or line.startswith(":"):
                        continue
                    if not line.startswith("data: "):
                        if line.startswith("{"):
                            try:
                                err = json.loads(line)
                                if "error" in err:
                                    code = err["error"].get("code", "?")
                                    msg = err["error"].get("message", "Unknown error")
                                    raise RuntimeError(
                                        f"Gemini mid-stream error {code}: {msg}"
                                    )
                            except json.JSONDecodeError:
                                pass
                        continue
                    payload = line[6:]
                    if payload == "[DONE]":
                        continue
                    try:
                        data = json.loads(payload)
                    except json.JSONDecodeError:
                        logger.warning(
                            "gemini_invalid_sse_chunk",
                            preview=payload[:200],
                        )
                        continue

                    usage_metadata = data.get("usageMetadata")
                    if isinstance(usage_metadata, dict):
                        usage_reported = True
                        active_context_tokens = reported_active_context_tokens(
                            usage_metadata
                        )

                    native_phase = _native_assistant_phase(data)
                    for event in self._process_chunk(
                        data,
                        model_parts,
                        function_calls,
                        usage,
                        thinking_started,
                        web_search,
                        max_function_calls=max_function_calls,
                        response_id=response_id,
                        phase=native_phase,
                    ):
                        if isinstance(event, ResponseReasoningUpdate):
                            thinking_started = True
                        if isinstance(
                            event,
                            ResponseAssistantMessageDelta | ResponseToolCall,
                        ):
                            buffered_output_events.append((event, native_phase))
                        else:
                            yield event
                    if web_search.observed and not web_search.started:
                        yield ResponseWebSearchActivity(
                            item_id=f"gemini_web_search_{response_id}",
                            status="started",
                            action=ResponseWebSearchAction(
                                kind="search",
                                queries=tuple(web_search.queries),
                            ),
                        )
                        web_search.started = True

        for event in _typed_assistant_turn_events(
            response_id=response_id,
            buffered_events=buffered_output_events,
        ):
            yield event

        model_content = {"role": "model", "parts": model_parts}
        state.contents.append(model_content)
        state.pending_function_calls = function_calls
        self._conversations[response_id] = state

        logger.info(
            "gemini_stream_end",
            response_id=response_id,
            parts_count=len(model_parts),
            tool_calls=len(function_calls),
            usage=usage,
        )
        await record_ai_usage(
            provider="gemini",
            model=model,
            usage=usage,
            metadata=metadata,
            duration_ms=int((time.perf_counter() - started_at) * 1000),
        )
        if web_search.observed:
            if not web_search.started:
                yield ResponseWebSearchActivity(
                    item_id=f"gemini_web_search_{response_id}",
                    status="started",
                    action=ResponseWebSearchAction(
                        kind="search",
                        queries=tuple(web_search.queries),
                    ),
                )
            yield ResponseWebSearchActivity(
                item_id=f"gemini_web_search_{response_id}",
                status="completed",
                action=ResponseWebSearchAction(
                    kind="search",
                    queries=tuple(web_search.queries),
                ),
                sources=tuple(web_search.sources.values()),
            )
        yield ResponseCompleted(
            response_id=response_id,
            usage=usage,
            usage_reported=usage_reported,
            active_context_tokens=active_context_tokens,
            continuation_state=state.to_continuation_state(),
            provider_output=web_search.annotated_message(model_parts, f"gemini_message_{response_id}_0"),
        )

    @staticmethod
    def _process_chunk(
        data: dict[str, Any],
        model_parts: list[dict[str, Any]],
        function_calls: list[dict[str, str]],
        usage: dict[str, int],
        thinking_started: bool,
        web_search: _WebSearchAggregate,
        *,
        max_function_calls: int | None,
        response_id: str,
        phase: AssistantMessagePhase | None,
    ) -> list[ResponseStreamEvent]:
        results: list[ResponseStreamEvent] = []

        usage_meta = data.get("usageMetadata")
        if usage_meta:
            usage.update(_coerce_gemini_usage(usage_meta))

        for candidate in data.get("candidates", []):
            _collect_grounding_sources(candidate.get("groundingMetadata"), web_search)
            content = candidate.get("content") or {}
            for part in content.get("parts", []):
                if part.get("thought"):
                    text = part.get("text", "")
                    if part["thought"] is True and isinstance(text, str) and text:
                        if not thinking_started:
                            results.append(ResponseReasoningUpdate(reasoning_tokens=0))
                            thinking_started = True
                        results.append(
                            ResponseReasoningDelta(text=text, summary_index=0)
                        )
                    model_parts.append(part)

                elif "text" in part:
                    text = part["text"]
                    if text:
                        results.append(
                            ResponseAssistantMessageDelta(
                                item_id=f"gemini_message_{response_id}_0",
                                phase=phase,
                                text=text,
                                output_index=0,
                            )
                        )
                    model_parts.append(dict(part))

                elif "functionCall" in part:
                    fc = part["functionCall"]
                    name = fc.get("name", "")
                    if name in _NATIVE_GEMINI_SEARCH_TOOL_NAMES:
                        args = fc.get("args")
                        if isinstance(args, dict):
                            web_search.add_query(args.get("query"))
                        else:
                            web_search.observed = True
                        model_parts.append(part)
                        continue
                    if (
                        max_function_calls is not None
                        and len(function_calls) >= max_function_calls
                    ):
                        logger.info(
                            "gemini_tool_call_suppressed",
                            tool_name=fc.get("name", ""),
                            max_function_calls=max_function_calls,
                        )
                        continue
                    gemini_call_id = fc.get("id")
                    call_id = (
                        gemini_call_id
                        if isinstance(gemini_call_id, str) and gemini_call_id.strip()
                        else f"call_{uuid.uuid4().hex[:12]}"
                    )
                    args = json.dumps(fc.get("args", {}), ensure_ascii=False)
                    pending_call = {"call_id": call_id, "name": name}
                    if isinstance(gemini_call_id, str) and gemini_call_id.strip():
                        pending_call["gemini_id"] = gemini_call_id.strip()
                    function_calls.append(pending_call)
                    model_parts.append(part)
                    results.append(
                        ResponseToolCall(
                            call_id=call_id,
                            tool_name=name,
                            arguments=args,
                        )
                    )

                elif (
                    "toolCall" in part
                    or "toolResponse" in part
                    or "thoughtSignature" in part
                ):
                    tool_call = part.get("toolCall")
                    if isinstance(tool_call, dict) and (
                        tool_call.get("toolType") == "GOOGLE_SEARCH"
                        or tool_call.get("name") in _NATIVE_GEMINI_SEARCH_TOOL_NAMES
                    ):
                        web_search.observed = True
                        args = tool_call.get("args")
                        if isinstance(args, dict):
                            web_search.add_query(args.get("query"))
                    model_parts.append(part)

        return results

    async def close(self) -> None:
        self._conversations.clear()
        if self._http and not self._http.is_closed:
            await self._http.aclose()
            self._http = None
