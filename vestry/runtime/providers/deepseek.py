from __future__ import annotations

from vestry.config import settings
from vestry.infrastructure.clients.deepseek_responses import DeepSeekResponsesClient

from .base import BaseProviderAdapter
from .contracts import ProviderCapabilities, ProviderClientProtocol, ProviderName


class DeepSeekProviderAdapter(BaseProviderAdapter):
    def __init__(
        self,
        *,
        client: ProviderClientProtocol | None = None,
        default_model: str | None = None,
    ) -> None:
        super().__init__(
            provider=ProviderName.DEEPSEEK,
            client=client or DeepSeekResponsesClient(),
            default_model=(
                settings.deepseek_model if default_model is None else default_model
            ),
            capabilities=ProviderCapabilities(
                supports_request_metadata=False,
                supports_reasoning_encryption=False,
                supports_non_streaming=True,
                supports_tool_resumption=True,
                supports_web_search_call_replay=True,
                requires_tool_free_finalization_for_unphased_text=True,
            ),
        )


__all__ = ["DeepSeekProviderAdapter"]
