from __future__ import annotations

from vestry.config import settings
from vestry.infrastructure.clients.glm_responses import GLMResponsesClient

from .base import BaseProviderAdapter
from .contracts import ProviderCapabilities, ProviderClientProtocol, ProviderName


class GLMProviderAdapter(BaseProviderAdapter):
    def __init__(
        self,
        *,
        client: ProviderClientProtocol | None = None,
        default_model: str | None = None,
    ) -> None:
        super().__init__(
            provider=ProviderName.GLM,
            client=client or GLMResponsesClient(),
            default_model=(
                settings.glm_model if default_model is None else default_model
            ),
            capabilities=ProviderCapabilities(
                supports_request_metadata=False,
                supports_reasoning_encryption=False,
                supports_non_streaming=True,
                supports_tool_resumption=True,
            ),
        )


__all__ = ["GLMProviderAdapter"]
