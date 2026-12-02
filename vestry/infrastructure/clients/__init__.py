"""External service clients."""

from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from vestry.infrastructure.clients.deepseek_responses import (
        DeepSeekResponsesClient,
    )
    from vestry.infrastructure.clients.glm_responses import GLMResponsesClient
    from vestry.infrastructure.clients.llm import AsyncLLMClient
    from vestry.infrastructure.clients.qwen_responses import QwenResponsesClient
    from vestry.infrastructure.clients.xai_responses import XAIResponsesClient

_EXPORTS = {
    "AsyncLLMClient": ("vestry.infrastructure.clients.llm", "AsyncLLMClient"),
    "DeepSeekResponsesClient": (
        "vestry.infrastructure.clients.deepseek_responses",
        "DeepSeekResponsesClient",
    ),
    "GLMResponsesClient": (
        "vestry.infrastructure.clients.glm_responses",
        "GLMResponsesClient",
    ),
    "QwenResponsesClient": (
        "vestry.infrastructure.clients.qwen_responses",
        "QwenResponsesClient",
    ),
    "XAIResponsesClient": (
        "vestry.infrastructure.clients.xai_responses",
        "XAIResponsesClient",
    ),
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
    "AsyncLLMClient",
    "DeepSeekResponsesClient",
    "GLMResponsesClient",
    "QwenResponsesClient",
    "XAIResponsesClient",
]
