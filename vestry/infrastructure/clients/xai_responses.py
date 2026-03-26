from __future__ import annotations

from collections.abc import AsyncGenerator, Iterable
from typing import Any

from vestry.config import settings
from vestry.infrastructure.clients.responses_types import (
    ResponseCompleted,
    ResponseReasoningDelta,
    ResponseReasoningUpdate,
    ResponseSource,
    ResponseStreamEvent,
    ResponseTextDelta,
    ResponseToolCall,
)
from vestry.logging import get_logger

logger = get_logger(__name__)

_XAI_RESPONSES_BASE_URL = "https://api.x.ai/v1"
_SDK_NATIVE_TOOL_TYPES = {
    "function",
    "web_search",
    "code_interpreter",
    "image_generation",
    "mcp",
    "computer_use_preview",
    "local_shell",
    "file_search",
    "custom",
    "apply_patch",
}


def _coerce_usage(usage: Any) -> dict[str, int]:
    if usage is None:
        return {
            "input_tokens": 0,
            "output_tokens": 0,
            "reasoning_tokens": 0,
        }

    output_details = getattr(usage, "output_tokens_details", None)
    reasoning_tokens = getattr(output_details, "reasoning_tokens", 0) or 0
    return {
        "input_tokens": int(getattr(usage, "input_tokens", 0) or 0),
        "output_tokens": int(getattr(usage, "output_tokens", 0) or 0),
        "reasoning_tokens": int(reasoning_tokens),
    }


def _response_output_text(response: Any) -> str:
    output = getattr(response, "output", None)
    if not isinstance(output, list):
        return ""

    text_parts: list[str] = []
    for item in output:
        if getattr(item, "type", None) != "message":
            continue
        for part in getattr(item, "content", []) or []:
            if getattr(part, "type", None) != "output_text":
                continue
            text = getattr(part, "text", None)
            if isinstance(text, str) and text:
                text_parts.append(text)
    return "".join(text_parts)


def extract_response_text(response: Any) -> str:
    return _response_output_text(response).strip()


def _add_source(
    source_map: dict[str, ResponseSource],
    *,
    url: str | None,
    title: str | None = None,
    source_type: str = "web",
) -> None:
    if not isinstance(url, str) or not url.strip():
        return
    normalized_url = url.strip()
    if normalized_url in source_map:
        return
    source_map[normalized_url] = ResponseSource(
        url=normalized_url,
        title=title.strip() if isinstance(title, str) and title.strip() else None,
        source_type=source_type,
    )


def _collect_sources_from_web_search_item(
    item: Any,
    source_map: dict[str, ResponseSource],
) -> None:
    if getattr(item, "type", None) != "web_search_call":
        return

    action = getattr(item, "action", None)
    sources = getattr(action, "sources", None)
    if not isinstance(sources, list):
        return

    for source in sources:
        _add_source(
            source_map,
            url=getattr(source, "url", None),
            title=getattr(source, "title", None),
            source_type="web",
        )


def extract_response_sources(response: Any) -> list[ResponseSource]:
    output = getattr(response, "output", None)
    if not isinstance(output, list):
        return []

    source_map: dict[str, ResponseSource] = {}
    for item in output:
        _collect_sources_from_web_search_item(item, source_map)
    return list(source_map.values())


class XAIResponsesClient:
    def __init__(
        self,
        *,
        api_key: str | None = None,
        base_url: str | None = None,
        timeout: int = 120,
    ) -> None:
        self._api_key = api_key or settings.xai_api_key or settings.grok_api_key
        self._base_url = (base_url or _XAI_RESPONSES_BASE_URL).rstrip("/")
        self._timeout = timeout

    @property
    def enabled(self) -> bool:
        return bool(self._api_key)

    def _require_enabled(self) -> None:
        if not self.enabled:
            raise RuntimeError(
                "xAI Responses API not configured. Set XAI_API_KEY or GROK_API_KEY in config/.env.local"
            )

    def _create_client(self) -> Any:
        import openai

        return openai.AsyncOpenAI(
            api_key=self._api_key,
            base_url=self._base_url,
            timeout=self._timeout,
        )

    @staticmethod
    def _prepare_tools(
        tools: Iterable[dict[str, Any]] | None,
    ) -> tuple[list[dict[str, Any]] | None, dict[str, Any] | None]:
        if tools is None:
            return None, None

        raw_tools = list(tools)
        if not raw_tools:
            return [], None

        if all(
            isinstance(tool, dict)
            and isinstance(tool.get("type"), str)
            and tool["type"] in _SDK_NATIVE_TOOL_TYPES
            for tool in raw_tools
        ):
            return raw_tools, None

        # Some xAI-native tools (for example `x_search`) are not part of the
        # OpenAI SDK union yet, so we pass the raw payload through `extra_body`.
        return None, {"tools": raw_tools}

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

        sdk_tools, tool_extra_body = self._prepare_tools(tools)
        merged_extra_body = {
            **(extra_body or {}),
            **(tool_extra_body or {}),
        } or None

        create_kwargs = {
            "model": model,
            "input": input,
            "stream": stream,
        }
        optional_kwargs = {
            "tools": sdk_tools,
            "previous_response_id": previous_response_id,
            "include": include,
            "reasoning": reasoning,
            "instructions": instructions,
            "temperature": temperature,
            "max_output_tokens": max_output_tokens,
            "text": text,
            "tool_choice": tool_choice,
            "parallel_tool_calls": parallel_tool_calls,
            "max_tool_calls": max_tool_calls,
            "extra_body": merged_extra_body,
        }
        create_kwargs.update(
            {
                key: value
                for key, value in optional_kwargs.items()
                if value is not None
            }
        )

        client = self._create_client()
        result = await client.responses.create(**create_kwargs)
        if not stream:
            return result
        return self._stream_events(result)

    async def _stream_events(
        self,
        stream: Any,
    ) -> AsyncGenerator[ResponseStreamEvent, None]:
        function_calls_by_item_id: dict[str, Any] = {}
        source_map: dict[str, ResponseSource] = {}

        async for raw_event in stream:
            event_type = getattr(raw_event, "type", None)

            if event_type == "response.output_item.added":
                item = getattr(raw_event, "item", None)
                if getattr(item, "type", None) == "function_call":
                    item_id = getattr(item, "id", None)
                    if isinstance(item_id, str) and item_id:
                        function_calls_by_item_id[item_id] = item
                _collect_sources_from_web_search_item(item, source_map)
                continue

            if event_type == "response.output_item.done":
                item = getattr(raw_event, "item", None)
                if getattr(item, "type", None) == "function_call":
                    item_id = getattr(item, "id", None)
                    if isinstance(item_id, str) and item_id:
                        function_calls_by_item_id[item_id] = item
                _collect_sources_from_web_search_item(item, source_map)
                continue

            if event_type == "response.output_text.delta":
                delta = getattr(raw_event, "delta", None)
                if isinstance(delta, str) and delta:
                    yield ResponseTextDelta(text=delta)
                continue

            if event_type == "response.reasoning_summary_text.delta":
                delta = getattr(raw_event, "delta", None)
                if isinstance(delta, str) and delta:
                    yield ResponseReasoningDelta(text=delta)
                continue

            if event_type == "response.function_call_arguments.done":
                item_id = getattr(raw_event, "item_id", None)
                stored_item = (
                    function_calls_by_item_id.get(item_id)
                    if isinstance(item_id, str)
                    else None
                )
                call_id = getattr(stored_item, "call_id", None) or item_id
                tool_name = getattr(stored_item, "name", None) or getattr(
                    raw_event,
                    "name",
                    None,
                )
                arguments = getattr(raw_event, "arguments", None) or getattr(
                    stored_item,
                    "arguments",
                    None,
                )
                if (
                    isinstance(call_id, str)
                    and call_id
                    and isinstance(tool_name, str)
                    and tool_name
                    and isinstance(arguments, str)
                ):
                    yield ResponseToolCall(
                        call_id=call_id,
                        tool_name=tool_name,
                        arguments=arguments,
                    )
                continue

            if event_type == "response.completed":
                response = getattr(raw_event, "response", None)
                response_sources = extract_response_sources(response)
                for source in response_sources:
                    source_map.setdefault(source.url, source)

                usage = _coerce_usage(getattr(response, "usage", None))
                if usage["reasoning_tokens"] > 0:
                    yield ResponseReasoningUpdate(
                        reasoning_tokens=usage["reasoning_tokens"],
                    )

                yield ResponseCompleted(
                    response_id=str(getattr(response, "id", "")),
                    usage=usage,
                    sources=list(source_map.values()),
                )
                continue

            if event_type in {"response.failed", "response.error"}:
                error = getattr(raw_event, "error", None) or getattr(
                    getattr(raw_event, "response", None),
                    "error",
                    None,
                )
                message = getattr(error, "message", None) or str(error or "Responses request failed")
                raise RuntimeError(message)

    async def close(self) -> None:
        return None
