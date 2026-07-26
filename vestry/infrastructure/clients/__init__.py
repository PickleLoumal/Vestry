"""
Infrastructure Clients - External API Integrations.

Clients for third-party APIs and services. Each client handles authentication,
rate limiting, retry logic, and response transformation.

LLM Clients:
    AsyncLLMClient:
        Unified interface for OpenAI and Anthropic APIs.
        Supports streaming, function calling, and structured output.
        Uses Langfuse for observability and cost tracking.

Market Data Clients:
    MarketDataClient:
        Multi-source market data fetcher. Supports Yahoo Finance (free)
        and Alpha Vantage (requires API key). Includes caching and
        rate limiting to respect API quotas.

Search Clients:
    XAIAgentClient:
        x.ai Agent Tools integration for grounded web search.
        Provides real-time information with citations.

    AgentProgress, AgentResult, XAISearchResult, XAIToolCall:
        Supporting models for x.ai agent tool responses.

Configuration:
    API keys loaded from `vestry.config.settings`:
    - `OPENAI_API_KEY`: OpenAI API access
    - `ANTHROPIC_API_KEY`: Anthropic Claude access
    - `XAI_API_KEY`: x.ai Agent Tools access
    - `ALPHA_VANTAGE_API_KEY`: Alpha Vantage market data

Note:
    Prompt management (previously here) has moved to `vestry.prompts`.
"""

from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from vestry.infrastructure.clients.deepseek_responses import (
        DeepSeekResponsesClient,
    )
    from vestry.infrastructure.clients.glm_responses import GLMResponsesClient
    from vestry.infrastructure.clients.llm import AsyncLLMClient
    from vestry.infrastructure.clients.market import MarketDataClient
    from vestry.infrastructure.clients.qwen_responses import QwenResponsesClient
    from vestry.infrastructure.clients.xai_agent import (
        AgentProgress,
        AgentResult,
        XAIAgentClient,
        XAISearchResult,
        XAIToolCall,
    )
    from vestry.infrastructure.clients.xai_responses import XAIResponsesClient
    from vestry.infrastructure.clients.xai_sdk_responses import XAISDKResponsesClient

_EXPORTS = {
    "AgentProgress": ("vestry.infrastructure.clients.xai_agent", "AgentProgress"),
    "AgentResult": ("vestry.infrastructure.clients.xai_agent", "AgentResult"),
    "AsyncLLMClient": ("vestry.infrastructure.clients.llm", "AsyncLLMClient"),
    "DeepSeekResponsesClient": (
        "vestry.infrastructure.clients.deepseek_responses",
        "DeepSeekResponsesClient",
    ),
    "GLMResponsesClient": (
        "vestry.infrastructure.clients.glm_responses",
        "GLMResponsesClient",
    ),
    "MarketDataClient": ("vestry.infrastructure.clients.market", "MarketDataClient"),
    "QwenResponsesClient": (
        "vestry.infrastructure.clients.qwen_responses",
        "QwenResponsesClient",
    ),
    "XAIAgentClient": ("vestry.infrastructure.clients.xai_agent", "XAIAgentClient"),
    "XAIResponsesClient": (
        "vestry.infrastructure.clients.xai_responses",
        "XAIResponsesClient",
    ),
    "XAISDKResponsesClient": (
        "vestry.infrastructure.clients.xai_sdk_responses",
        "XAISDKResponsesClient",
    ),
    "XAISearchResult": ("vestry.infrastructure.clients.xai_agent", "XAISearchResult"),
    "XAIToolCall": ("vestry.infrastructure.clients.xai_agent", "XAIToolCall"),
}


def __getattr__(name: str) -> Any:
    target = _EXPORTS.get(name)
    if target is None:
        raise AttributeError(name)
    module_name, attribute_name = target
    value = getattr(import_module(module_name), attribute_name)
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    return sorted((*globals(), *_EXPORTS))

__all__ = [
    "AgentProgress",
    "AgentResult",
    "AsyncLLMClient",
    "DeepSeekResponsesClient",
    "GLMResponsesClient",
    "MarketDataClient",
    "QwenResponsesClient",
    # x.ai Agent Tools
    "XAIAgentClient",
    "XAIResponsesClient",
    "XAISDKResponsesClient",
    "XAISearchResult",
    "XAIToolCall",
]
