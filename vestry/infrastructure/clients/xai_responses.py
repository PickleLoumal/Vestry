from __future__ import annotations

import copy
import json
import time
from collections.abc import AsyncGenerator, Iterable
from dataclasses import replace
from typing import Any

import httpx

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
    ResponseWebSearchActivity,
    response_web_search_activity_from_item,
)
from vestry.logging import get_logger
from vestry.runtime.provider_credentials import resolve_provider_api_key
from vestry.runtime.run_latency import run_id_from_metadata, run_latency_registry

logger = get_logger(__name__)

_XAI_RESPONSES_BASE_URL = "https://api.x.ai/v1"
_UNSUPPORTED_XAI_RESPONSE_ARGS = {"metadata"}
_CONTINUATION_SCHEMA_VERSION = 1
_CONTINUATION_PROVIDER = "xai_responses"


def _input_items(value: Any) -> list[Any]:
    if value is None:
        return []
    if isinstance(value, list):
        return copy.deepcopy(value)
    if isinstance(value, str):
        return [{"role": "user", "content": value}]
    return [copy.deepcopy(value)]


def _load_continuation_state(state: dict[str, Any]) -> tuple[list[Any], str | None]:
    if state.get("schema_version") != _CONTINUATION_SCHEMA_VERSION:
        raise ValueError("Unsupported xAI Responses continuation schema version")
    if state.get("provider") != _CONTINUATION_PROVIDER:
        raise ValueError("Continuation state belongs to a different provider")
    prior_input = state.get("input")
    if not isinstance(prior_input, list):
        raise ValueError("xAI Responses continuation state is missing input items")
    instructions = state.get("instructions")
    if instructions is not None and not isinstance(instructions, str):
        raise ValueError("xAI Responses continuation instructions must be text")
    return _continuation_output_items(prior_input), instructions


def _continuation_output_items(value: Any) -> list[Any]:
    """Keep replay items in the exact shape required by xAI continuations."""

    if not isinstance(value, list):
        return []
    items = copy.deepcopy(value)
    for item in items:
        if not isinstance(item, dict) or item.get("type") != "reasoning":
            continue
        # Grok 4.5 treats encrypted_content and the surrounding reasoning item
        # as one opaque compaction envelope. Removing even an empty `summary`
        # makes the next Responses request fail with "Could not decode the
        # compaction blob". Preserve encrypted items byte-for-byte at the JSON
        # value level; they remain internal and are never rendered to the user.
        if isinstance(item.get("encrypted_content"), str):
            continue

        # Older responses without an encrypted continuation blob can still be
        # sanitized because they are not replayable compaction envelopes.
        item.pop("content", None)
        item.pop("text", None)
        item.pop("reasoning_text", None)
        item.pop("summary", None)
    return items


def _native_assistant_message_phase(value: Any) -> AssistantMessagePhase | None:
    if value == "commentary":
        return "commentary"
    if value == "final_answer":
        return "final_answer"
    return None


def _assistant_message_phase(value: Any) -> AssistantMessagePhase:
    """Preserve the optional provider phase without semantic inference."""
    return _native_assistant_message_phase(value)


def _event_output_index(value: Any) -> int | None:
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    return None


def _optional_nonnegative_int(value: Any) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return None


def _message_output_text(item: dict[str, Any]) -> str:
    text_parts: list[str] = []
    for part in item.get("content") or []:
        if not isinstance(part, dict) or part.get("type") != "output_text":
            continue
        text = part.get("text")
        if isinstance(text, str):
            text_parts.append(text)
    return "".join(text_parts)


def _coerce_usage(usage: dict[str, Any] | None) -> dict[str, int]:
    return normalized_usage_dict(usage)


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


class XAIResponsesClient:
    def __init__(
        self,
        *,
        api_key: str | None = None,
        base_url: str | None = None,
        timeout: int = 300,
    ) -> None:
        self._explicit_api_key = api_key
        self._base_url = (base_url or _XAI_RESPONSES_BASE_URL).rstrip("/")
        self._timeout = timeout
        self._http: httpx.AsyncClient | None = None
        self._continuations: dict[str, dict[str, Any]] = {}

    @property
    def enabled(self) -> bool:
        return bool(self._api_key())

    def _api_key(self) -> str | None:
        return resolve_provider_api_key(
            "xai",
            explicit=self._explicit_api_key,
            deployment_fallback=settings.xai_api_key or settings.grok_api_key,
        )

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
                    "Content-Type": "application/json",
                },
                timeout=httpx.Timeout(self._timeout, connect=30),
            )
        return self._http

    async def prewarm_transport(self) -> None:
        """Open the reusable provider HTTP/TLS connection without a model call."""

        if not self.enabled:
            return
        response = await self._get_http().head(
            self._base_url,
            headers={"Authorization": f"Bearer {self._api_key()}"},
            timeout=httpx.Timeout(5.0, connect=5.0),
        )
        await response.aread()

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
        _ = metadata
        body: dict[str, Any] = {
            "model": model,
            "input": input,
            "stream": stream,
            # Never make tool continuation depend on xAI's default 30-day
            # response retention. Vestry persists a local stateless checkpoint
            # containing the exact output items required for the next request.
            "store": False,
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
        continuation_state: dict[str, Any] | None = None,
    ) -> Any | AsyncGenerator[ResponseStreamEvent, None]:
        self._require_enabled()
        _ = extra_body

        raw_tools = list(tools) if tools is not None else None

        restored_state: dict[str, Any] | None = None
        if continuation_state is not None:
            restored_state = dict(continuation_state)
        elif previous_response_id is not None:
            restored_state = self._continuations.pop(previous_response_id, None)
            if restored_state is None:
                raise RuntimeError(
                    "xAI Responses continuation state is unavailable; refusing "
                    "to depend on remotely stored response history"
                )

        if restored_state is not None:
            prior_input, restored_instructions = _load_continuation_state(
                restored_state
            )
            input = [*prior_input, *_input_items(input)]
            if restored_instructions is not None:
                instructions = restored_instructions
            previous_response_id = None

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
        started_at = time.perf_counter()

        if not stream:
            resp = await client.post(
                "/responses",
                content=json.dumps(body),
                headers={"Authorization": f"Bearer {self._api_key()}"},
            )
            if resp.status_code >= 400:
                raise RuntimeError(
                    f"xAI API error {resp.status_code}: {resp.text[:1000]}"
                )
            payload = resp.json()
            await record_ai_usage(
                provider="xai",
                model=model,
                usage=payload.get("usage"),
                metadata=metadata,
                duration_ms=int((time.perf_counter() - started_at) * 1000),
            )
            return payload

        return self._stream_sse(
            client,
            body,
            model=model,
            metadata=metadata,
            started_at=started_at,
        )

    async def _stream_sse(
        self,
        client: httpx.AsyncClient,
        body: dict[str, Any],
        *,
        model: str,
        metadata: dict[str, str] | None,
        started_at: float,
    ) -> AsyncGenerator[ResponseStreamEvent, None]:
        function_calls: dict[str, dict[str, Any]] = {}
        assistant_messages: dict[str, dict[str, Any]] = {}
        web_search_items: dict[str, dict[str, Any]] = {}
        started_web_search_ids: set[str] = set()
        completed_web_search_ids: set[str] = set()
        buffered_turn_events: list[ResponseStreamEvent] = []
        reasoning_started = False
        usage_recorded = False

        async with client.stream(
            "POST",
            "/responses",
            content=json.dumps(body),
            headers={"Authorization": f"Bearer {self._api_key()}"},
        ) as resp:
            run_id = run_id_from_metadata(metadata)
            if run_id is not None:
                run_latency_registry.mark(
                    run_id,
                    "provider_headers",
                    attributes={"provider": "xai", "model": model},
                )
            if resp.status_code >= 400:
                error_body = await resp.aread()
                raise RuntimeError(
                    f"xAI API error {resp.status_code}: "
                    f"{error_body.decode(errors='replace')[:1000]}"
                )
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
                                "provider": "xai",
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
                        evt,
                        data,
                        function_calls,
                        assistant_messages,
                        web_search_items,
                        started_web_search_ids,
                        completed_web_search_ids,
                        request_input=body.get("input"),
                        request_instructions=(
                            body.get("instructions")
                            if isinstance(body.get("instructions"), str)
                            else None
                        ),
                    ):
                        if isinstance(result, ResponseWebSearchActivity):
                            yield result
                            continue
                        if isinstance(
                            result,
                            ResponseAssistantMessageStart
                            | ResponseAssistantMessageDelta
                            | ResponseAssistantMessageDone
                            | ResponseToolCall,
                        ):
                            buffered_turn_events.append(result)
                            continue
                        if isinstance(result, ResponseReasoningUpdate):
                            if not reasoning_started:
                                reasoning_started = True
                                yield result
                            continue
                        if isinstance(result, ResponseCompleted):
                            if not usage_recorded:
                                await record_ai_usage(
                                    provider="xai",
                                    model=model,
                                    usage=result.usage,
                                    cost_usd_ticks=result.cost_usd_ticks,
                                    metadata=metadata,
                                    duration_ms=int(
                                        (time.perf_counter() - started_at) * 1000
                                    ),
                                )
                                usage_recorded = True
                            for buffered_event in buffered_turn_events:
                                if isinstance(
                                    buffered_event,
                                    ResponseAssistantMessageStart
                                    | ResponseAssistantMessageDelta
                                    | ResponseAssistantMessageDone,
                                ):
                                    stored = assistant_messages.get(
                                        buffered_event.item_id,
                                        {},
                                    )
                                    phase = _native_assistant_message_phase(
                                        stored.get("phase")
                                    )
                                    yield replace(buffered_event, phase=phase)
                                else:
                                    yield buffered_event
                            buffered_turn_events.clear()
                        yield result

    def _process_event(
        self,
        evt: str,
        data: dict[str, Any],
        function_calls: dict[str, dict[str, Any]],
        assistant_messages: dict[str, dict[str, Any]],
        web_search_items: dict[str, dict[str, Any]],
        started_web_search_ids: set[str],
        completed_web_search_ids: set[str],
        *,
        request_input: Any = None,
        request_instructions: str | None = None,
    ) -> list[ResponseStreamEvent]:
        results: list[ResponseStreamEvent] = []

        if evt == "response.output_item.added":
            item = data.get("item") or {}
            if item.get("type") == "message":
                item_id = item.get("id")
                output_index = _event_output_index(data.get("output_index"))
                if isinstance(item_id, str) and item_id and output_index is not None:
                    native_phase = _native_assistant_message_phase(item.get("phase"))
                    assistant_messages[item_id] = {
                        "phase": native_phase,
                        "output_index": output_index,
                    }
                    results.append(
                        ResponseAssistantMessageStart(
                            item_id=item_id,
                            phase=_assistant_message_phase(native_phase),
                            output_index=output_index,
                        )
                    )
            if item.get("type") == "reasoning":
                results.append(ResponseReasoningUpdate(reasoning_tokens=0))
            if item.get("type") == "function_call":
                item_id = item.get("id")
                if isinstance(item_id, str) and item_id:
                    function_calls[item_id] = {
                        **item,
                        "_output_index": _event_output_index(
                            data.get("output_index")
                        ),
                    }
            if isinstance(item, dict) and item.get("type") == "web_search_call":
                item_id = item.get("id")
                if isinstance(item_id, str) and item_id:
                    output_index = _event_output_index(data.get("output_index"))
                    web_search_items[item_id] = {
                        **item,
                        "_output_index": output_index,
                    }
                    if item_id not in started_web_search_ids:
                        activity = response_web_search_activity_from_item(
                            item,
                            status="started",
                            output_index=output_index,
                        )
                        if activity is not None:
                            started_web_search_ids.add(item_id)
                            results.append(activity)

        elif evt == "response.output_item.done":
            item = data.get("item") or {}
            if item.get("type") == "message":
                item_id = item.get("id")
                stored = (
                    assistant_messages.get(item_id, {})
                    if isinstance(item_id, str)
                    else {}
                )
                output_index = _event_output_index(data.get("output_index"))
                if output_index is None:
                    output_index = _event_output_index(stored.get("output_index"))
                native_phase = _native_assistant_message_phase(item.get("phase"))
                if native_phase is None:
                    native_phase = _native_assistant_message_phase(
                        stored.get("phase")
                    )
                phase = _assistant_message_phase(native_phase)
                if isinstance(item_id, str) and item_id and output_index is not None:
                    assistant_messages[item_id] = {
                        "phase": native_phase,
                        "output_index": output_index,
                    }
                    results.append(
                        ResponseAssistantMessageDone(
                            item_id=item_id,
                            phase=phase,
                            text=_message_output_text(item),
                            output_index=output_index,
                        )
                    )
            if item.get("type") == "function_call":
                item_id = item.get("id")
                if isinstance(item_id, str) and item_id:
                    prior = function_calls.get(item_id, {})
                    output_index = _event_output_index(data.get("output_index"))
                    if output_index is None:
                        output_index = _event_output_index(
                            prior.get("_output_index")
                        )
                    function_calls[item_id] = {
                        **item,
                        "_output_index": output_index,
                    }
            if isinstance(item, dict) and item.get("type") == "web_search_call":
                item_id = item.get("id")
                if isinstance(item_id, str) and item_id:
                    prior = web_search_items.get(item_id, {})
                    output_index = _event_output_index(data.get("output_index"))
                    if output_index is None:
                        output_index = _event_output_index(prior.get("_output_index"))
                    complete_item = {**prior, **item, "_output_index": output_index}
                    web_search_items[item_id] = complete_item
                    if item_id not in started_web_search_ids:
                        started = response_web_search_activity_from_item(
                            complete_item,
                            status="started",
                            output_index=output_index,
                        )
                        if started is not None:
                            started_web_search_ids.add(item_id)
                            results.append(started)
                    if item_id not in completed_web_search_ids:
                        completed = response_web_search_activity_from_item(
                            complete_item,
                            status="completed",
                            output_index=output_index,
                        )
                        if completed is not None:
                            completed_web_search_ids.add(item_id)
                            results.append(completed)

        elif evt in {
            "response.web_search_call.in_progress",
            "response.web_search_call.searching",
            "response.web_search_call.completed",
        }:
            item_id = data.get("item_id")
            if not isinstance(item_id, str) or not item_id:
                return results
            prior = web_search_items.get(item_id, {})
            raw_item = data.get("item")
            item = (
                {**prior, **raw_item}
                if isinstance(raw_item, dict)
                else {**prior, "type": "web_search_call", "id": item_id}
            )
            output_index = _event_output_index(data.get("output_index"))
            if output_index is None:
                output_index = _event_output_index(prior.get("_output_index"))
            item["_output_index"] = output_index
            web_search_items[item_id] = item
            if item_id not in started_web_search_ids:
                started = response_web_search_activity_from_item(
                    item,
                    status="started",
                    output_index=output_index,
                )
                if started is not None:
                    started_web_search_ids.add(item_id)
                    results.append(started)
        elif evt == "response.output_text.delta":
            delta = data.get("delta")
            item_id = data.get("item_id")
            stored = (
                assistant_messages.get(item_id, {})
                if isinstance(item_id, str)
                else {}
            )
            output_index = _event_output_index(data.get("output_index"))
            if output_index is None:
                output_index = _event_output_index(stored.get("output_index"))
            phase = _assistant_message_phase(stored.get("phase"))
            if (
                isinstance(item_id, str)
                and item_id
                and output_index is not None
                and isinstance(delta, str)
                and delta
            ):
                results.append(
                    ResponseAssistantMessageDelta(
                        item_id=item_id,
                        phase=phase,
                        text=delta,
                        output_index=output_index,
                    )
                )

        elif evt in (
            "response.reasoning_summary_text.delta",
            "response.reasoning_text.delta",
        ):
            if isinstance(data.get("delta"), str) and data["delta"]:
                results.append(ResponseReasoningUpdate(reasoning_tokens=0))

        elif evt == "response.function_call_arguments.done":
            item_id = data.get("item_id")
            stored = function_calls.get(item_id, {}) if isinstance(item_id, str) else {}
            call_id = stored.get("call_id") or item_id
            tool_name = stored.get("name") or data.get("name")
            arguments = data.get("arguments") or stored.get("arguments")
            output_index = _event_output_index(data.get("output_index"))
            if output_index is None:
                output_index = _event_output_index(stored.get("_output_index"))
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
                        item_id=item_id,
                        output_index=output_index,
                    )
                )

        elif evt == "response.completed":
            response = data.get("response") or {}

            for item in response.get("output") or []:
                if not isinstance(item, dict) or item.get("type") != "web_search_call":
                    continue
                item_id = item.get("id")
                if not isinstance(item_id, str) or not item_id:
                    continue
                prior = web_search_items.get(item_id, {})
                output_index = _event_output_index(prior.get("_output_index"))
                complete_item = {**prior, **item, "_output_index": output_index}
                web_search_items[item_id] = complete_item
                if item_id not in started_web_search_ids:
                    started = response_web_search_activity_from_item(
                        complete_item,
                        status="started",
                        output_index=output_index,
                    )
                    if started is not None:
                        started_web_search_ids.add(item_id)
                        results.append(started)
                if item_id not in completed_web_search_ids:
                    completed = response_web_search_activity_from_item(
                        complete_item,
                        status="completed",
                        output_index=output_index,
                    )
                    if completed is not None:
                        completed_web_search_ids.add(item_id)
                        results.append(completed)

            provider_usage = response.get("usage")
            usage = _coerce_usage(provider_usage)
            raw_usage = provider_usage or {}
            cost_usd_ticks = _optional_nonnegative_int(
                raw_usage.get("cost_in_usd_ticks")
            )
            response_id = str(response.get("id", ""))
            continuation = {
                "schema_version": _CONTINUATION_SCHEMA_VERSION,
                "provider": _CONTINUATION_PROVIDER,
                "input": [
                    *_input_items(request_input),
                    *_continuation_output_items(response.get("output")),
                ],
                "instructions": request_instructions,
            }
            if response_id:
                self._continuations[response_id] = continuation

            results.append(
                ResponseCompleted(
                    response_id=response_id,
                    usage=usage,
                    usage_reported=isinstance(provider_usage, dict),
                    active_context_tokens=reported_active_context_tokens(
                        provider_usage
                    ),
                    continuation_state=continuation,
                    cost_usd_ticks=cost_usd_ticks,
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
        self._continuations.clear()
        if self._http and not self._http.is_closed:
            await self._http.aclose()
            self._http = None
