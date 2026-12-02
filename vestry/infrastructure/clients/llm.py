"""Non-streaming text generation for caller-owned background tasks."""

from __future__ import annotations

from typing import Any

from vestry.config import settings
from vestry.infrastructure.clients.inference_transport import (
    inference_unavailable_error,
    managed_inference,
)
from vestry.infrastructure.clients.response_turn_adapter import extract_response_text
from vestry.runtime.providers.base import create_provider_client
from vestry.runtime.providers.contracts import ProviderName


class AsyncLLMClient:
    def __init__(
        self,
        provider: str | None = None,
        timeout: int = 120,
        provider_options: dict[str, Any] | None = None,
        *,
        model: str | None = None,
    ):
        name = ProviderName(provider or settings.llm_provider)
        if managed_inference() and name is ProviderName.CHATGPT:
            name = ProviderName.OPENAI
        self._provider = name
        self._responses = create_provider_client(name, timeout=timeout)
        settings_provider = "openai" if name is ProviderName.CHATGPT else name.value
        self._model = model or getattr(settings, f"{settings_provider}_model")
        self._provider_options = dict(provider_options or {})

    async def close(self) -> None:
        await self._responses.close()

    @property
    def enabled(self) -> bool:
        return self._responses.enabled

    @property
    def provider(self) -> str:
        return self._provider.value

    def _require_enabled(self) -> None:
        if not self.enabled:
            provider_name = self._provider.upper()
            raise inference_unavailable_error(
                RuntimeError(
                    f"{provider_name} API key is not configured. "
                    "Save it in Settings → API keys."
                )
            )

    async def chat(
        self,
        messages: list[dict[str, str]],
        max_tokens: int | None = None,
        temperature: float = 0.2,
        json_mode: bool = False,
        model: str | None = None,
        provider_options: dict[str, Any] | None = None,
    ) -> str:
        self._require_enabled()
        options = (
            self._provider_options if provider_options is None else provider_options
        )
        response = await self._responses.create(
            model=model or self._model,
            input=messages,
            max_output_tokens=max_tokens,
            temperature=temperature,
            text={"format": {"type": "json_object"}} if json_mode else None,
            stream=False,
            **(
                {"extra_body": {"provider_options": options}}
                if options
                and self._provider not in {ProviderName.XAI, ProviderName.GEMINI}
                else {}
            ),
        )
        return extract_response_text(response)
