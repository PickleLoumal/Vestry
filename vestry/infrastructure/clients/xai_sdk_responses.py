from __future__ import annotations

import asyncio
import inspect
from collections.abc import AsyncGenerator, Iterable
from typing import Any

from vestry.config import settings
from vestry.infrastructure.clients.responses_types import (
    ResponseCompleted,
    ResponseReasoningDelta,
    ResponseSource,
    ResponseStreamEvent,
    ResponseTextDelta,
    ResponseToolCall,
)
from vestry.logging import get_logger

logger = get_logger(__name__)

_STREAM_DONE = object()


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
        return {"input_tokens": 0, "output_tokens": 0, "reasoning_tokens": 0}

    output_details = _get_attr_or_item(usage, "output_tokens_details") or {}
    reasoning_tokens = (
        _get_attr_or_item(usage, "reasoning_tokens")
        or _get_attr_or_item(output_details, "reasoning_tokens")
        or 0
    )
    return {
        "input_tokens": int(
            _get_attr_or_item(usage, "input_tokens")
            or _get_attr_or_item(usage, "prompt_tokens")
            or 0
        ),
        "output_tokens": int(
            _get_attr_or_item(usage, "output_tokens")
            or _get_attr_or_item(usage, "completion_tokens")
            or 0
        ),
        "reasoning_tokens": int(reasoning_tokens or 0),
    }


def _add_source(
    source_map: dict[str, ResponseSource],
    source: Any,
    *,
    source_type: str = "web",
) -> None:
    url = source if isinstance(source, str) else _get_attr_or_item(source, "url")
    if not isinstance(url, str) or not url.strip():
        return

    normalized_url = url.strip()
    if normalized_url in source_map:
        return

    title = _get_attr_or_item(source, "title")
    source_map[normalized_url] = ResponseSource(
        url=normalized_url,
        title=title.strip() if isinstance(title, str) and title.strip() else None,
        source_type=source_type,
    )


def _collect_sources(source_map: dict[str, ResponseSource], sources: Any) -> None:
    if sources is None:
        return
    if isinstance(sources, str):
        _add_source(source_map, sources)
        return
    try:
        source_iter = iter(sources)
    except TypeError:
        _add_source(source_map, sources)
        return
    for source in source_iter:
        _add_source(source_map, source)


class XAISDKResponsesClient:
    """xAI SDK-backed Responses-style adapter for tool-heavy paths.

    The default xAI provider stays on the REST Responses API because it already
    matches the LangGraph/SSE contract. This client is intentionally a narrow
    adapter: it maps SDK chat chunks into Vestry's `ResponseStreamEvent` types
    so callers can opt into SDK-native tools without changing upper layers.
    """

    def __init__(
        self,
        *,
        api_key: str | None = None,
        timeout: int = 300,
        sdk_client: Any | None = None,
    ) -> None:
        self._api_key = api_key or settings.xai_api_key or settings.grok_api_key
        self._timeout = timeout
        self._client = sdk_client
        self._conversations: dict[str, Any] = {}

    @property
    def enabled(self) -> bool:
        return bool(self._api_key or self._client is not None)

    def _require_enabled(self) -> None:
        if not self.enabled:
            raise RuntimeError(
                "xAI SDK client not configured. "
                "Set XAI_API_KEY or GROK_API_KEY in config/.env.local"
            )

    def _get_client(self) -> Any:
        if self._client is None:
            from xai_sdk import Client

            self._client = Client(api_key=self._api_key, timeout=self._timeout)
            logger.info("xai_sdk_responses_client_initialized")
        return self._client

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
            call_id = item.get("call_id")
            chat.append(
                tool_result(
                    output if isinstance(output, str) else str(output),
                    tool_call_id=call_id if isinstance(call_id, str) else None,
                )
            )

    @staticmethod
    def _sdk_tools(tools: Iterable[dict[str, Any]] | None) -> list[Any]:
        if tools is None:
            return []

        from xai_sdk.chat import tool as function_tool
        from xai_sdk.tools import code_execution, web_search, x_search

        sdk_tools: list[Any] = []
        for raw_tool in tools:
            tool_type = raw_tool.get("type")
            if tool_type == "web_search":
                sdk_tools.append(web_search())
                continue
            if tool_type == "x_search":
                sdk_tools.append(x_search())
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

    def _chat_for_request(
        self,
        *,
        model: str,
        input_value: Any,
        tools: Iterable[dict[str, Any]] | None,
        previous_response_id: str | None,
        include: list[str] | None,
        instructions: str | None,
        max_tool_calls: int | None,
    ) -> Any:
        if previous_response_id:
            chat = self._conversations.get(previous_response_id)
            if chat is None:
                raise RuntimeError(
                    "No xAI SDK conversation found for response "
                    f"{previous_response_id!r}"
                )
            self._append_tool_outputs(chat, input_value)
            return chat

        initial_messages, append_messages = self._sdk_messages_from_input(
            input_value,
            instructions=instructions,
        )
        kwargs: dict[str, Any] = {"model": model}
        if initial_messages:
            kwargs["messages"] = initial_messages
        sdk_tools = self._sdk_tools(tools)
        if sdk_tools:
            kwargs["tools"] = sdk_tools
        sdk_include, use_encrypted_content = self._sdk_include_options(include)
        if sdk_include:
            kwargs["include"] = sdk_include
        if use_encrypted_content:
            kwargs["use_encrypted_content"] = True
        if isinstance(max_tool_calls, int) and max_tool_calls > 0:
            kwargs["max_turns"] = max_tool_calls

        chat = self._get_client().chat.create(**kwargs)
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
    ) -> Any | AsyncGenerator[ResponseStreamEvent, None]:
        self._require_enabled()
        _ = (
            reasoning,
            temperature,
            max_output_tokens,
            text,
            tool_choice,
            parallel_tool_calls,
            metadata,
            extra_body,
        )
        if not stream:
            raise NotImplementedError(
                "XAISDKResponsesClient currently supports streaming only"
            )

        chat = self._chat_for_request(
            model=model,
            input_value=input,
            tools=tools,
            previous_response_id=previous_response_id,
            include=include,
            instructions=instructions,
            max_tool_calls=max_tool_calls,
        )
        return self._stream_chat(chat)

    async def _stream_chat(
        self,
        chat: Any,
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
        source_map: dict[str, ResponseSource] = {}
        final_response: Any | None = None
        try:
            for response, chunk in chat.stream():
                final_response = response
                for event in self._events_from_chunk(chunk, source_map):
                    self._put_stream_item(loop, queue, event)

            if final_response is None:
                raise RuntimeError("xAI SDK stream completed without a response")

            try:
                chat.append(final_response)
            except Exception:
                logger.warning("xai_sdk_response_append_failed", exc_info=True)

            response_id = str(getattr(final_response, "id", "") or id(final_response))
            self._conversations[response_id] = chat
            _collect_sources(source_map, getattr(final_response, "citations", None))
            self._put_stream_item(
                loop,
                queue,
                ResponseCompleted(
                    response_id=response_id,
                    usage=_coerce_sdk_usage(getattr(final_response, "usage", None)),
                    sources=list(source_map.values()),
                ),
            )
        except BaseException as exc:
            self._put_stream_item(loop, queue, exc)
        finally:
            self._put_stream_item(loop, queue, _STREAM_DONE)

    def _events_from_chunk(
        self,
        chunk: Any,
        source_map: dict[str, ResponseSource],
    ) -> list[ResponseStreamEvent]:
        events: list[ResponseStreamEvent] = []

        content = getattr(chunk, "content", None)
        if isinstance(content, str) and content:
            events.append(ResponseTextDelta(text=content))

        reasoning = getattr(chunk, "reasoning_content", None) or getattr(
            chunk, "reasoning", None
        )
        if isinstance(reasoning, str) and reasoning:
            events.append(ResponseReasoningDelta(text=reasoning))

        _collect_sources(source_map, getattr(chunk, "inline_citations", None))
        _collect_sources(source_map, getattr(chunk, "citations", None))

        tool_calls = getattr(chunk, "tool_calls", None)
        if isinstance(tool_calls, list):
            for tool_call in tool_calls:
                event = self._tool_call_event(tool_call)
                if event is not None:
                    events.append(event)

        return events

    @staticmethod
    def _tool_call_event(tool_call: Any) -> ResponseToolCall | None:
        from xai_sdk.tools import get_tool_call_type

        try:
            tool_call_type = get_tool_call_type(tool_call)
        except Exception:
            tool_call_type = "client_side_tool"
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
