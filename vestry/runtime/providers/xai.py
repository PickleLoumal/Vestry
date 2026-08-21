from __future__ import annotations

from vestry.config import settings
from vestry.infrastructure.clients.xai_responses import XAIResponsesClient

from .base import BaseProviderAdapter
from .contracts import ProviderCapabilities, ProviderClientProtocol, ProviderName


class XAIProviderAdapter(BaseProviderAdapter):
    def __init__(
        self,
        *,
        client: ProviderClientProtocol | None = None,
        default_model: str | None = None,
    ) -> None:
        super().__init__(
            provider=ProviderName.XAI,
            client=client or XAIResponsesClient(),
            default_model=(
                settings.xai_reasoning_model if default_model is None else default_model
            ),
            capabilities=ProviderCapabilities(
                supports_request_metadata=False,
                supports_reasoning_encryption=True,
                supports_non_streaming=True,
                supports_tool_resumption=True,
                supports_web_search_call_replay=True,
            ),
        )


__all__ = ["XAIProviderAdapter"]
