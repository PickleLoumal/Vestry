from __future__ import annotations

from vestry.config import settings
from vestry.infrastructure.clients.gemini_responses import GeminiResponsesClient

from .base import BaseProviderAdapter
from .contracts import ProviderCapabilities, ProviderClientProtocol, ProviderName


class GeminiProviderAdapter(BaseProviderAdapter):
    def __init__(
        self,
        *,
        client: ProviderClientProtocol | None = None,
        default_model: str | None = None,
    ) -> None:
        super().__init__(
            provider=ProviderName.GEMINI,
            client=client or GeminiResponsesClient(),
            default_model=settings.gemini_model
            if default_model is None
            else default_model,
            capabilities=ProviderCapabilities(
                supports_request_metadata=False,
                supports_reasoning_encryption=False,
                supports_non_streaming=False,
                supports_tool_resumption=True,
            ),
        )


__all__ = ["GeminiProviderAdapter"]
