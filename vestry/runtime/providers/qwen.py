from __future__ import annotations

from dataclasses import replace

from vestry.config import (
    QWEN_CONTEXT_WINDOW_MAX,
    QWEN_CONTEXT_WINDOW_MIN,
    settings,
)
from vestry.infrastructure.clients.qwen_responses import QwenResponsesClient

from .base import BaseProviderAdapter
from .contracts import (
    ProviderCapabilities,
    ProviderClientProtocol,
    ProviderName,
    ResolvedProvider,
)
from .model_info import ProviderModelInfo

_UNSET = object()


class QwenProviderAdapter(BaseProviderAdapter):
    def __init__(
        self,
        *,
        client: ProviderClientProtocol | None = None,
        default_model: str | None = None,
        context_window_override: object = _UNSET,
    ) -> None:
        resolved_override = (
            settings.qwen_context_window_override
            if context_window_override is _UNSET
            else context_window_override
        )
        if resolved_override is not None and (
            isinstance(resolved_override, bool)
            or not isinstance(resolved_override, int)
            or not (
                QWEN_CONTEXT_WINDOW_MIN
                <= resolved_override
                <= QWEN_CONTEXT_WINDOW_MAX
            )
        ):
            raise ValueError(
                "Qwen context window override must be between "
                f"{QWEN_CONTEXT_WINDOW_MIN} and {QWEN_CONTEXT_WINDOW_MAX}"
            )
        self._context_window_override = (
            resolved_override if isinstance(resolved_override, int) else None
        )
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
