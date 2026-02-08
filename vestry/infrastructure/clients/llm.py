"""
Infrastructure: Async LLM Client.
Unified x.ai client using official xai-sdk + OpenAI-compatible streaming.

All LLM interactions use xai_sdk for:
- Standard chat completions
- Agentic mode with tool calling (web_search, x_search, code_execution)
- Automatic inline citations [[N]](url)

Streaming uses openai.AsyncOpenAI (xAI is OpenAI-compatible) for:
- True async token-by-token streaming (chat_stream)
- Non-blocking event loop compatible
"""

from __future__ import annotations

from collections.abc import AsyncGenerator
from functools import lru_cache
from typing import Any

from vestry.config import settings
from vestry.logging import get_logger

logger = get_logger(__name__)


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

    client = Client(api_key=settings.xai_api_key)
    logger.info(
        "xai_client_initialized",
        model=settings.xai_model,
    )
    return client


class AsyncLLMClient:
    """
    Async LLM Client using official xai-sdk.

    Features:
    - Standard chat completion (no tools)
    - Agentic mode with web_search for inline citations
    - Streaming responses
    - Automatic retry on errors
    """

    def __init__(
        self,
        timeout: int = 120,  # Used for fallback httpx client if needed
    ):
        self.timeout = timeout
        self._model = settings.xai_model

        # Log initialization state
        if settings.xai_api_key:
            logger.info(
                "llm_client_initialized",
                provider="xai_sdk",
                model=self._model,
            )
        else:
            logger.warning(
                "llm_client_no_config",
                reason="missing_XAI_API_KEY",
            )

    async def close(self):
        """
        Clean up resources.

        Clears the singleton client cache to allow re-initialization.
        """
        _get_xai_client.cache_clear()

    @property
    def enabled(self) -> bool:
        """Check if LLM is configured."""
        return bool(settings.xai_api_key)

    async def chat_stream(
        self,
        messages: list[dict[str, str]],
        max_tokens: int = 4096,
        temperature: float = 0.2,
        model: str | None = None,
    ) -> AsyncGenerator[str, None]:
        """
        Stream chat completion token-by-token using OpenAI-compatible API.

        Uses openai.AsyncOpenAI with xAI's endpoint for true async streaming.
        This does NOT support web_search/x_search tools (use chat() for that).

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
        if not self.enabled:
            raise RuntimeError(
                "LLM endpoint not configured. Set XAI_API_KEY in config/.env.local"
            )

        effective_model = model or self._model

        try:
            import openai

            client = openai.AsyncOpenAI(
                api_key=settings.xai_api_key,
                base_url="https://api.x.ai/v1",
            )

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
                mode="streaming",
                token_count=token_count,
            )

        except ImportError:
            raise RuntimeError(
                "openai library not available. "
                "It should be installed via langchain-openai dependency."
            )
        except Exception as e:
            logger.exception("llm_chat_stream_error", error=str(e))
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
        Chat completion using xai_sdk.

        Args:
            messages: List of message dicts with 'role' and 'content'.
            max_tokens: Maximum tokens in response (used as hint).
            temperature: Sampling temperature (0.0-1.0).
            json_mode: If True, hint that JSON output is expected.
            enable_web_search: If True, enables web_search tool for inline citations.
            model: Optional model override. Defaults to settings.xai_model.
                   Use "grok-2-mini" for fast, cheap classification tasks.

        Returns:
            Response content string (may contain [[N]](url) citations if web_search enabled).

        Raises:
            RuntimeError: If no LLM is configured.
        """
        if not self.enabled:
            raise RuntimeError(
                "LLM endpoint not configured. Set XAI_API_KEY in config/.env.local"
            )

        # Use provided model or default
        effective_model = model or self._model

        try:
            if enable_web_search and settings.xai_agentic_mode:
                return await self._chat_with_tools(messages, max_tokens, effective_model)
            else:
                return await self._chat_standard(messages, max_tokens, temperature, effective_model)
        except ImportError as e:
            logger.error("xai_sdk_import_error", error=str(e))
            raise RuntimeError("xai-sdk not installed. Run: pip install xai-sdk>=1.5.0")
        except Exception as e:
            logger.exception("llm_chat_error", error=str(e))
            raise

    async def _chat_standard(
        self,
        messages: list[dict[str, str]],
        max_tokens: int,
        temperature: float,
        model: str | None = None,
    ) -> str:
        """Standard chat completion without tools."""
        from xai_sdk.chat import system, user

        client = _get_xai_client()
        effective_model = model or self._model
        chat = client.chat.create(model=effective_model)

        # Add messages
        for msg in messages:
            if msg["role"] == "system":
                chat.append(system(msg["content"]))
            else:
                chat.append(user(msg["content"]))

        # Stream response
        final_content = ""
        for response, chunk in chat.stream():
            if chunk.content:
                final_content += chunk.content

        logger.debug(
            "llm_chat_complete",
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
