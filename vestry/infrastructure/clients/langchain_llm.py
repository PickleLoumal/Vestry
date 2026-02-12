"""
LangChain ChatModel for OpenAI-compatible providers (xAI, Gemini).

Both xAI and Gemini expose OpenAI-compatible endpoints,
so we use ChatOpenAI with custom base_url for both.
"""

from __future__ import annotations

from functools import lru_cache

from langchain_openai import ChatOpenAI

from vestry.config import settings
from vestry.logging import get_logger

logger = get_logger(__name__)

# Provider → OpenAI-compatible base URL
_PROVIDER_BASE_URLS: dict[str, str] = {
    "xai": "https://api.x.ai/v1",
    "gemini": "https://generativelanguage.googleapis.com/v1beta/openai/",
}

_DEFAULT_MAX_TOKENS = 800
_ORCHESTRATOR_MAX_TOKENS = 4096


def _resolve_provider(provider: str | None) -> str:
    effective = provider or settings.llm_provider
    return effective if effective in _PROVIDER_BASE_URLS else "xai"


def _build_chat_openai(
    provider: str,
    *,
    max_tokens: int,
    disable_thinking: bool = False,
) -> ChatOpenAI:
    if provider == "gemini":
        model = settings.gemini_model
        api_key = settings.gemini_api_key
    else:
        model = settings.xai_model
        api_key = settings.xai_api_key

    # TODO(gemini-thought-signature): ChatOpenAI does not support Gemini's thought_signature.
    # Flow: (1) Gemini returns tool_calls + thought_signature;
    #       (2) LangGraph must echo thought_signature back in follow-up;
    #       (3) ChatOpenAI drops it → Gemini 400 "Function call is missing a thought_signature".
    # Solutions: (1) Use langchain-google-genai + ChatGoogleGenerativeAI [best];
    #            (2) thinking_budget: 0 [current, no thinking];
    #            (3) Use non-thinking model (e.g. gemini-2.0-flash).
    extra_model_kwargs: dict[str, object] = {}
    if provider == "gemini" and disable_thinking:
        extra_model_kwargs["extra_body"] = {
            "thinking_config": {"thinking_budget": 0},
        }

    llm = ChatOpenAI(
        model=model,
        api_key=api_key,
        base_url=_PROVIDER_BASE_URLS[provider],
        temperature=0.1,
        max_tokens=max_tokens,
        **({"model_kwargs": extra_model_kwargs} if extra_model_kwargs else {}),
    )
    logger.info(
        "langchain_llm_initialized",
        model=model,
        provider=provider,
        max_tokens=max_tokens,
        disable_thinking=disable_thinking,
    )
    return llm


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
    effective = _resolve_provider(provider)
    return _build_chat_openai(effective, max_tokens=_DEFAULT_MAX_TOKENS)


@lru_cache(maxsize=4)
def get_orchestrator_llm(provider: str | None = None) -> ChatOpenAI:
    """
    Get a tool-calling optimized LLM for the orchestrator.

    Uses a higher output token limit to reduce truncation risk when the model
    emits JSON tool_calls for multiple tools in one turn.
    Disables thinking for Gemini to avoid thought_signature incompatibility.
    """
    effective = _resolve_provider(provider)
    return _build_chat_openai(
        effective,
        max_tokens=_ORCHESTRATOR_MAX_TOKENS,
        disable_thinking=True,
    )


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
