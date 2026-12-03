from __future__ import annotations

from .base import BaseProviderAdapter
from .contracts import ProviderCapabilities, ProviderClientProtocol, ProviderName


class OpenAIProviderAdapter(BaseProviderAdapter):
    def __init__(
        self,
        *,
        provider: ProviderName = ProviderName.OPENAI,
        client: ProviderClientProtocol,
        default_model: str,
    ) -> None:
        if provider not in {ProviderName.OPENAI, ProviderName.CHATGPT}:
            raise ValueError("OpenAI adapter requires an OpenAI or ChatGPT provider")
        super().__init__(
            provider=provider,
            client=client,
            default_model=default_model,
            capabilities=ProviderCapabilities(
                supports_request_metadata=provider is ProviderName.OPENAI,
                supports_reasoning_encryption=True,
                # OAuth always streams on the wire; the client collects and
                # validates that same stream for non-streaming product callers.
                supports_non_streaming=True,
                supports_tool_resumption=True,
                supports_web_search_call_replay=True,
            ),
        )
