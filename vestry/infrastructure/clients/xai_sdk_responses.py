from __future__ import annotations

import asyncio
import base64
import inspect
import json
import time
import uuid
from collections.abc import AsyncGenerator, Iterable
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any

from vestry.config import settings
from vestry.infrastructure.ai_usage import (
    normalized_usage_dict,
    record_ai_usage,
    reported_active_context_tokens,
)
from vestry.infrastructure.clients.responses_types import (
    AssistantMessagePhase,
    ResponseAssistantMessageDelta,
    ResponseAssistantMessageDone,
    ResponseAssistantMessageStart,
    ResponseCompleted,
    ResponseReasoningUpdate,
    ResponseStreamEvent,
    ResponseToolCall,
    ResponseWebSearchAction,
    ResponseWebSearchActivity,
    ResponseWebSearchSource,
    merge_web_search_query,
    merge_web_search_source,
    normalize_web_search_query,
)
from vestry.logging import get_logger
from vestry.runtime.provider_credentials import resolve_provider_api_key

logger = get_logger(__name__)

_STREAM_DONE = object()
_CONTINUATION_SCHEMA_VERSION = 1
_CONTINUATION_PROVIDER = "xai_sdk"


def _serialize_xai_chat(chat: Any) -> dict[str, Any] | None:
    """Serialize the real SDK request without plaintext provider reasoning."""

    from xai_sdk.proto import chat_pb2

    proto = getattr(chat, "_proto", None)
    if not isinstance(proto, chat_pb2.GetCompletionsRequest):
        # Test doubles do not expose the SDK request proto. The production SDK
        # does; fail on restore rather than inventing an incomplete transcript.
        return None
    encoded_messages: list[str] = []
    for message in proto.messages:
        sanitized = chat_pb2.Message()
        sanitized.CopyFrom(message)
        sanitized.reasoning_content = ""
        encoded_messages.append(
            base64.b64encode(sanitized.SerializeToString()).decode("ascii")
        )
    return {
        "schema_version": _CONTINUATION_SCHEMA_VERSION,
        "provider": _CONTINUATION_PROVIDER,
        "messages": encoded_messages,
    }


def _restore_xai_messages(raw: dict[str, Any]) -> list[Any]:
    from xai_sdk.proto import chat_pb2

    if raw.get("schema_version") != _CONTINUATION_SCHEMA_VERSION:
        raise ValueError("Unsupported xAI SDK continuation schema version")
    if raw.get("provider") != _CONTINUATION_PROVIDER:
        raise ValueError("Continuation state belongs to a different provider")
    encoded_messages = raw.get("messages")
    if not isinstance(encoded_messages, list) or not all(
        isinstance(item, str) for item in encoded_messages
    ):
        raise ValueError("xAI SDK continuation state is missing messages")
    messages: list[Any] = []
    for encoded in encoded_messages:
        message = chat_pb2.Message()
        try:
            message.ParseFromString(base64.b64decode(encoded, validate=True))
        except Exception as exc:
            raise ValueError("xAI SDK continuation message is invalid") from exc
        message.reasoning_content = ""
        messages.append(message)
    return messages


def _typed_assistant_turn_events(
    *,
    response_id: str,
    buffered_events: list[tuple[ResponseStreamEvent, AssistantMessagePhase | None]],
    authoritative_text: str | None = None,
) -> list[ResponseStreamEvent]:
    """Preserve the xAI SDK's native optional phase on one item lifecycle."""
    native_phase = next(
        (
            phase
            for event, phase in buffered_events
            if isinstance(event, ResponseAssistantMessageDelta) and phase is not None
        ),
        None,
    )
    phase = native_phase
    assistant_item_id = f"xai_sdk_message_{response_id}_0"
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
                        event.item_id or f"xai_sdk_tool_{response_id}_{output_index}"
                    ),
                    output_index=output_index,
                )
            )

    if assistant_output_index is not None:
        results.append(
            ResponseAssistantMessageDone(
                item_id=assistant_item_id,
                phase=phase,
                text=(
                    authoritative_text
                    if authoritative_text is not None
                    else "".join(assistant_text_parts)
                ),
                output_index=assistant_output_index,
            )
        )
    return results


def _get_attr_or_item(value: Any, key: str, default: Any = None) -> Any:
    if isinstance(value, dict):
        return value.get(key, default)
    return getattr(value, key, default)


def _text_from_content(content: Any) -> str:
    if isinstance(content, str):
        return content
    if not isinstance(content, list):
        return ""

    parts: list[str] = []
    for part in content:
        if isinstance(part, str):
            parts.append(part)
            continue
        if not isinstance(part, dict):
            continue
        text = part.get("text") or part.get("content")
        if isinstance(text, str):
            parts.append(text)
    return "".join(parts)


def _coerce_sdk_usage(usage: Any) -> dict[str, int]:
    if usage is None:
        return normalized_usage_dict({})

    input_details = _get_attr_or_item(usage, "input_tokens_details") or {}
    output_details = _get_attr_or_item(usage, "output_tokens_details") or {}
    return normalized_usage_dict(
        {
            "input_tokens": int(
                _get_attr_or_item(usage, "input_tokens")
                or _get_attr_or_item(usage, "prompt_tokens")
                or 0
            ),
            "cached_input_tokens": int(
                _get_attr_or_item(usage, "cached_input_tokens")
                or _get_attr_or_item(usage, "cached_prompt_text_tokens")
                or _get_attr_or_item(input_details, "cached_tokens")
                or 0
            ),
            "output_tokens": int(
                _get_attr_or_item(usage, "output_tokens")
                or _get_attr_or_item(usage, "completion_tokens")
                or 0
            ),
            "reasoning_tokens": int(
                _get_attr_or_item(usage, "reasoning_tokens")
                or _get_attr_or_item(output_details, "reasoning_tokens")
                or 0
            ),
        }
    )


def _coerce_sdk_cost_ticks(response: Any) -> int | None:
    usage = _get_attr_or_item(response, "usage")
    raw_ticks = _get_attr_or_item(usage, "cost_in_usd_ticks")
    if raw_ticks is not None and not isinstance(raw_ticks, bool):
        try:
            return max(0, int(raw_ticks))
        except (TypeError, ValueError):
            pass

    raw_usd = _get_attr_or_item(response, "cost_usd")
    if raw_usd is None or isinstance(raw_usd, bool):
        return None
    try:
        ticks = Decimal(str(raw_usd)) * Decimal("10000000000")
    except (InvalidOperation, ValueError):
        return None
    return max(0, int(ticks.to_integral_value(rounding=ROUND_HALF_UP)))


def _add_source(
    source_map: dict[str, ResponseWebSearchSource],
    source: Any,
) -> bool:
    url: Any = source if isinstance(source, str) else _get_attr_or_item(source, "url")
    title: Any = None
    if not isinstance(url, str):
        web_citation = _get_attr_or_item(source, "web_citation")
        if web_citation is not None:
            url = _get_attr_or_item(web_citation, "url")
            title = _get_attr_or_item(web_citation, "title")
        elif _get_attr_or_item(source, "x_citation") is not None:
            return False
    if title is None:
        title = _get_attr_or_item(source, "title")
    return merge_web_search_source(
        source_map,
        url=url,
        title=title,
    )


def _collect_sources(
    source_map: dict[str, ResponseWebSearchSource],
    sources: Any,
) -> bool:
    if sources is None:
        return False
    if isinstance(sources, str):
        return _add_source(source_map, sources)
    try:
        source_iter = iter(sources)
    except TypeError:
        return _add_source(source_map, sources)
    observed = False
    for source in source_iter:
        observed = _add_source(source_map, source) or observed
    return observed


def _web_search_query(tool_call: Any) -> str | None:
    function = getattr(tool_call, "function", None)
    arguments = getattr(function, "arguments", None)
    if isinstance(arguments, str):
        try:
            arguments = json.loads(arguments)
        except json.JSONDecodeError:
            return None
    if not isinstance(arguments, dict):
        return None
    return normalize_web_search_query(arguments.get("query"))


def _tool_call_type(tool_call: Any) -> str:
    try:
        from xai_sdk.tools import get_tool_call_type

        return str(get_tool_call_type(tool_call))
    except Exception:
        return "client_side_tool"


def _is_web_search_tool_call(tool_call: Any, tool_call_type: str) -> bool:
    if tool_call_type == "web_search_tool":
        return True
    function = getattr(tool_call, "function", None)
    return (
        tool_call_type != "client_side_tool"
        and getattr(function, "name", None) == "web_search"
    )


class XAISDKResponsesClient:
    """xAI SDK-backed Responses-style adapter for tool-heavy paths.

    The default xAI provider stays on the REST Responses API because it already
    matches the canonical Vestry runtime event contract. This client is
    intentionally a narrow adapter: it maps SDK chat chunks into Vestry's
    `ResponseStreamEvent` types
    so callers can opt into SDK-native tools without changing upper layers.
    """

    def __init__(
        self,
        *,
        api_key: str | None = None,
        timeout: int = 300,
        sdk_client: Any | None = None,
    ) -> None:
        self._explicit_api_key = api_key
        self._timeout = timeout
        self._client = sdk_client
        self._conversations: dict[str, Any] = {}

    @property
    def enabled(self) -> bool:
        return bool(self._resolved_api_key() or self._client is not None)

    def _resolved_api_key(self) -> str | None:
        if settings.inference_mode == "managed":
            raise RuntimeError("Use the HTTP xAI adapter for managed inference")
        return resolve_provider_api_key(
            "xai",
            explicit=self._explicit_api_key,
            deployment_fallback=settings.xai_api_key or settings.grok_api_key,
        )

    def _require_enabled(self) -> None:
        if not self.enabled:
            raise RuntimeError(
                "xAI SDK client not configured. "
                "Set XAI_API_KEY or GROK_API_KEY in config/.env.local"
            )

    def _get_client(self) -> Any:
        if self._client is not None:
            return self._client
        from xai_sdk import Client

        logger.info("xai_sdk_responses_client_initialized")
        return Client(api_key=self._resolved_api_key(), timeout=self._timeout)

    @staticmethod
    def _sdk_messages_from_input(
        input_value: Any,
        *,
        instructions: str | None,
    ) -> tuple[list[Any], list[Any]]:
        from xai_sdk.chat import assistant, system, user

        initial_messages: list[Any] = []
        append_messages: list[Any] = []
        if isinstance(instructions, str) and instructions.strip():
            initial_messages.append(system(instructions.strip()))

        input_items = input_value if isinstance(input_value, list) else [input_value]
        for item in input_items:
            if not isinstance(item, dict):
                text = _text_from_content(item)
                if text:
                    append_messages.append(user(text))
                continue

            if item.get("type") == "function_call_output":
                continue

            role = item.get("role")
            text = _text_from_content(item.get("content"))
            if not text:
                continue
            if role == "system":
                initial_messages.append(system(text))
            elif role == "assistant":
                append_messages.append(assistant(text))
            else:
                append_messages.append(user(text))

        return initial_messages, append_messages

    @staticmethod
    def _append_tool_outputs(chat: Any, input_value: Any) -> None:
        from xai_sdk.chat import tool_result

        input_items = input_value if isinstance(input_value, list) else [input_value]
        for item in input_items:
            if not isinstance(item, dict) or item.get("type") != "function_call_output":
                continue
            output = item.get("output")
            chat.append(tool_result(output if isinstance(output, str) else str(output)))

    @staticmethod
    def _sdk_tools(tools: Iterable[dict[str, Any]] | None) -> list[Any]:
        if tools is None:
            return []

        from xai_sdk.chat import tool as function_tool
        from xai_sdk.tools import code_execution, web_search

        sdk_tools: list[Any] = []
        for raw_tool in tools:
            tool_type = raw_tool.get("type")
            if tool_type == "web_search":
                sdk_tools.append(web_search())
                continue
            if tool_type in {"code_interpreter", "code_execution"}:
                sdk_tools.append(code_execution())
                continue
            if tool_type != "function":
                raise ValueError(f"Unsupported xAI SDK tool type: {tool_type!r}")

            function_payload = raw_tool.get("function")
            if isinstance(function_payload, dict):
                name = function_payload.get("name")
                description = function_payload.get("description")
                parameters = function_payload.get("parameters")
            else:
                name = raw_tool.get("name")
                description = raw_tool.get("description")
                parameters = raw_tool.get("parameters")

            if not isinstance(name, str) or not name.strip():
                raise ValueError("Function tool is missing a name")
            sdk_tools.append(
                function_tool(
                    name=name,
                    description=description if isinstance(description, str) else "",
                    parameters=parameters if isinstance(parameters, dict) else {},
                )
            )
        return sdk_tools

    @staticmethod
    def _sdk_include_options(
        include: list[str] | None,
    ) -> tuple[list[str], bool]:
        sdk_include: list[str] = []
        use_encrypted_content = False
        for item in include or []:
            if item == "reasoning.encrypted_content":
                use_encrypted_content = True
                continue
            sdk_include.append(item)
        return sdk_include, use_encrypted_content

    def _sdk_chat_create_kwargs(
        self,
        *,
        model: str,
        messages: list[Any] | None,
        tools: Iterable[dict[str, Any]] | None,
        tool_choice: Any | None,
        parallel_tool_calls: bool | None,
        include: list[str] | None,
        max_tool_calls: int | None,
        force_encrypted_content: bool,
    ) -> tuple[dict[str, Any], bool]:
        kwargs: dict[str, Any] = {"model": model, "store_messages": False}
        if messages is not None:
            kwargs["messages"] = messages
        sdk_tools = self._sdk_tools(tools)
        if sdk_tools:
            kwargs["tools"] = sdk_tools
        if tool_choice is not None:
            kwargs["tool_choice"] = tool_choice
        if parallel_tool_calls is not None:
            kwargs["parallel_tool_calls"] = parallel_tool_calls
        sdk_include, use_encrypted_content = self._sdk_include_options(include)
        if sdk_include:
            kwargs["include"] = sdk_include
        require_encrypted_content = (
            force_encrypted_content or use_encrypted_content or bool(sdk_tools)
        )
        if require_encrypted_content:
            kwargs["use_encrypted_content"] = True
        if isinstance(max_tool_calls, int) and max_tool_calls > 0:
            kwargs["max_turns"] = max_tool_calls
        return kwargs, require_encrypted_content

    @staticmethod
    def _require_chat_create_options(
        create: Any,
        required_options: set[str],
    ) -> None:
        """Fail closed when an installed SDK cannot enforce local privacy."""
        try:
            signature = inspect.signature(create)
        except (TypeError, ValueError) as exc:
            raise RuntimeError(
                "Unable to verify xAI SDK chat.create privacy options"
            ) from exc
        if any(
            parameter.kind is inspect.Parameter.VAR_KEYWORD
            for parameter in signature.parameters.values()
        ):
            return
        missing = sorted(required_options.difference(signature.parameters))
        if missing:
            raise RuntimeError(
                "Installed xAI SDK chat.create lacks required privacy options: "
                + ", ".join(missing)
            )

    def _create_sdk_chat(
        self,
        kwargs: dict[str, Any],
        *,
        require_encrypted_content: bool,
    ) -> Any:
        create = self._get_client().chat.create
        required_options = {"store_messages"}
        if require_encrypted_content:
            required_options.add("use_encrypted_content")
        self._require_chat_create_options(create, required_options)
        return create(**kwargs)

    def _chat_for_request(
        self,
        *,
        model: str,
        input_value: Any,
        tools: Iterable[dict[str, Any]] | None,
        tool_choice: Any | None,
        parallel_tool_calls: bool | None,
        previous_response_id: str | None,
        include: list[str] | None,
        instructions: str | None,
        max_tool_calls: int | None,
        continuation_state: dict[str, Any] | None,
    ) -> Any:
        if continuation_state is not None:
            kwargs, _ = self._sdk_chat_create_kwargs(
                model=model,
                messages=_restore_xai_messages(continuation_state),
                tools=tools,
                tool_choice=tool_choice,
                parallel_tool_calls=parallel_tool_calls,
                include=include,
                max_tool_calls=max_tool_calls,
                force_encrypted_content=True,
            )
            chat = self._create_sdk_chat(
                kwargs,
                require_encrypted_content=True,
            )
            self._append_tool_outputs(chat, input_value)
            return chat

        if previous_response_id:
            chat = self._conversations.get(previous_response_id)
            if chat is None:
                raise RuntimeError(
                    "No xAI SDK conversation found for response "
                    f"{previous_response_id!r}"
                )
            if tool_choice is None and parallel_tool_calls is None:
                self._append_tool_outputs(chat, input_value)
                return chat
            checkpoint = _serialize_xai_chat(chat)
            if checkpoint is None:
                raise RuntimeError(
                    "Unable to apply xAI SDK tool policy to cached conversation"
                )
            kwargs, _ = self._sdk_chat_create_kwargs(
                model=model,
                messages=_restore_xai_messages(checkpoint),
                tools=tools,
                tool_choice=tool_choice,
                parallel_tool_calls=parallel_tool_calls,
                include=include,
                max_tool_calls=max_tool_calls,
                force_encrypted_content=True,
            )
            chat = self._create_sdk_chat(
                kwargs,
                require_encrypted_content=True,
            )
            self._append_tool_outputs(chat, input_value)
            return chat

        initial_messages, append_messages = self._sdk_messages_from_input(
            input_value,
            instructions=instructions,
        )
        kwargs, require_encrypted_content = self._sdk_chat_create_kwargs(
            model=model,
            messages=initial_messages or None,
            tools=tools,
            tool_choice=tool_choice,
            parallel_tool_calls=parallel_tool_calls,
            include=include,
            max_tool_calls=max_tool_calls,
            force_encrypted_content=False,
        )

        chat = self._create_sdk_chat(
            kwargs,
            require_encrypted_content=require_encrypted_content,
        )
        for message in append_messages:
            chat.append(message)
        return chat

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
        _ = (
            reasoning,
            temperature,
            max_output_tokens,
            text,
            extra_body,
        )
        if not stream:
            raise NotImplementedError(
                "XAISDKResponsesClient currently supports streaming only"
            )

        started_at = time.perf_counter()
        chat = self._chat_for_request(
            model=model,
            input_value=input,
            tools=tools,
            tool_choice=tool_choice,
            parallel_tool_calls=parallel_tool_calls,
            previous_response_id=previous_response_id,
            include=include,
            instructions=instructions,
            max_tool_calls=max_tool_calls,
            continuation_state=continuation_state,
        )
        return self._stream_chat(
            chat,
            model=model,
            metadata=metadata,
            started_at=started_at,
        )

    async def _stream_chat(
        self,
        chat: Any,
        *,
        model: str,
        metadata: dict[str, str] | None,
        started_at: float,
    ) -> AsyncGenerator[ResponseStreamEvent, None]:
        queue: asyncio.Queue[object] = asyncio.Queue()
        loop = asyncio.get_running_loop()
        producer = asyncio.create_task(
            asyncio.to_thread(self._produce_stream_events, chat, loop, queue)
        )

        try:
            while True:
                item = await queue.get()
                if item is _STREAM_DONE:
                    break
                if isinstance(item, BaseException):
                    raise item
                if isinstance(item, ResponseCompleted):
                    await record_ai_usage(
                        provider="xai",
                        model=model,
                        usage=item.usage,
                        cost_usd_ticks=item.cost_usd_ticks,
                        metadata=metadata,
                        duration_ms=int((time.perf_counter() - started_at) * 1000),
                    )
                yield item  # type: ignore[misc]
        finally:
            if producer.done():
                await producer

    def _put_stream_item(
        self,
        loop: asyncio.AbstractEventLoop,
        queue: asyncio.Queue[object],
        item: object,
    ) -> None:
        loop.call_soon_threadsafe(queue.put_nowait, item)

    def _produce_stream_events(
        self,
        chat: Any,
        loop: asyncio.AbstractEventLoop,
        queue: asyncio.Queue[object],
    ) -> None:
        fallback_response_id = f"xai_sdk_{uuid.uuid4().hex}"
        web_search_item_id: str | None = None
        source_map: dict[str, ResponseWebSearchSource] = {}
        web_search_queries: dict[str, None] = {}
        web_search_observed = False
        web_search_started = False
        final_response: Any | None = None
        reasoning_started = False
        buffered_output_events: list[
            tuple[ResponseStreamEvent, AssistantMessagePhase | None]
        ] = []
        try:
            for response, chunk in chat.stream():
                final_response = response
                raw_reasoning = getattr(chunk, "reasoning_content", None) or getattr(
                    chunk, "reasoning", None
                )
                if (
                    isinstance(raw_reasoning, str)
                    and raw_reasoning
                    and not reasoning_started
                ):
                    self._put_stream_item(
                        loop,
                        queue,
                        ResponseReasoningUpdate(reasoning_tokens=0),
                    )
                    reasoning_started = True
                raw_phase = getattr(chunk, "phase", None)
                native_phase: AssistantMessagePhase | None = (
                    raw_phase if raw_phase in {"commentary", "final_answer"} else None
                )
                chunk_events, chunk_observed = self._events_from_chunk(
                    chunk,
                    source_map,
                    web_search_queries,
                    response_id=str(
                        getattr(response, "id", "") or fallback_response_id
                    ),
                    phase=native_phase,
                )
                web_search_observed = web_search_observed or chunk_observed
                if chunk_observed and not web_search_started:
                    chunk_response_id = str(
                        getattr(response, "id", "") or fallback_response_id
                    )
                    web_search_item_id = f"xai_sdk_web_search_{chunk_response_id}"
                    self._put_stream_item(
                        loop,
                        queue,
                        ResponseWebSearchActivity(
                            item_id=web_search_item_id,
                            status="started",
                            action=ResponseWebSearchAction(
                                kind="search",
                                queries=tuple(web_search_queries),
                            ),
                        ),
                    )
                    web_search_started = True
                for event in chunk_events:
                    if isinstance(
                        event,
                        ResponseAssistantMessageDelta | ResponseToolCall,
                    ):
                        buffered_output_events.append((event, native_phase))
                    else:
                        self._put_stream_item(loop, queue, event)

            if final_response is None:
                raise RuntimeError("xAI SDK stream completed without a response")

            try:
                chat.append(final_response)
            except Exception:
                logger.warning("xai_sdk_response_append_failed", exc_info=True)

            response_id = str(getattr(final_response, "id", "") or fallback_response_id)
            self._conversations[response_id] = chat
            continuation_state = _serialize_xai_chat(chat)
            provider_usage = getattr(final_response, "usage", None)
            web_search_observed = (
                _collect_sources(
                    source_map,
                    getattr(final_response, "citations", None),
                )
                or web_search_observed
            )
            if web_search_observed and not web_search_started:
                web_search_item_id = f"xai_sdk_web_search_{response_id}"
                self._put_stream_item(
                    loop,
                    queue,
                    ResponseWebSearchActivity(
                        item_id=web_search_item_id,
                        status="started",
                        action=ResponseWebSearchAction(
                            kind="search",
                            queries=tuple(web_search_queries),
                        ),
                    ),
                )
                web_search_started = True
            for event in _typed_assistant_turn_events(
                response_id=response_id,
                buffered_events=buffered_output_events,
                authoritative_text=(
                    final_response.content
                    if isinstance(getattr(final_response, "content", None), str)
                    else None
                ),
            ):
                self._put_stream_item(loop, queue, event)
            if web_search_observed:
                completed_item_id = (
                    web_search_item_id or f"xai_sdk_web_search_{response_id}"
                )
                self._put_stream_item(
                    loop,
                    queue,
                    ResponseWebSearchActivity(
                        item_id=completed_item_id,
                        status="completed",
                        action=ResponseWebSearchAction(
                            kind="search",
                            queries=tuple(web_search_queries),
                        ),
                        sources=tuple(source_map.values()),
                    ),
                )
            self._put_stream_item(
                loop,
                queue,
                ResponseCompleted(
                    response_id=response_id,
                    usage=_coerce_sdk_usage(provider_usage),
                    usage_reported=provider_usage is not None,
                    active_context_tokens=reported_active_context_tokens(
                        provider_usage
                    ),
                    continuation_state=continuation_state,
                    cost_usd_ticks=_coerce_sdk_cost_ticks(final_response),
                ),
            )
        except BaseException as exc:
            self._put_stream_item(loop, queue, exc)
        finally:
            self._put_stream_item(loop, queue, _STREAM_DONE)

    def _events_from_chunk(
        self,
        chunk: Any,
        source_map: dict[str, ResponseWebSearchSource],
        web_search_queries: dict[str, None],
        *,
        response_id: str,
        phase: AssistantMessagePhase | None,
    ) -> tuple[list[ResponseStreamEvent], bool]:
        events: list[ResponseStreamEvent] = []
        web_search_observed = False

        content = getattr(chunk, "content", None)
        if isinstance(content, str) and content:
            events.append(
                ResponseAssistantMessageDelta(
                    item_id=f"xai_sdk_message_{response_id}_0",
                    phase=phase,
                    text=content,
                    output_index=0,
                )
            )

        web_search_observed = _collect_sources(
            source_map,
            getattr(chunk, "inline_citations", None),
        )
        web_search_observed = (
            _collect_sources(source_map, getattr(chunk, "citations", None))
            or web_search_observed
        )

        tool_calls = getattr(chunk, "tool_calls", None)
        if isinstance(tool_calls, list):
            for tool_call in tool_calls:
                tool_call_type = _tool_call_type(tool_call)
                if _is_web_search_tool_call(tool_call, tool_call_type):
                    web_search_observed = True
                    query = _web_search_query(tool_call)
                    merge_web_search_query(web_search_queries, query)
                event = self._tool_call_event(tool_call)
                if event is not None:
                    events.append(event)

        return events, web_search_observed

    @staticmethod
    def _tool_call_event(tool_call: Any) -> ResponseToolCall | None:
        tool_call_type = _tool_call_type(tool_call)
        if tool_call_type != "client_side_tool":
            return None

        function = getattr(tool_call, "function", None)
        call_id = getattr(tool_call, "id", None) or getattr(tool_call, "call_id", None)
        tool_name = getattr(function, "name", None)
        arguments = getattr(function, "arguments", None)
        if (
            isinstance(call_id, str)
            and call_id
            and isinstance(tool_name, str)
            and tool_name
            and isinstance(arguments, str)
        ):
            return ResponseToolCall(
                call_id=call_id,
                tool_name=tool_name,
                arguments=arguments,
            )
        return None

    async def close(self) -> None:
        client = self._client
        self._client = None
        self._conversations.clear()
        close = getattr(client, "close", None)
        if not callable(close):
            return
        result = close()
        if inspect.isawaitable(result):
            await result


__all__ = ["XAISDKResponsesClient"]
