"""Caller-owned LLM client for ModelSlot and other non-agent flows.

xAI, GLM, DeepSeek, and Qwen delegate to Vestry's canonical provider response
clients. Gemini currently uses its OpenAI-compatible Chat Completions endpoint
inside this wrapper. The agent runtime is composed separately by ProviderRegistry.
"""

from __future__ import annotations

import json
import time
from collections.abc import AsyncGenerator
from dataclasses import dataclass
from typing import Any, Literal

from vestry.config import settings
from vestry.infrastructure.ai_usage import record_ai_usage
from vestry.infrastructure.clients.deepseek_responses import DeepSeekResponsesClient
from vestry.infrastructure.clients.glm_responses import GLMResponsesClient
from vestry.infrastructure.clients.inference_transport import (
    inference_http_client,
    inference_unavailable_message,
    managed_inference,
)
from vestry.infrastructure.clients.openai_responses import OpenAIResponsesClient
from vestry.infrastructure.clients.qwen_responses import QwenResponsesClient
from vestry.infrastructure.clients.response_turn_adapter import (
    extract_response_delta_text,
    extract_response_text,
)
from vestry.infrastructure.clients.responses_types import (
    ResponseCompleted,
    ResponseToolCall,
)
from vestry.infrastructure.clients.xai_responses import XAIResponsesClient
from vestry.logging import get_logger
from vestry.runtime.provider_credentials import resolve_provider_api_key

logger = get_logger(__name__)

_PROVIDER_BASE_URLS: dict[str, str] = {
    "xai": "https://api.x.ai/v1",
}


@dataclass(frozen=True, slots=True)
class TextDelta:
    text: str


@dataclass(frozen=True, slots=True)
class ToolCallDelta:
    id: str
    name: str
    arguments: str


@dataclass(slots=True)
class _OpenAICompatToolCallBuffer:
    id: str = ""
    name: str = ""
    arguments: str = ""
    last_emitted_arguments: str = ""


def _get_xai_client():
    if managed_inference():
        raise RuntimeError("Use the HTTP xAI adapter for managed inference")
    from xai_sdk import Client

    api_key = resolve_provider_api_key(
        "xai", deployment_fallback=settings.xai_api_key or settings.grok_api_key
    )
    client = Client(api_key=api_key)
    logger.info(
        "xai_client_initialized",
        model=settings.xai_model,
    )
    return client


class AsyncLLMClient:
    def __init__(
        self,
        provider: Literal[
            "xai", "gemini", "glm", "deepseek", "qwen", "openai", "chatgpt"
        ]
        | None = None,
        timeout: int = 120,
        provider_options: dict[str, Any] | None = None,
        *,
        model: str | None = None,
    ):
        self.timeout = timeout
        self._provider = provider or settings.llm_provider
        if managed_inference() and self._provider == "chatgpt":
            self._provider = "openai"
        self._provider_options = dict(provider_options or {})

        if self._provider in {"openai", "chatgpt"}:
            self._model = model or settings.openai_model
            self._responses = OpenAIResponsesClient(
                provider=self._provider, timeout=timeout
            )
        elif self._provider == "xai":
            self._model = model or settings.xai_model
            self._responses = XAIResponsesClient(
                base_url=_PROVIDER_BASE_URLS["xai"],
                timeout=timeout,
            )
        elif self._provider == "gemini":
            self._model = model or settings.gemini_model
            self._responses = None
        elif self._provider == "glm":
            self._model = model or settings.glm_model
            self._responses = GLMResponsesClient(
                base_url=settings.glm_base_url,
                timeout=timeout,
            )
        elif self._provider == "deepseek":
            self._model = model or settings.deepseek_model
            self._responses = DeepSeekResponsesClient(
                base_url=settings.deepseek_base_url,
                timeout=timeout,
            )
        elif self._provider == "qwen":
            self._model = model or settings.qwen_model
            self._responses = QwenResponsesClient(
                base_url=settings.qwen_base_url,
                timeout=timeout,
            )
        else:
            raise ValueError(f"Unknown provider: {self._provider}")

        if self._provider in {"openai", "chatgpt"}:
            self._base_url = settings.openai_base_url
        elif self._provider == "gemini":
            self._base_url = settings.gemini_openai_compatible_base()
        elif self._provider == "glm":
            self._base_url = settings.glm_base_url
        elif self._provider == "deepseek":
            self._base_url = settings.deepseek_base_url
        elif self._provider == "qwen":
            self._base_url = settings.qwen_base_url
        else:
            self._base_url = _PROVIDER_BASE_URLS[self._provider]

        if self.enabled:
            logger.info(
                "llm_client_initialized",
                provider=self._provider,
                model=self._model,
            )
        else:
            logger.warning(
                "llm_client_no_config",
                provider=self._provider,
                reason=(
                    "cloud_session_unavailable"
                    if managed_inference()
                    else f"missing_{self._provider.upper()}_API_KEY"
                ),
            )

    async def close(self):
        if self._responses is not None:
            await self._responses.close()

    @property
    def enabled(self) -> bool:
        if self._provider in {"openai", "chatgpt"}:
            return self._responses.enabled
        if self._provider == "xai":
            return bool(self._api_key())
        if self._provider == "gemini":
            return bool(self._api_key())
        if self._provider in {"glm", "deepseek", "qwen", "openai", "chatgpt"}:
            return bool(self._api_key())
        return False

    @property
    def provider(self) -> str:
        return self._provider

    def _api_key(self) -> str | None:
        fallbacks = {
            "openai": settings.openai_api_key,
            "chatgpt": None,
            "xai": settings.xai_api_key or settings.grok_api_key,
            "gemini": settings.gemini_api_key,
            "glm": settings.glm_api_key,
            "deepseek": settings.deepseek_api_key,
            "qwen": settings.qwen_api_key,
        }
        return resolve_provider_api_key(
            self._provider, deployment_fallback=fallbacks[self._provider]
        )

    def _require_enabled(self) -> None:
        if not self.enabled:
            provider_name = self._provider.upper()
            raise RuntimeError(
                inference_unavailable_message(
                    f"{provider_name} API key is not configured. "
                    "Save it in Settings → API keys."
                )
            )

    def _create_openai_client(self):
        import openai

        return openai.AsyncOpenAI(
            api_key=self._api_key(),
            base_url=self._base_url,
            http_client=inference_http_client(self._provider),
        )

    @staticmethod
    def _maybe_complete_openai_compat_tool_call(
        buffers: dict[int, _OpenAICompatToolCallBuffer],
        raw_tool_call: Any,
    ) -> ToolCallDelta | None:
        index = int(getattr(raw_tool_call, "index", 0))
        buffer = buffers.setdefault(index, _OpenAICompatToolCallBuffer())

        tool_call_id = getattr(raw_tool_call, "id", None)
        if isinstance(tool_call_id, str) and tool_call_id:
            buffer.id = tool_call_id

        function = getattr(raw_tool_call, "function", None)
        function_name = getattr(function, "name", None)
        if isinstance(function_name, str) and function_name:
            buffer.name = function_name

        function_arguments = getattr(function, "arguments", None)
        if isinstance(function_arguments, str) and function_arguments:
            buffer.arguments += function_arguments

        if not buffer.id or not buffer.name or not buffer.arguments:
            return None

        if buffer.arguments == buffer.last_emitted_arguments:
            return None

        try:
            parsed = json.loads(buffer.arguments)
        except json.JSONDecodeError:
            return None

        if not isinstance(parsed, dict):
            return None

        buffer.last_emitted_arguments = buffer.arguments
        return ToolCallDelta(
            id=buffer.id,
            name=buffer.name,
            arguments=buffer.arguments,
        )

    @staticmethod
    def _response_text_config(json_mode: bool) -> dict[str, Any] | None:
        if not json_mode:
            return None
        return {"format": {"type": "json_object"}}

    @staticmethod
    def _normalize_response_tool(tool: dict[str, Any]) -> dict[str, Any]:
        if tool.get("type") != "function":
            return tool

        function_def = tool.get("function")
        if not isinstance(function_def, dict):
            return tool

        normalized = {
            "type": "function",
            "name": function_def.get("name"),
            "description": function_def.get("description"),
            "parameters": function_def.get("parameters"),
            "strict": function_def.get("strict"),
        }
        return {key: value for key, value in normalized.items() if value is not None}

    async def chat_stream(
        self,
        messages: list[dict[str, str]],
        max_tokens: int = 4096,
        temperature: float = 0.2,
        model: str | None = None,
        provider_options: dict[str, Any] | None = None,
    ) -> AsyncGenerator[str, None]:
        self._require_enabled()

        effective_model = model or self._model

        if self._provider in {"xai", "glm", "deepseek", "qwen", "openai", "chatgpt"}:
            try:
                stream = await self._responses.create(
                    model=effective_model,
                    input=messages,
                    max_output_tokens=max_tokens,
                    temperature=temperature,
                    stream=True,
                    extra_body=(
                        {"provider_options": provider_options or self._provider_options}
                        if self._provider
                        in {"glm", "deepseek", "qwen", "openai", "chatgpt"}
                        and (provider_options or self._provider_options)
                        else None
                    ),
                )
                token_count = 0
                async for item in stream:
                    text = extract_response_delta_text(item)
                    if text is None:
                        continue
                    token_count += 1
                    yield text

                logger.debug(
                    "llm_chat_stream_complete",
                    provider=self._provider,
                    model=effective_model,
                    mode="responses",
                    token_count=token_count,
                )
                return
            except Exception as e:
                logger.exception(
                    "llm_chat_stream_error",
                    provider=self._provider,
                    model=effective_model,
                    error=str(e),
                )
                raise

        try:
            client = self._create_openai_client()
            stream = await client.chat.completions.create(
                model=effective_model,
                messages=messages,  # type: ignore[arg-type]
                max_tokens=max_tokens,
                temperature=temperature,
                stream=True,
            )

            token_count = 0
            async for chunk in stream:
                delta = chunk.choices[0].delta.content
                if delta:
                    token_count += 1
                    yield delta

            logger.debug(
                "llm_chat_stream_complete",
                provider=self._provider,
                model=effective_model,
                mode="chat_completions",
                token_count=token_count,
            )
        except ImportError as exc:
            raise RuntimeError(
                "openai library not available. "
                "Install the `openai` package to enable compatibility clients."
            ) from exc
        except Exception as e:
            logger.exception(
                "llm_chat_stream_error",
                provider=self._provider,
                model=effective_model,
                error=str(e),
            )
            raise

    async def chat_stream_with_tools(
        self,
        messages: list[dict[str, str]],
        tools: list[dict[str, Any]],
        max_tokens: int = 4096,
        temperature: float = 0.2,
        model: str | None = None,
    ) -> AsyncGenerator[TextDelta | ToolCallDelta, None]:
        self._require_enabled()

        effective_model = model or self._model

        if self._provider in {"xai", "glm", "deepseek", "qwen", "openai", "chatgpt"}:
            try:
                response_tools = [self._normalize_response_tool(tool) for tool in tools]
                stream = await self._responses.create(
                    model=effective_model,
                    input=messages,
                    tools=response_tools,
                    max_output_tokens=max_tokens,
                    temperature=temperature,
                    stream=True,
                    extra_body=(
                        {"provider_options": self._provider_options}
                        if self._provider
                        in {"glm", "deepseek", "qwen", "openai", "chatgpt"}
                        and self._provider_options
                        else None
                    ),
                )

                text_delta_count = 0
                tool_delta_count = 0
                async for item in stream:
                    text = extract_response_delta_text(item)
                    if text is not None:
                        text_delta_count += 1
                        yield TextDelta(text=text)
                        continue

                    if isinstance(item, ResponseToolCall):
                        tool_delta_count += 1
                        yield ToolCallDelta(
                            id=item.call_id,
                            name=item.tool_name,
                            arguments=item.arguments,
                        )
                        continue

                    if isinstance(item, ResponseCompleted):
                        logger.debug(
                            "llm_chat_stream_with_tools_complete",
                            provider=self._provider,
                            model=effective_model,
                            text_delta_count=text_delta_count,
                            tool_delta_count=tool_delta_count,
                            usage=item.usage,
                        )

                return
            except Exception as e:
                logger.exception(
                    "llm_chat_stream_with_tools_error",
                    provider=self._provider,
                    model=effective_model,
                    error=str(e),
                )
                raise

        try:
            client = self._create_openai_client()
            stream = await client.chat.completions.create(
                model=effective_model,
                messages=messages,  # type: ignore[arg-type]
                tools=tools,
                max_tokens=max_tokens,
                temperature=temperature,
                stream=True,
            )

            text_delta_count = 0
            tool_delta_count = 0
            tool_call_buffers: dict[int, _OpenAICompatToolCallBuffer] = {}

            async for chunk in stream:
                delta = chunk.choices[0].delta
                if delta.content:
                    text_delta_count += 1
                    yield TextDelta(text=delta.content)

                for raw_tool_call in getattr(delta, "tool_calls", []) or []:
                    completed = self._maybe_complete_openai_compat_tool_call(
                        tool_call_buffers,
                        raw_tool_call,
                    )
                    if completed is None:
                        continue
                    tool_delta_count += 1
                    yield completed

            for buffer in tool_call_buffers.values():
                if not buffer.id or not buffer.name or not buffer.arguments:
                    continue
                if buffer.arguments == buffer.last_emitted_arguments:
                    continue
                try:
                    parsed = json.loads(buffer.arguments)
                except json.JSONDecodeError:
                    continue
                if not isinstance(parsed, dict):
                    continue
                tool_delta_count += 1
                yield ToolCallDelta(
                    id=buffer.id,
                    name=buffer.name,
                    arguments=buffer.arguments,
                )

            logger.debug(
                "llm_chat_stream_with_tools_complete",
                provider=self._provider,
                model=effective_model,
                text_delta_count=text_delta_count,
                tool_delta_count=tool_delta_count,
            )
        except ImportError as exc:
            raise RuntimeError(
                "openai library not available. "
                "Install the `openai` package to enable compatibility clients."
            ) from exc
        except Exception as e:
            logger.exception(
                "llm_chat_stream_with_tools_error",
                provider=self._provider,
                model=effective_model,
                error=str(e),
            )
            raise

    async def chat(
        self,
        messages: list[dict[str, str]],
        max_tokens: int | None = None,
        temperature: float = 0.2,
        json_mode: bool = False,
        enable_web_search: bool = False,
        model: str | None = None,
        provider_options: dict[str, Any] | None = None,
    ) -> str:
        self._require_enabled()

        effective_model = model or self._model

        if self._provider in {"xai", "glm", "deepseek", "qwen", "openai", "chatgpt"}:
            try:
                tools = (
                    [{"type": "web_search"}]
                    if enable_web_search
                    and self._provider in {"xai", "openai", "chatgpt"}
                    else None
                )
                response_kwargs: dict[str, Any] = {
                    "model": effective_model,
                    "input": messages,
                    "tools": tools,
                    "max_output_tokens": max_tokens,
                    "temperature": temperature,
                    "text": self._response_text_config(json_mode),
                    "stream": False,
                }
                effective_provider_options = (
                    provider_options
                    if provider_options is not None
                    else self._provider_options
                )
                if (
                    self._provider in {"glm", "deepseek", "qwen", "openai", "chatgpt"}
                    and effective_provider_options
                ):
                    response_kwargs["extra_body"] = {
                        "provider_options": effective_provider_options
                    }
                response = await self._responses.create(
                    **response_kwargs,
                )
                final_content = extract_response_text(response)
                logger.debug(
                    "llm_chat_complete",
                    provider=self._provider,
                    model=effective_model,
                    mode="responses",
                    content_len=len(final_content),
                )
                return final_content
            except Exception as e:
                logger.error(
                    "llm_chat_error",
                    provider=self._provider,
                    model=effective_model,
                    error=str(e),
                )
                raise

        try:
            return await self._chat_openai_compat(
                messages,
                effective_model,
                max_tokens,
                temperature,
                json_mode=json_mode,
            )
        except Exception as e:
            logger.error("llm_chat_error", provider=self._provider, error=str(e))
            raise

    async def _chat_openai_compat(
        self,
        messages: list[dict[str, str]],
        model: str,
        max_tokens: int | None,
        temperature: float,
        *,
        json_mode: bool = False,
    ) -> str:
        import openai

        client = openai.AsyncOpenAI(
            api_key=self._api_key(),
            base_url=self._base_url,
            http_client=inference_http_client(self._provider),
        )

        started_at = time.perf_counter()
        try:
            response = await client.chat.completions.create(
                model=model,
                messages=messages,  # type: ignore[arg-type]
                **({"max_tokens": max_tokens} if max_tokens is not None else {}),
                temperature=temperature,
                **({"response_format": {"type": "json_object"}} if json_mode else {}),
            )
        finally:
            await client.close()

        final_content = response.choices[0].message.content or ""
        raw_usage = getattr(response, "usage", None)
        if hasattr(raw_usage, "model_dump"):
            raw_usage = raw_usage.model_dump()
        await record_ai_usage(
            provider=self._provider,
            model=model,
            usage=raw_usage,
            duration_ms=int((time.perf_counter() - started_at) * 1000),
        )

        logger.debug(
            "llm_chat_complete",
            provider=self._provider,
            model=model,
            mode="chat_completions",
            content_len=len(final_content),
        )

        return final_content

    async def chat_agentic(
        self,
        query: str,
        system_prompt: str = "",
        tools: list[str] | None = None,
        max_turns: int = 5,
    ) -> dict[str, Any]:
        from xai_sdk.chat import system, user
        from xai_sdk.tools import code_execution, web_search

        if not self.enabled:
            raise RuntimeError("LLM not configured")

        tool_map = {
            "web_search": web_search,
            "code_execution": code_execution,
        }

        if tools is None:
            tools = ["web_search"]

        tool_objects = [tool_map[t]() for t in tools if t in tool_map]
        if not tool_objects:
            return {"content": "", "citations": [], "tool_calls": []}

        client = _get_xai_client()
        include_opts = ["verbose_streaming"]
        if settings.xai_inline_citations_enabled:
            include_opts.append("inline_citations")

        chat = client.chat.create(
            model=self._model,
            tools=tool_objects,
            include=include_opts,
            max_turns=max_turns,
        )

        if system_prompt:
            chat.append(system(system_prompt))
        chat.append(user(query))

        final_content = ""
        all_tool_calls = []

        for response, chunk in chat.stream():  # noqa: B007 - final response used below
            if hasattr(chunk, "tool_calls") and chunk.tool_calls:
                for tc in chunk.tool_calls:
                    all_tool_calls.append(
                        {
                            "id": tc.id,
                            "name": tc.function.name,
                            "args": tc.function.arguments,
                        }
                    )
            if chunk.content:
                final_content += chunk.content

        citations = []
        if hasattr(response, "citations") and response.citations:
            citations = list(response.citations)

        logger.info(
            "llm_agentic_complete",
            content_len=len(final_content),
            tool_calls=len(all_tool_calls),
            citations=len(citations),
        )

        raw_usage = getattr(response, "usage", None)
        await record_ai_usage(
            provider="xai",
            model=self._model,
            usage={
                "prompt_tokens": getattr(raw_usage, "prompt_tokens", 0),
                "completion_tokens": getattr(raw_usage, "completion_tokens", 0),
                "reasoning_tokens": getattr(raw_usage, "reasoning_tokens", 0),
                "cached_tokens": getattr(raw_usage, "cached_prompt_text_tokens", 0),
                "cost_in_usd_ticks": getattr(raw_usage, "cost_in_usd_ticks", None),
            },
        )

        return {
            "content": final_content,
            "citations": citations,
            "tool_calls": all_tool_calls,
        }
