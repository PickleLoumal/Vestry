"""
Infrastructure: Async LLM Client.
Multi-provider LLM client supporting xAI and Google Gemini.

Both providers use OpenAI-compatible endpoints:
- xAI: https://api.x.ai/v1
- Gemini: https://generativelanguage.googleapis.com/v1beta/openai/

xAI-specific features (agentic tools, web_search) still use xai-sdk directly.
"""

from __future__ import annotations

import json
from collections.abc import AsyncGenerator
from dataclasses import dataclass
from functools import lru_cache
from typing import Any, Literal

from vestry.config import settings
from vestry.logging import get_logger

logger = get_logger(__name__)

# Provider → OpenAI-compatible base URL
_PROVIDER_BASE_URLS: dict[str, str] = {
    "xai": "https://api.x.ai/v1",
    "gemini": "https://generativelanguage.googleapis.com/v1beta/openai/",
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
class _ToolCallBuffer:
    id: str = ""
    name: str = ""
    arguments: str = ""
    last_emitted_arguments: str = ""


# =============================================================================
# Singleton Factory (Thread-safe via @lru_cache)
# =============================================================================


@lru_cache(maxsize=1)
def _get_xai_client():
    """
    Get the singleton xai_sdk client.

    Uses @lru_cache for thread-safe singleton pattern.
    Call .cache_clear() in tests to reset the singleton.

    Returns:
        xai_sdk.Client: The singleton client instance.
    """
    from xai_sdk import Client

    api_key = settings.xai_api_key or settings.grok_api_key
    client = Client(api_key=api_key)
    logger.info(
        "xai_client_initialized",
        model=settings.xai_model,
    )
    return client


class AsyncLLMClient:
    """
    Async LLM Client supporting multiple providers (xAI, Gemini).

    Both providers use the OpenAI-compatible API, so streaming/chat code
    is unified. xAI-specific agentic tools still use xai-sdk directly.
    """

    def __init__(
        self,
        provider: Literal["xai", "gemini"] | None = None,
        timeout: int = 120,
    ):
        """
        Initialize LLM client.

        Args:
            provider: LLM provider to use. Defaults to settings.llm_provider.
            timeout: Request timeout in seconds.
        """
        self.timeout = timeout
        self._provider = provider or settings.llm_provider

        # Set model, api_key, base_url based on provider
        if self._provider == "xai":
            self._model = settings.xai_model
            self._api_key = settings.xai_api_key or settings.grok_api_key
        elif self._provider == "gemini":
            self._model = settings.gemini_model
            self._api_key = settings.gemini_api_key
        else:
            raise ValueError(f"Unknown provider: {self._provider}")

        self._base_url = _PROVIDER_BASE_URLS[self._provider]

        # Log initialization state
        if self._api_key:
            logger.info(
                "llm_client_initialized",
                provider=self._provider,
                model=self._model,
            )
        else:
            logger.warning(
                "llm_client_no_config",
                provider=self._provider,
                reason=f"missing_{self._provider.upper()}_API_KEY",
            )

    async def close(self):
        """
        Clean up resources.

        Clears the singleton client cache to allow re-initialization.
        """
        _get_xai_client.cache_clear()

    @property
    def enabled(self) -> bool:
        """Check if LLM is configured for the current provider."""
        if self._provider == "xai":
            return bool(settings.xai_api_key or settings.grok_api_key)
        elif self._provider == "gemini":
            return bool(settings.gemini_api_key)
        return False

    @property
    def provider(self) -> str:
        """Get current provider."""
        return self._provider

    def _require_enabled(self) -> None:
        if not self.enabled:
            provider_name = self._provider.upper()
            raise RuntimeError(
                f"LLM endpoint not configured. Set {provider_name}_API_KEY in config/.env.local"
            )

    def _create_openai_client(self):
        import openai

        return openai.AsyncOpenAI(
            api_key=self._api_key,
            base_url=self._base_url,
        )

    @staticmethod
    def _maybe_complete_tool_call(
        buffers: dict[int, _ToolCallBuffer],
        raw_tool_call: Any,
    ) -> ToolCallDelta | None:
        index = int(getattr(raw_tool_call, "index", 0))
        buffer = buffers.setdefault(index, _ToolCallBuffer())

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

    async def chat_stream(
        self,
        messages: list[dict[str, str]],
        max_tokens: int = 4096,
        temperature: float = 0.2,
        model: str | None = None,
    ) -> AsyncGenerator[str, None]:
        """
        Stream chat completion token-by-token.

        Args:
            messages: List of message dicts with 'role' and 'content'.
            max_tokens: Maximum tokens in response.
            temperature: Sampling temperature (0.0-1.0).
            model: Optional model override.

        Yields:
            str: Individual text tokens as they are generated.

        Raises:
            RuntimeError: If no LLM is configured.
        """
        self._require_enabled()

        effective_model = model or self._model

        # Unified OpenAI-compatible streaming for all providers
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
                mode="streaming",
                token_count=token_count,
            )

        except ImportError:
            raise RuntimeError(
                "openai library not available. "
                "It should be installed via langchain-openai dependency."
            )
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
        """
        Stream chat completion with OpenAI-compatible text and tool-call deltas.
        """
        self._require_enabled()

        effective_model = model or self._model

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
            tool_call_buffers: dict[int, _ToolCallBuffer] = {}

            async for chunk in stream:
                delta = chunk.choices[0].delta
                if delta.content:
                    text_delta_count += 1
                    yield TextDelta(text=delta.content)

                for raw_tool_call in getattr(delta, "tool_calls", []) or []:
                    completed = self._maybe_complete_tool_call(tool_call_buffers, raw_tool_call)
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

        except ImportError:
            raise RuntimeError(
                "openai library not available. "
                "It should be installed via langchain-openai dependency."
            )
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
        max_tokens: int = 512,
        temperature: float = 0.2,
        json_mode: bool = False,
        enable_web_search: bool = False,
        model: str | None = None,
    ) -> str:
        """
        Chat completion.

        Args:
            messages: List of message dicts with 'role' and 'content'.
            max_tokens: Maximum tokens in response (used as hint).
            temperature: Sampling temperature (0.0-1.0).
            json_mode: If True, hint that JSON output is expected (xAI only).
            enable_web_search: If True, enables web_search tool for inline citations (xAI only).
            model: Optional model override.

        Returns:
            Response content string.

        Raises:
            RuntimeError: If no LLM is configured.
        """
        if not self.enabled:
            provider_name = self._provider.upper()
            raise RuntimeError(
                f"LLM endpoint not configured. Set {provider_name}_API_KEY in config/.env.local"
            )

        effective_model = model or self._model

        # xAI agentic tools (web_search) require xai-sdk — only for xAI provider
        if self._provider == "xai" and enable_web_search and settings.xai_agentic_mode:
            try:
                return await self._chat_with_tools(messages, max_tokens, effective_model)
            except ImportError as e:
                logger.error("xai_sdk_import_error", error=str(e))
                raise RuntimeError("xai-sdk not installed. Run: pip install xai-sdk>=1.5.0")
            except Exception as e:
                logger.exception("llm_chat_error", provider="xai", error=str(e))
                raise

        # Unified OpenAI-compatible path for all providers
        try:
            return await self._chat_openai_compat(messages, effective_model, max_tokens, temperature)
        except Exception as e:
            logger.exception("llm_chat_error", provider=self._provider, error=str(e))
            raise

    async def _chat_openai_compat(
        self,
        messages: list[dict[str, str]],
        model: str,
        max_tokens: int,
        temperature: float,
    ) -> str:
        """Unified chat completion via OpenAI-compatible API (all providers)."""
        import openai

        client = openai.AsyncOpenAI(
            api_key=self._api_key,
            base_url=self._base_url,
        )

        response = await client.chat.completions.create(
            model=model,
            messages=messages,  # type: ignore[arg-type]
            max_tokens=max_tokens,
            temperature=temperature,
        )

        final_content = response.choices[0].message.content or ""

        logger.debug(
            "llm_chat_complete",
            provider=self._provider,
            model=model,
            mode="standard",
            content_len=len(final_content),
        )

        return final_content

    async def _chat_with_tools(
        self,
        messages: list[dict[str, str]],
        max_tokens: int,
        model: str | None = None,
    ) -> str:
        """Chat with web_search tool for inline citations."""
        from xai_sdk.chat import system, user
        from xai_sdk.tools import web_search

        client = _get_xai_client()
        effective_model = model or self._model

        # Build include options
        include_opts = ["verbose_streaming"]
        if settings.xai_inline_citations_enabled:
            include_opts.append("inline_citations")

        # Create chat with web_search tool
        chat = client.chat.create(
            model=effective_model,
            tools=[web_search()],
            include=include_opts,
            max_turns=3,  # Limit turns for synthesis (not deep research)
        )

        # Add messages
        for msg in messages:
            if msg["role"] == "system":
                chat.append(system(msg["content"]))
            else:
                chat.append(user(msg["content"]))

        # Stream response
        final_content = ""
        tool_calls_count = 0

        for response, chunk in chat.stream():
            if hasattr(chunk, "tool_calls") and chunk.tool_calls:
                tool_calls_count += len(chunk.tool_calls)
            if chunk.content:
                final_content += chunk.content

        # Extract citations count
        citations_count = 0
        if hasattr(response, "citations") and response.citations:
            citations_count = len(response.citations)

        logger.info(
            "llm_chat_complete",
            mode="agentic",
            content_len=len(final_content),
            tool_calls=tool_calls_count,
            citations=citations_count,
            has_citation_markers="[[" in final_content,
        )

        return final_content

    async def chat_agentic(
        self,
        query: str,
        system_prompt: str = "",
        tools: list[str] | None = None,
        max_turns: int = 5,
    ) -> dict[str, Any]:
        """
        Full agentic execution with multiple tools.

        This is for complex research tasks requiring multiple tool calls.

        Args:
            query: The user query.
            system_prompt: Optional system prompt.
            tools: List of tool names. Defaults to ["web_search"].
            max_turns: Maximum agent turns.

        Returns:
            Dict with 'content', 'citations', 'tool_calls'.
        """
        from xai_sdk.chat import system, user
        from xai_sdk.tools import code_execution, web_search, x_search

        if not self.enabled:
            raise RuntimeError("LLM not configured")

        # Map tool names to objects
        tool_map = {
            "web_search": web_search,
            "x_search": x_search,
            "code_execution": code_execution,
        }

        if tools is None:
            tools = ["web_search"]

        tool_objects = [tool_map[t]() for t in tools if t in tool_map]

        if not tool_objects:
            return {"content": "", "citations": [], "tool_calls": []}

        client = _get_xai_client()

        # Build include options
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

        # Stream response
        final_content = ""
        all_tool_calls = []

        for response, chunk in chat.stream():
            if hasattr(chunk, "tool_calls") and chunk.tool_calls:
                for tc in chunk.tool_calls:
                    all_tool_calls.append({
                        "id": tc.id,
                        "name": tc.function.name,
                        "args": tc.function.arguments,
                    })
            if chunk.content:
                final_content += chunk.content

        # Extract citations
        citations = []
        if hasattr(response, "citations") and response.citations:
            citations = list(response.citations)

        logger.info(
            "llm_agentic_complete",
            content_len=len(final_content),
            tool_calls=len(all_tool_calls),
            citations=len(citations),
        )

        return {
            "content": final_content,
            "citations": citations,
            "tool_calls": all_tool_calls,
        }
