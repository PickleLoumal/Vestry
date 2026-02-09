"""
LangChain ChatModel for OpenAI-compatible providers (xAI, Gemini).

Both xAI and Gemini expose OpenAI-compatible endpoints,
so we use ChatOpenAI with custom base_url for both.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from langchain_openai import ChatOpenAI

from vestry.config import settings
from vestry.logging import get_logger

logger = get_logger(__name__)

# Provider → OpenAI-compatible base URL
_PROVIDER_BASE_URLS: dict[str, str] = {
    "xai": "https://api.x.ai/v1",
    "gemini": "https://generativelanguage.googleapis.com/v1beta/openai/",
}


@lru_cache(maxsize=4)
def get_langchain_llm(provider: str | None = None) -> ChatOpenAI:
    """
    Get LangChain ChatOpenAI configured for the specified provider.

    Cached per provider value. Both xAI and Gemini are OpenAI-compatible.

    Args:
        provider: "xai" or "gemini". Defaults to settings.llm_provider.

    Returns:
        ChatOpenAI: LangChain chat model for the provider.
    """
    effective = provider or settings.llm_provider

    if effective == "gemini":
        model = settings.gemini_model
        api_key = settings.gemini_api_key
    else:
        model = settings.xai_model
        api_key = settings.xai_api_key

    base_url = _PROVIDER_BASE_URLS.get(effective, _PROVIDER_BASE_URLS["xai"])

    llm = ChatOpenAI(
        model=model,
        api_key=api_key,
        base_url=base_url,
        temperature=0.1,
        max_tokens=800,
    )
    logger.info(
        "langchain_llm_initialized",
        model=model,
        provider=effective,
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
