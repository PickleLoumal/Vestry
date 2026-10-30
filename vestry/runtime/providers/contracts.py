from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Protocol

from .model_info import ProviderModelInfo


def normalize_optional_model(model: str | None) -> str | None:
    if model is None:
        return None
    normalized = model.strip()
    if normalized == "":
        return None
    return normalized


class ProviderName(StrEnum):
    XAI = "xai"
    GEMINI = "gemini"
    GLM = "glm"
    DEEPSEEK = "deepseek"
    QWEN = "qwen"
    OPENAI = "openai"
    CHATGPT = "chatgpt"


class ProviderClientProtocol(Protocol):
    enabled: bool

    async def prewarm_transport(self) -> None: ...

    async def close(self) -> None: ...

    async def create(self, **kwargs: Any) -> Any: ...


@dataclass(frozen=True, slots=True)
class ProviderCapabilities:
    supports_request_metadata: bool
    supports_reasoning_encryption: bool
    supports_non_streaming: bool
    supports_tool_resumption: bool
    supports_web_search_call_replay: bool = False


@dataclass(frozen=True, slots=True)
class ProviderGenerationPolicy:
    """Resolved provider generation limits consumed by the model loop."""

    fresh_chain_fallback_models: tuple[str, ...] = ()
    thinking_output_token_floor: int | None = None

    def output_budget(
        self, configured: int | None, options: dict[str, Any]
    ) -> int | None:
        # None preserves the provider's native budget. A shared small cap can
        # spend the entire completion on reasoning before any answer is written.
        if configured is None:
            return None
        budget = max(0, int(configured))
        if (
            options.get("thinking") is True
            and self.thinking_output_token_floor is not None
        ):
            return max(budget or 0, self.thinking_output_token_floor)
        return budget


@dataclass(frozen=True, slots=True)
class ResolvedProvider:
    name: ProviderName
    model: str
    client: ProviderClientProtocol
    capabilities: ProviderCapabilities
    model_info: ProviderModelInfo | None = None
    generation_policy: ProviderGenerationPolicy = field(
        default_factory=ProviderGenerationPolicy
    )

    @property
    def enabled(self) -> bool:
        return bool(self.client.enabled)


__all__ = [
    "ProviderCapabilities",
    "ProviderClientProtocol",
    "ProviderGenerationPolicy",
    "ProviderModelInfo",
    "ProviderName",
    "ResolvedProvider",
    "normalize_optional_model",
]
