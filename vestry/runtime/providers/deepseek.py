from __future__ import annotations

from .base import BaseProviderAdapter
from .contracts import (
    ProviderCapabilities,
    ProviderClientProtocol,
    ProviderGenerationPolicy,
    ProviderName,
)


class DeepSeekProviderAdapter(BaseProviderAdapter):
    def __init__(
        self,
        *,
        client: ProviderClientProtocol,
        default_model: str,
        generation_policy: ProviderGenerationPolicy,
    ) -> None:
        super().__init__(
            provider=ProviderName.DEEPSEEK,
            client=client,
            default_model=default_model,
            capabilities=ProviderCapabilities(
                supports_request_metadata=False,
                supports_reasoning_encryption=False,
                supports_non_streaming=True,
                supports_tool_resumption=True,
                supports_web_search_call_replay=True,
            ),
            generation_policy=generation_policy,
        )


__all__ = ["DeepSeekProviderAdapter"]
