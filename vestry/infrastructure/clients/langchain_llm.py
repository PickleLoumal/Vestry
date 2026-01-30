"""
LangChain ChatModel for xAI (OpenAI-compatible).

Uses langchain-openai's ChatOpenAI with xAI's API endpoint.
This is the PROPER way to use LangChain - not wrapping our own client.
"""

from __future__ import annotations

from functools import lru_cache

from langchain_openai import ChatOpenAI

from vestry.config import settings
from vestry.logging import get_logger

logger = get_logger(__name__)


@lru_cache(maxsize=1)
def get_langchain_llm() -> ChatOpenAI:
    """
    Get singleton LangChain ChatOpenAI configured for xAI.

    xAI's API is OpenAI-compatible, so we use ChatOpenAI with custom base_url.

    Returns:
        ChatOpenAI: LangChain chat model connected to xAI.
    """
    llm = ChatOpenAI(
        model=settings.xai_model,
        api_key=settings.xai_api_key,
        base_url="https://api.x.ai/v1",
        temperature=0.1,
        max_tokens=800,
    )
    logger.info(
        "langchain_llm_initialized",
        model=settings.xai_model,
        provider="xai_openai_compatible",
    )
    return llm


class VestryChatModel:
    """
    Vestry's LangChain chat model wrapper.

    Provides a consistent interface while using LangChain's native
    OpenAI-compatible client for xAI.
    """

    def __init__(self, llm: ChatOpenAI | None = None) -> None:
        self._llm = llm or get_langchain_llm()

    @property
    def llm(self) -> ChatOpenAI:
        """Access the underlying LangChain ChatOpenAI instance."""
        return self._llm

    def bind(self, **kwargs) -> ChatOpenAI:
        """
        Bind parameters to the LLM for use in chains.

        Args:
            **kwargs: Parameters to bind (temperature, json_mode, etc.)

        Returns:
            ChatOpenAI with bound parameters.
        """
        bind_kwargs = {}

        # Handle json_mode -> response_format conversion
        if kwargs.get("json_mode"):
            bind_kwargs["response_format"] = {"type": "json_object"}

        if "temperature" in kwargs:
            bind_kwargs["temperature"] = kwargs["temperature"]

        if "max_tokens" in kwargs:
            bind_kwargs["max_tokens"] = kwargs["max_tokens"]

        return self._llm.bind(**bind_kwargs) if bind_kwargs else self._llm

    async def ainvoke(self, prompt: str, **kwargs) -> str:
        """
        Async invoke the LLM with a simple prompt.

        Args:
            prompt: The prompt string.
            **kwargs: Additional parameters.

        Returns:
            str: The LLM response content.
        """
        response = await self._llm.ainvoke(prompt, **kwargs)
        return response.content

    async def close(self) -> None:
        """
        Clean up resources.

        Note: ChatOpenAI manages its own connection pool,
        but we provide this for interface consistency.
        """
        # ChatOpenAI uses httpx internally and manages connections
        # No explicit cleanup needed, but we keep the method for interface
        pass
