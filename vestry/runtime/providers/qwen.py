from __future__ import annotations

from vestry.config import settings
from vestry.infrastructure.clients.qwen_responses import QwenResponsesClient

from .base import BaseProviderAdapter
from .contracts import ProviderCapabilities, ProviderClientProtocol, ProviderName


class QwenProviderAdapter(BaseProviderAdapter):
    def __init__(
        self,
        *,
        client: ProviderClientProtocol | None = None,
        default_model: str | None = None,
    ) -> None:
        super().__init__(
            provider=ProviderName.QWEN,
            client=client or QwenResponsesClient(),
            default_model=(
                settings.qwen_model if default_model is None else default_model
            ),
            capabilities=ProviderCapabilities(
                supports_request_metadata=False,
                supports_reasoning_encryption=False,
                supports_non_streaming=True,
                supports_tool_resumption=True,
            ),
        )


__all__ = ["QwenProviderAdapter"]
