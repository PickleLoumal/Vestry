from __future__ import annotations

import json
from collections.abc import AsyncGenerator, Iterable
from typing import Any

import httpx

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
_UNSUPPORTED_XAI_RESPONSE_ARGS = {"metadata"}


def _coerce_usage(usage: dict[str, Any] | None) -> dict[str, int]:
    if not usage:
        return {"input_tokens": 0, "output_tokens": 0, "reasoning_tokens": 0}

    details = usage.get("output_tokens_details") or {}
    return {
        "input_tokens": int(usage.get("input_tokens", 0) or 0),
        "output_tokens": int(usage.get("output_tokens", 0) or 0),
        "reasoning_tokens": int(details.get("reasoning_tokens", 0) or 0),
    }


def _response_output_text(response: dict[str, Any]) -> str:
    output = response.get("output")
    if not isinstance(output, list):
        return ""

    text_parts: list[str] = []
    for item in output:
        if item.get("type") != "message":
            continue
        for part in item.get("content") or []:
            if part.get("type") != "output_text":
                continue
            text = part.get("text")
            if isinstance(text, str) and text:
                text_parts.append(text)
    return "".join(text_parts)


def extract_response_text(response: Any) -> str:
    if isinstance(response, dict):
        return _response_output_text(response).strip()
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
    return "".join(text_parts).strip()


def _extract_reasoning_summary(response: dict[str, Any]) -> str:
    """Pull human-readable summary_text from reasoning output items.

    xAI may include a ``type: "reasoning"`` output item whose ``summary``
    array contains ``{type: "summary_text", text: "…"}`` entries.  When the
    streaming session did *not* deliver ``reasoning_summary_text.delta``
    events (common for grok-4), this gives us the same content as a
    one-shot fallback so the frontend can display it in the thinking
    timeline.
    """
    parts: list[str] = []
    for item in response.get("output") or []:
        if not isinstance(item, dict) or item.get("type") != "reasoning":
            continue
        for entry in item.get("summary") or []:
            if isinstance(entry, dict) and entry.get("type") == "summary_text":
                text = entry.get("text")
                if isinstance(text, str) and text.strip():
                    parts.append(text.strip())
    return "\n".join(parts)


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


def _collect_sources_from_item(
    item: dict[str, Any],
    source_map: dict[str, ResponseSource],
) -> None:
    if item.get("type") != "web_search_call":
        return
    action = item.get("action") or {}
    sources = action.get("sources")
    if not isinstance(sources, list):
        return
    for source in sources:
        _add_source(
            source_map,
            url=source.get("url") if isinstance(source, dict) else None,
            title=source.get("title") if isinstance(source, dict) else None,
            source_type="web",
        )


def extract_response_sources(response: Any) -> list[ResponseSource]:
    if isinstance(response, dict):
        output = response.get("output", [])
    else:
        output = getattr(response, "output", None)
    if not isinstance(output, list):
        return []

    source_map: dict[str, ResponseSource] = {}
    for item in output:
        if isinstance(item, dict):
            _collect_sources_from_item(item, source_map)
        else:
            _collect_sources_from_item(
                {
                    "type": getattr(item, "type", None),
                    "action": {
                        "sources": getattr(
                            getattr(item, "action", None), "sources", None
                        )
                    },
                },
                source_map,
            )
    return list(source_map.values())


class XAIResponsesClient:
    def __init__(
        self,
        *,
        api_key: str | None = None,
        base_url: str | None = None,
        timeout: int = 300,
    ) -> None:
        self._api_key = api_key or settings.xai_api_key or settings.grok_api_key
        self._base_url = (base_url or _XAI_RESPONSES_BASE_URL).rstrip("/")
        self._timeout = timeout
        self._http: httpx.AsyncClient | None = None

    @property
    def enabled(self) -> bool:
        return bool(self._api_key)

    def _require_enabled(self) -> None:
        if not self.enabled:
            raise RuntimeError(
                "xAI Responses API not configured. "
                "Set XAI_API_KEY or GROK_API_KEY in config/.env.local"
            )

    def _get_http(self) -> httpx.AsyncClient:
        if self._http is None or self._http.is_closed:
            self._http = httpx.AsyncClient(
                base_url=self._base_url,
                headers={
                    "Authorization": f"Bearer {self._api_key}",
                    "Content-Type": "application/json",
                },
                timeout=httpx.Timeout(self._timeout, connect=30),
            )
        return self._http

    def _build_body(
        self,
        *,
        model: str,
        input: Any,
        stream: bool,
        tools: list[dict[str, Any]] | None,
        previous_response_id: str | None,
        include: list[str] | None,
        reasoning: dict[str, Any] | None,
        instructions: str | None,
        temperature: float | None,
        max_output_tokens: int | None,
        text: dict[str, Any] | None,
        tool_choice: Any | None,
        parallel_tool_calls: bool | None,
        max_tool_calls: int | None,
        metadata: dict[str, str] | None,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {
            "model": model,
            "input": input,
            "stream": stream,
        }
        _optionals: dict[str, Any] = {
            "tools": tools,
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
        }
        body.update({k: v for k, v in _optionals.items() if v is not None})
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
    ) -> Any | AsyncGenerator[ResponseStreamEvent, None]:
        self._require_enabled()

        raw_tools = list(tools) if tools is not None else None

        body = self._build_body(
            model=model,
            input=input,
            stream=stream,
            tools=raw_tools,
            previous_response_id=previous_response_id,
            include=include,
            reasoning=reasoning,
            instructions=instructions,
            temperature=temperature,
            max_output_tokens=max_output_tokens,
            text=text,
            tool_choice=tool_choice,
            parallel_tool_calls=parallel_tool_calls,
            max_tool_calls=max_tool_calls,
            metadata=metadata,
        )

        client = self._get_http()

        if not stream:
            resp = await client.post("/responses", content=json.dumps(body))
            resp.raise_for_status()
            return resp.json()

        return self._stream_sse(client, body)

    async def _stream_sse(
        self,
        client: httpx.AsyncClient,
        body: dict[str, Any],
    ) -> AsyncGenerator[ResponseStreamEvent, None]:
        function_calls: dict[str, dict[str, Any]] = {}
        source_map: dict[str, ResponseSource] = {}
        got_reasoning_deltas = False

        async with client.stream(
            "POST",
            "/responses",
            content=json.dumps(body),
        ) as resp:
            resp.raise_for_status()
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
                        continue

                    evt = data.get("type", "")

                    for result in self._process_event(
                        evt, data, function_calls, source_map,
                        got_reasoning_deltas=got_reasoning_deltas,
                    ):
                        if isinstance(result, ResponseReasoningDelta):
                            got_reasoning_deltas = True
                        yield result

    def _process_event(
        self,
        evt: str,
        data: dict[str, Any],
        function_calls: dict[str, dict[str, Any]],
        source_map: dict[str, ResponseSource],
        *,
        got_reasoning_deltas: bool = False,
    ) -> list[ResponseStreamEvent]:
        results: list[ResponseStreamEvent] = []

        if evt == "response.output_item.added":
            item = data.get("item") or {}
            if item.get("type") == "reasoning":
                results.append(ResponseReasoningUpdate(reasoning_tokens=0))
            if item.get("type") == "function_call":
                item_id = item.get("id")
                if isinstance(item_id, str) and item_id:
                    function_calls[item_id] = item
            if isinstance(item, dict):
                _collect_sources_from_item(item, source_map)

        elif evt == "response.output_item.done":
            item = data.get("item") or {}
            if item.get("type") == "function_call":
                item_id = item.get("id")
                if isinstance(item_id, str) and item_id:
                    function_calls[item_id] = item
            if isinstance(item, dict):
                _collect_sources_from_item(item, source_map)

        elif evt == "response.output_text.delta":
            delta = data.get("delta")
            if isinstance(delta, str) and delta:
                results.append(ResponseTextDelta(text=delta))

        elif evt in (
            "response.reasoning_summary_text.delta",
            "response.reasoning_text.delta",
        ):
            delta = data.get("delta")
            if isinstance(delta, str) and delta:
                results.append(ResponseReasoningDelta(text=delta))

        elif evt == "response.function_call_arguments.done":
            item_id = data.get("item_id")
            stored = function_calls.get(item_id, {}) if isinstance(item_id, str) else {}
            call_id = stored.get("call_id") or item_id
            tool_name = stored.get("name") or data.get("name")
            arguments = data.get("arguments") or stored.get("arguments")
            if (
                isinstance(call_id, str)
                and call_id
                and isinstance(tool_name, str)
                and tool_name
                and isinstance(arguments, str)
            ):
                results.append(
                    ResponseToolCall(
                        call_id=call_id,
                        tool_name=tool_name,
                        arguments=arguments,
                    )
                )

        elif evt == "response.completed":
            response = data.get("response") or {}

            if not got_reasoning_deltas:
                summary_text = _extract_reasoning_summary(response)
                if summary_text:
                    results.append(ResponseReasoningDelta(text=summary_text))

            for item in response.get("output") or []:
                if isinstance(item, dict):
                    _collect_sources_from_item(item, source_map)

            usage = _coerce_usage(response.get("usage"))

            results.append(
                ResponseCompleted(
                    response_id=str(response.get("id", "")),
                    usage=usage,
                    sources=list(source_map.values()),
                )
            )

        elif evt in {"response.failed", "response.error"}:
            error = data.get("error") or (data.get("response") or {}).get("error")
            message = "Responses request failed"
            if isinstance(error, dict):
                message = error.get("message", message)
            elif isinstance(error, str):
                message = error
            raise RuntimeError(message)

        return results

    async def close(self) -> None:
        if self._http and not self._http.is_closed:
            await self._http.aclose()
            self._http = None
