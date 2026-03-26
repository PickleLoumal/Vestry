from __future__ import annotations

import json
import time
from collections.abc import AsyncGenerator, Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from vestry.infrastructure.clients.responses_types import (
    ResponseCompleted,
    ResponseReasoningDelta,
    ResponseReasoningUpdate,
    ResponseSource,
    ResponseTextDelta,
    ResponseToolCall,
)

ToolHandler = Callable[[dict[str, Any]], Awaitable[Any]]


@dataclass(frozen=True, slots=True)
class RuntimeReasoningDelta:
    text: str


@dataclass(frozen=True, slots=True)
class RuntimeReasoning:
    reasoning_tokens: int


@dataclass(frozen=True, slots=True)
class RuntimeToolStart:
    call_id: str
    tool_name: str
    is_native: bool


@dataclass(frozen=True, slots=True)
class RuntimeToolEnd:
    call_id: str
    tool_name: str
    is_native: bool
    summary: str
    output: Any
    duration_ms: int
    facts: list[dict[str, Any]] | None = None


@dataclass(frozen=True, slots=True)
class RuntimeTextDelta:
    text: str


@dataclass(frozen=True, slots=True)
class RuntimeSource:
    url: str
    title: str | None = None
    source_type: str = "web"


@dataclass(frozen=True, slots=True)
class RuntimeCompleted:
    response_id: str
    usage: dict[str, int]


RuntimeEvent = (
    RuntimeReasoningDelta
    | RuntimeReasoning
    | RuntimeToolStart
    | RuntimeToolEnd
    | RuntimeTextDelta
    | RuntimeSource
    | RuntimeCompleted
)


def _parse_tool_arguments(arguments: str) -> dict[str, Any]:
    if not arguments.strip():
        return {}

    parsed = json.loads(arguments)
    if not isinstance(parsed, dict):
        raise ValueError("Function tool arguments must decode to a JSON object")
    return parsed


def _serialize_tool_output(output: Any) -> str:
    return json.dumps(
        output,
        ensure_ascii=False,
        separators=(",", ":"),
        default=str,
    )


def _tool_summary(tool_name: str, output: Any) -> str:
    if isinstance(output, dict):
        summary = output.get("summary")
        if isinstance(summary, str) and summary.strip():
            return summary.strip()
    return f"Completed {tool_name}"


def _tool_facts(output: Any) -> list[dict[str, Any]] | None:
    if not isinstance(output, dict):
        return None
    facts = output.get("facts")
    if not isinstance(facts, list):
        return None
    return [fact for fact in facts if isinstance(fact, dict)]


class ResponsesAgentLoop:
    def __init__(
        self,
        *,
        client: Any,
        custom_tool_handlers: dict[str, ToolHandler] | None = None,
    ) -> None:
        self._client = client
        self._custom_tool_handlers = custom_tool_handlers or {}

    async def run(
        self,
        *,
        model: str,
        input: Any,
        tools: list[dict[str, Any]] | None = None,
        include: list[str] | None = None,
        reasoning: dict[str, Any] | None = None,
        instructions: str | None = None,
        temperature: float | None = None,
        max_output_tokens: int | None = None,
        tool_choice: Any | None = None,
        parallel_tool_calls: bool | None = None,
        max_tool_calls: int | None = None,
        metadata: dict[str, str] | None = None,
    ) -> AsyncGenerator[RuntimeEvent, None]:
        current_input = input
        previous_response_id: str | None = None
        emitted_source_urls: set[str] = set()

        while True:
            yield RuntimeReasoning(reasoning_tokens=0)

            # xAI rejects instructions + previous_response_id together;
            # on follow-up turns the instructions are already embedded in
            # the response chain via previous_response_id.
            turn_instructions = instructions if previous_response_id is None else None

            stream = await self._client.create(
                model=model,
                input=current_input,
                tools=tools,
                include=include,
                reasoning=reasoning,
                instructions=turn_instructions,
                temperature=temperature,
                max_output_tokens=max_output_tokens,
                tool_choice=tool_choice,
                parallel_tool_calls=parallel_tool_calls,
                max_tool_calls=max_tool_calls,
                metadata=metadata,
                previous_response_id=previous_response_id,
                stream=True,
            )

            pending_tool_outputs: list[dict[str, Any]] = []
            last_completed: ResponseCompleted | None = None

            async for item in stream:
                if isinstance(item, ResponseTextDelta):
                    yield RuntimeTextDelta(text=item.text)
                    continue

                if isinstance(item, ResponseReasoningDelta):
                    yield RuntimeReasoningDelta(text=item.text)
                    continue

                if isinstance(item, ResponseReasoningUpdate):
                    yield RuntimeReasoning(reasoning_tokens=item.reasoning_tokens)
                    continue

                if isinstance(item, ResponseToolCall):
                    handler = self._custom_tool_handlers.get(item.tool_name)
                    if handler is None:
                        raise KeyError(f"No handler registered for tool {item.tool_name!r}")

                    arguments = _parse_tool_arguments(item.arguments)
                    yield RuntimeToolStart(
                        call_id=item.call_id,
                        tool_name=item.tool_name,
                        is_native=False,
                    )

                    started_at = time.perf_counter()
                    output = await handler(arguments)
                    duration_ms = int((time.perf_counter() - started_at) * 1000)
                    summary = _tool_summary(item.tool_name, output)
                    facts = _tool_facts(output)

                    yield RuntimeToolEnd(
                        call_id=item.call_id,
                        tool_name=item.tool_name,
                        is_native=False,
                        summary=summary,
                        output=output,
                        duration_ms=duration_ms,
                        facts=facts,
                    )

                    pending_tool_outputs.append(
                        {
                            "type": "function_call_output",
                            "call_id": item.call_id,
                            "output": _serialize_tool_output(output),
                        }
                    )
                    continue

                if isinstance(item, ResponseCompleted):
                    last_completed = item
                    for source in item.sources:
                        if source.url in emitted_source_urls:
                            continue
                        emitted_source_urls.add(source.url)
                        yield RuntimeSource(
                            url=source.url,
                            title=source.title,
                            source_type=source.source_type,
                        )

            if last_completed is None:
                raise RuntimeError("Responses stream completed without terminal ResponseCompleted event")

            if pending_tool_outputs:
                current_input = pending_tool_outputs
                previous_response_id = last_completed.response_id
                continue

            yield RuntimeCompleted(
                response_id=last_completed.response_id,
                usage=last_completed.usage,
            )
            return
