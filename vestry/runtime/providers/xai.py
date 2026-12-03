from __future__ import annotations

from .base import BaseProviderAdapter
from .contracts import ProviderCapabilities, ProviderClientProtocol, ProviderName


class XAIProviderAdapter(BaseProviderAdapter):
    def __init__(
        self,
        *,
        client: ProviderClientProtocol,
        default_model: str,
    ) -> None:
        super().__init__(
            provider=ProviderName.XAI,
            client=client,
            default_model=default_model,
            capabilities=ProviderCapabilities(
                supports_request_metadata=False,
                supports_reasoning_encryption=True,
                supports_non_streaming=True,
                supports_tool_resumption=True,
                supports_web_search_call_replay=True,
            ),
        )


__all__ = ["XAIProviderAdapter"]
