from __future__ import annotations

from typing import Any

from .base import BaseProviderAdapter
from .contracts import (
    ProviderCapabilities,
    ProviderClientProtocol,
    ProviderGenerationPolicy,
    ProviderName,
)


class DeepSeekGenerationPolicy(ProviderGenerationPolicy):
    """Choose an explicit Responses allowance for both admission and the wire."""

    def output_budget(
        self, configured: int | None, options: dict[str, Any]
    ) -> int | None:
        from vestry.infrastructure.clients.deepseek_responses import (
            resolve_deepseek_reasoning_effort,
        )

        if configured is None:
            effort = resolve_deepseek_reasoning_effort({"provider_options": options})
            # Keep room for reasoning when the wire request enables it.
            configured = 8192 if effort == "none" else 131072
        return super().output_budget(configured, options)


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
