"""
DeepSeek wired into Vestry's **Responses-native** orchestrator path.

DeepSeek's HTTP API is OpenAI-compatible ``POST /chat/completions`` only — there is no
``/v1/responses`` endpoint. This module still implements the same ``create()`` stream
contract as :class:`XAIResponsesClient`, so :class:`ResponsesAgentLoop` (the project's
"Responses API" integration surface) is unchanged.

Docs: https://api-docs.deepseek.com/
"""

from __future__ import annotations

import json
import uuid
from collections.abc import AsyncGenerator, Iterable
from dataclasses import dataclass, field
from typing import Any

from vestry.config import settings
from vestry.infrastructure.clients.responses_types import (
    ResponseCompleted,
    ResponseReasoningDelta,
    ResponseReasoningUpdate,
    ResponseStreamEvent,
    ResponseTextDelta,
    ResponseToolCall,
)
from vestry.logging import get_logger

logger = get_logger(__name__)


def _coerce_usage(raw: object | None) -> dict[str, int]:
    if not isinstance(raw, dict):
        return {"input_tokens": 0, "output_tokens": 0, "reasoning_tokens": 0}
    details = raw.get("completion_tokens_details")
    reasoning = 0
    if isinstance(details, dict):
        reasoning = int(details.get("reasoning_tokens", 0) or 0)
    return {
        "input_tokens": int(raw.get("prompt_tokens", 0) or 0),
        "output_tokens": int(raw.get("completion_tokens", 0) or 0),
        "reasoning_tokens": reasoning,
    }


@dataclass
class _DeepSeekState:
    """Multi-turn context; DeepSeek is stateless like Gemini."""

    messages: list[dict[str, Any]]


@dataclass
class _ToolAccum:
    call_id: str = ""
    name: str = ""
    arguments: str = ""
    emitted: bool = False


@dataclass
class _ToolBuffers:
    by_index: dict[int, _ToolAccum] = field(default_factory=dict)

    def apply_delta(self, raw_tc: Any) -> None:
        idx = int(getattr(raw_tc, "index", 0) or 0)
        buf = self.by_index.setdefault(idx, _ToolAccum())
        tid = getattr(raw_tc, "id", None)
        if isinstance(tid, str) and tid:
            buf.call_id = tid
        fn = getattr(raw_tc, "function", None)
        if fn is not None:
            n = getattr(fn, "name", None)
            if isinstance(n, str) and n:
                buf.name = n
            a = getattr(fn, "arguments", None)
            if isinstance(a, str) and a:
                buf.arguments += a

    def pop_completed(self) -> list[tuple[str, str, str]]:
        """Return (call_id, name, arguments) for newly completed tools (index order)."""
        done: list[tuple[str, str, str]] = []
        for idx in sorted(self.by_index.keys()):
            buf = self.by_index[idx]
            if buf.emitted or not buf.call_id or not buf.name or not buf.arguments:
                continue
            try:
                parsed = json.loads(buf.arguments)
            except json.JSONDecodeError:
                continue
            if not isinstance(parsed, dict):
                continue
            buf.emitted = True
            done.append((buf.call_id, buf.name, buf.arguments))
        return done

    def assistant_tool_calls_openai(self) -> list[dict[str, Any]]:
        """OpenAI ``tool_calls`` entries for the assistant turn (index order)."""
        out: list[dict[str, Any]] = []
        for idx in sorted(self.by_index.keys()):
            buf = self.by_index[idx]
            if not buf.call_id or not buf.name or not buf.arguments:
                continue
            try:
                json.loads(buf.arguments)
            except json.JSONDecodeError:
                continue
            out.append(
                {
                    "id": buf.call_id,
                    "type": "function",
                    "function": {"name": buf.name, "arguments": buf.arguments},
                }
            )
        return out


class DeepSeekResponsesClient:
    """
    Adapts DeepSeek chat completions streaming to the Responses loop event stream.
    """

    def __init__(
        self,
        *,
        api_key: str | None = None,
        base_url: str | None = None,
        timeout: int = 300,
    ) -> None:
        self._api_key = api_key or settings.deepseek_api_key
        self._base_url = (base_url or settings.deepseek_base_url).rstrip("/")
        self._timeout = timeout
        self._conversations: dict[str, _DeepSeekState] = {}

    @property
    def enabled(self) -> bool:
        return bool(self._api_key)

    def _require_enabled(self) -> None:
        if not self.enabled:
            raise RuntimeError(
                "DeepSeek API not configured. Set DEEPSEEK_API_KEY in config/.env.local"
            )

    @staticmethod
    def _tools_to_openai(
        tools: list[dict[str, Any]] | None,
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
        return declarations or None

    @staticmethod
    def _sanitize_assistant_message(msg: dict[str, Any]) -> dict[str, Any]:
        """Strip fields DeepSeek rejects on replay (e.g. ``reasoning_content``)."""
        out: dict[str, Any] = {"role": "assistant"}
        if "content" in msg:
            out["content"] = msg["content"]
        if msg.get("tool_calls"):
            out["tool_calls"] = msg["tool_calls"]
        return out

    def _tool_outputs_to_messages(
        self,
        outputs: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for item in outputs:
            cid = item.get("call_id", "")
            raw = item.get("output", "")
            content = (
                raw if isinstance(raw, str) else json.dumps(raw, ensure_ascii=False)
            )
            out.append({"role": "tool", "tool_call_id": str(cid), "content": content})
        return out

    def _init_state_from_input(
        self,
        input_msgs: list[dict[str, Any]],
    ) -> _DeepSeekState:
        openai_msgs: list[dict[str, Any]] = []
        for m in input_msgs:
            role = m.get("role", "")
            content = m.get("content", "")
            if role in ("system", "user"):
                openai_msgs.append({"role": role, "content": content})
            # assistant / tool turns are only restored from state, not raw input
        return _DeepSeekState(messages=openai_msgs)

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
        _ = (
            include,
            reasoning,
            instructions,
            text,
            tool_choice,
            parallel_tool_calls,
            max_tool_calls,
            metadata,
            extra_body,
        )
        self._require_enabled()
        raw_tools = list(tools) if tools is not None else None
        if not stream:
            raise NotImplementedError(
                "DeepSeek client only supports streaming in the orchestrator path"
            )
        return self._stream_turn(
            model=model,
            input_payload=input,
            tools=raw_tools,
            previous_response_id=previous_response_id,
            temperature=temperature,
            max_output_tokens=max_output_tokens,
        )

    async def _stream_turn(
        self,
        *,
        model: str,
        input_payload: Any,
        tools: list[dict[str, Any]] | None,
        previous_response_id: str | None,
        temperature: float | None,
        max_output_tokens: int | None,
    ) -> AsyncGenerator[ResponseStreamEvent, None]:
        import openai

        openai_tools = self._tools_to_openai(tools)
        api_model = model
        if openai_tools and model == settings.deepseek_reasoning_model:
            logger.info(
                "deepseek_coerce_chat_for_tools",
                requested=model,
                using=settings.deepseek_model,
            )
            api_model = settings.deepseek_model

        state: _DeepSeekState
        if previous_response_id and previous_response_id in self._conversations:
            state = self._conversations.pop(previous_response_id)
            if isinstance(input_payload, list):
                state.messages.extend(self._tool_outputs_to_messages(input_payload))
        else:
            if not isinstance(input_payload, list):
                raise TypeError("DeepSeek expected list input on first turn")
            state = self._init_state_from_input(input_payload)

        try:
            import openai
        except ImportError as e:
            raise RuntimeError("openai package required for DeepSeek client") from e

        client = openai.AsyncOpenAI(
            api_key=self._api_key,
            base_url=self._base_url,
            timeout=self._timeout,
        )

        kwargs: dict[str, Any] = {
            "model": api_model,
            "messages": state.messages,
            "stream": True,
        }
        if openai_tools:
            kwargs["tools"] = openai_tools
        if temperature is not None:
            kwargs["temperature"] = temperature
        if max_output_tokens is not None:
            kwargs["max_tokens"] = max_output_tokens

        stream = await client.chat.completions.create(**kwargs)

        response_id = str(uuid.uuid4())
        accumulators = _ToolBuffers()
        assistant_content = ""
        reasoning_started = False
        usage_meta: dict[str, int] = {
            "input_tokens": 0,
            "output_tokens": 0,
            "reasoning_tokens": 0,
        }
        finish_reason: str | None = None

        try:
            async for chunk in stream:
                ch0 = chunk.choices[0] if chunk.choices else None
                if ch0 is None:
                    continue
                delta = ch0.delta
                fr = getattr(ch0, "finish_reason", None)
                if isinstance(fr, str):
                    finish_reason = fr

                rc = getattr(delta, "reasoning_content", None)
                if isinstance(rc, str) and rc:
                    if not reasoning_started:
                        yield ResponseReasoningUpdate(reasoning_tokens=0)
                        reasoning_started = True
                    yield ResponseReasoningDelta(text=rc)

                dc = getattr(delta, "content", None)
                if isinstance(dc, str) and dc:
                    assistant_content += dc
                    yield ResponseTextDelta(text=dc)

                raw_tcs = getattr(delta, "tool_calls", None) or []
                for raw_tc in raw_tcs:
                    accumulators.apply_delta(raw_tc)
                for call_id, name, arguments in accumulators.pop_completed():
                    yield ResponseToolCall(
                        call_id=call_id,
                        tool_name=name,
                        arguments=arguments,
                    )

                u = getattr(chunk, "usage", None)
                if u is not None:
                    raw_u = u.model_dump() if hasattr(u, "model_dump") else dict(u)
                    usage_meta = _coerce_usage(raw_u)

        finally:
            await client.close()

        # Flush tool calls finished without trailing argument deltas (some providers)
        for call_id, name, arguments in accumulators.pop_completed():
            yield ResponseToolCall(call_id=call_id, tool_name=name, arguments=arguments)

        assistant_tool_calls = accumulators.assistant_tool_calls_openai()

        assistant_msg: dict[str, Any] = {"role": "assistant"}
        if assistant_content:
            assistant_msg["content"] = assistant_content
        elif finish_reason == "tool_calls" or assistant_tool_calls:
            assistant_msg["content"] = None
        else:
            assistant_msg["content"] = assistant_content or ""
        if assistant_tool_calls:
            assistant_msg["tool_calls"] = assistant_tool_calls

        state.messages.append(self._sanitize_assistant_message(assistant_msg))
        self._conversations[response_id] = state

        logger.info(
            "deepseek_stream_end",
            response_id=response_id,
            api_model=api_model,
            tool_calls=len(assistant_tool_calls),
            usage=usage_meta,
        )
        yield ResponseCompleted(
            response_id=response_id,
            usage=usage_meta,
            sources=[],
        )

    async def close(self) -> None:
        self._conversations.clear()
