from __future__ import annotations

from dataclasses import replace

from vestry.config import QWEN_CONTEXT_WINDOW_MAX, QWEN_CONTEXT_WINDOW_MIN

from .base import BaseProviderAdapter
from .contracts import (
    ProviderCapabilities,
    ProviderClientProtocol,
    ProviderGenerationPolicy,
    ProviderName,
    ResolvedProvider,
)
from .model_info import ProviderModelInfo


class QwenProviderAdapter(BaseProviderAdapter):
    def __init__(
        self,
        *,
        client: ProviderClientProtocol,
        default_model: str,
        context_window_override: int | None,
        generation_policy: ProviderGenerationPolicy,
    ) -> None:
        if context_window_override is not None and (
            isinstance(context_window_override, bool)
            or not (
                QWEN_CONTEXT_WINDOW_MIN
                <= context_window_override
                <= QWEN_CONTEXT_WINDOW_MAX
            )
        ):
            raise ValueError(
                "Qwen context window override must be between "
                f"{QWEN_CONTEXT_WINDOW_MIN} and {QWEN_CONTEXT_WINDOW_MAX}"
            )
        self._context_window_override = context_window_override
        super().__init__(
            provider=ProviderName.QWEN,
            client=client,
            default_model=default_model,
            capabilities=ProviderCapabilities(
                supports_request_metadata=False,
                supports_reasoning_encryption=False,
                supports_non_streaming=True,
                supports_tool_resumption=True,
            ),
            generation_policy=generation_policy,
        )

    def resolve(self, *, provider_model: str | None = None) -> ResolvedProvider:
        resolved = super().resolve(provider_model=provider_model)
        if (
            self._context_window_override is None
            or resolved.model != self.default_model
        ):
            return resolved
        return replace(
            resolved,
            model_info=ProviderModelInfo(
                context_window=self._context_window_override,
                source_url="configuration:QWEN_CONTEXT_WINDOW_OVERRIDE",
            ),
        )


__all__ = ["QwenProviderAdapter"]
