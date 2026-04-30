from __future__ import annotations

from vestry.config import settings
from vestry.infrastructure.clients.xai_responses import XAIResponsesClient
from vestry.infrastructure.clients.xai_sdk_responses import XAISDKResponsesClient

from ..types import ProviderCapabilities, ProviderClientProtocol, ProviderName
from .base import BaseProviderAdapter


class XAIProviderAdapter(BaseProviderAdapter):
    def __init__(
        self,
        *,
        client: ProviderClientProtocol | None = None,
        default_model: str | None = None,
        use_sdk_client: bool = False,
    ) -> None:
        resolved_client = client or (
            XAISDKResponsesClient() if use_sdk_client else XAIResponsesClient()
        )
        super().__init__(
            provider=ProviderName.XAI,
            client=resolved_client,
            default_model=(
                settings.xai_reasoning_model if default_model is None else default_model
            ),
            capabilities=ProviderCapabilities(
                supports_request_metadata=False,
                supports_reasoning_encryption=True,
                supports_non_streaming=not use_sdk_client,
                supports_tool_resumption=True,
            ),
        )


__all__ = ["XAIProviderAdapter"]
