from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass, field

from vestry.config import (
    QWEN_CONTEXT_WINDOW_MAX,
    QWEN_CONTEXT_WINDOW_MIN,
    settings,
)

from .contracts import (
    ProviderCapabilities,
    ProviderClientProtocol,
    ProviderGenerationPolicy,
    ProviderName,
    ResolvedProvider,
    normalize_optional_model,
)
from .model_info import resolve_provider_model_info


@dataclass(frozen=True, slots=True)
class ProviderDefaults:
    default_provider: ProviderName | str | None = None
    xai_model: str = field(default_factory=lambda: settings.xai_reasoning_model)
    gemini_model: str = field(default_factory=lambda: settings.gemini_model)
    glm_model: str = field(default_factory=lambda: settings.glm_model)
    deepseek_model: str = field(default_factory=lambda: settings.deepseek_model)
    qwen_model: str = field(default_factory=lambda: settings.qwen_model)
    openai_model: str = field(default_factory=lambda: settings.openai_model)
    qwen_context_window_override: int | None = field(
        default_factory=lambda: settings.qwen_context_window_override
    )
    glm_fresh_chain_fallback_model: str | None = field(
        default_factory=lambda: settings.glm_fallback_model
    )
    deepseek_thinking_output_token_floor: int = field(
        default_factory=lambda: settings.deepseek_thinking_max_output_tokens
    )
    qwen_thinking_output_token_floor: int = field(
        default_factory=lambda: settings.qwen_thinking_max_output_tokens
    )

    def __post_init__(self) -> None:
        normalized_xai_model = normalize_optional_model(self.xai_model)
        normalized_gemini_model = normalize_optional_model(self.gemini_model)
        normalized_glm_model = normalize_optional_model(self.glm_model)
        normalized_deepseek_model = normalize_optional_model(self.deepseek_model)
        normalized_qwen_model = normalize_optional_model(self.qwen_model)
        normalized_openai_model = normalize_optional_model(self.openai_model)
        if normalized_openai_model is None:
            raise ValueError("ProviderDefaults.openai_model must not be blank")
        object.__setattr__(self, "openai_model", normalized_openai_model)
        if normalized_xai_model is None:
            raise ValueError("ProviderDefaults.xai_model must not be blank")
        if normalized_gemini_model is None:
            raise ValueError("ProviderDefaults.gemini_model must not be blank")
        if normalized_glm_model is None:
            raise ValueError("ProviderDefaults.glm_model must not be blank")
        if normalized_deepseek_model is None:
            raise ValueError("ProviderDefaults.deepseek_model must not be blank")
        if normalized_qwen_model is None:
            raise ValueError("ProviderDefaults.qwen_model must not be blank")
        if self.qwen_context_window_override is not None and (
            isinstance(self.qwen_context_window_override, bool)
            or not isinstance(self.qwen_context_window_override, int)
            or not (
                QWEN_CONTEXT_WINDOW_MIN
                <= self.qwen_context_window_override
                <= QWEN_CONTEXT_WINDOW_MAX
            )
        ):
            raise ValueError(
                "ProviderDefaults.qwen_context_window_override must be between "
                f"{QWEN_CONTEXT_WINDOW_MIN} and {QWEN_CONTEXT_WINDOW_MAX}"
            )
        object.__setattr__(self, "xai_model", normalized_xai_model)
        object.__setattr__(self, "gemini_model", normalized_gemini_model)
        object.__setattr__(self, "glm_model", normalized_glm_model)
        object.__setattr__(self, "deepseek_model", normalized_deepseek_model)
        object.__setattr__(self, "qwen_model", normalized_qwen_model)
        object.__setattr__(
            self,
            "glm_fresh_chain_fallback_model",
            normalize_optional_model(self.glm_fresh_chain_fallback_model),
        )
        for field_name in (
            "deepseek_thinking_output_token_floor",
            "qwen_thinking_output_token_floor",
        ):
            value = getattr(self, field_name)
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise ValueError(f"ProviderDefaults.{field_name} must be non-negative")


class BaseProviderAdapter:
    def __init__(
        self,
        *,
        provider: ProviderName,
        client: ProviderClientProtocol,
        default_model: str,
        capabilities: ProviderCapabilities,
        generation_policy: ProviderGenerationPolicy | None = None,
    ) -> None:
        normalized_default_model = normalize_optional_model(default_model)
        if normalized_default_model is None:
            raise ValueError(
                f"Provider {provider.value!r} default model must not be blank"
            )
        self._provider = provider
        self._client = client
        self._default_model = normalized_default_model
        self._capabilities = capabilities
        self._generation_policy = generation_policy or ProviderGenerationPolicy()

    @property
    def provider(self) -> ProviderName:
        return self._provider

    @property
    def client(self) -> ProviderClientProtocol:
        return self._client

    @property
    def capabilities(self) -> ProviderCapabilities:
        return self._capabilities

    @property
    def default_model(self) -> str:
        return self._default_model

    def resolve(self, *, provider_model: str | None = None) -> ResolvedProvider:
        # Resolve metadata before an actor scope exists; create() reads that
        # actor's credentials when the request is actually executed.
        normalized_model = normalize_optional_model(provider_model)
        model = normalized_model or self.default_model
        return ResolvedProvider(
            name=self.provider,
            model=model,
            client=self.client,
            capabilities=self.capabilities,
            generation_policy=self._generation_policy,
            model_info=resolve_provider_model_info(
                provider=self.provider.value,
                model=model,
            ),
        )

    async def close(self) -> None:
        await self.client.close()


class ProviderRegistry:
    def __init__(
        self,
        *,
        defaults: ProviderDefaults | None = None,
        xai_factory: Callable[[], ProviderClientProtocol] | None = None,
        gemini_factory: Callable[[], ProviderClientProtocol] | None = None,
        glm_factory: Callable[[], ProviderClientProtocol] | None = None,
        deepseek_factory: Callable[[], ProviderClientProtocol] | None = None,
        qwen_factory: Callable[[], ProviderClientProtocol] | None = None,
        openai_factory: Callable[[], ProviderClientProtocol] | None = None,
        chatgpt_factory: Callable[[], ProviderClientProtocol] | None = None,
    ) -> None:
        self._defaults = defaults or ProviderDefaults()
        self._xai_factory = xai_factory
        self._gemini_factory = gemini_factory
        self._glm_factory = glm_factory
        self._deepseek_factory = deepseek_factory
        self._qwen_factory = qwen_factory
        self._openai_factories = {
            ProviderName.OPENAI: openai_factory,
            ProviderName.CHATGPT: chatgpt_factory,
        }
        self._adapters: dict[ProviderName, BaseProviderAdapter] = {}

    def resolve(
        self,
        *,
        provider: ProviderName | str | None = None,
        provider_model: str | None = None,
    ) -> ResolvedProvider:
        provider_name = self._coerce_provider_name(provider)
        adapter = self._get_adapter(provider_name)
        return adapter.resolve(provider_model=provider_model)

    async def close(self) -> None:
        for adapter in self._adapters.values():
            await adapter.close()

    async def prewarm_transports(self) -> dict[str, str]:
        """Best-effort DNS/TLS warmup for configured provider connection pools."""

        async def _prewarm(provider: ProviderName) -> tuple[str, str]:
            try:
                adapter = self._get_adapter(provider)
                if not adapter.client.enabled:
                    return provider.value, "disabled"
                warmer = getattr(adapter.client, "prewarm_transport", None)
                if not callable(warmer):
                    return provider.value, "unsupported"
                await warmer()
            except Exception as exc:
                return provider.value, f"failed:{type(exc).__name__}"
            return provider.value, "warmed"

        results = await asyncio.gather(
            *(_prewarm(provider) for provider in ProviderName)
        )
        return dict(results)

    def _coerce_provider_name(
        self, provider: ProviderName | str | None
    ) -> ProviderName:
        if provider is None:
            provider = self._defaults.default_provider
        if provider is None:
            raise ValueError(
                "No default provider configured for the runtime provider layer. "
                "Pass an explicit provider or configure "
                "ProviderDefaults.default_provider."
            )
        if isinstance(provider, ProviderName):
            return provider
        normalized = provider.strip().lower()
        for candidate in ProviderName:
            if normalized == candidate.value:
                return candidate

        supported = ", ".join(candidate.value for candidate in ProviderName)
        raise ValueError(
            f"Unsupported provider {provider!r}. Supported providers: {supported}"
        )

    def _get_adapter(self, provider: ProviderName) -> BaseProviderAdapter:
        adapter = self._adapters.get(provider)
        if adapter is not None:
            return adapter

        adapter = self._build_adapter(provider)
        self._adapters[provider] = adapter
        return adapter

    def _build_adapter(self, provider: ProviderName) -> BaseProviderAdapter:
        if provider in self._openai_factories:
            from .openai import OpenAIProviderAdapter

            factory = self._openai_factories[provider]
            return OpenAIProviderAdapter(
                provider=provider,
                client=factory() if factory else None,
                default_model=self._defaults.openai_model,
            )
        if provider is ProviderName.GEMINI:
            from .gemini import GeminiProviderAdapter

            client = (
                self._gemini_factory() if self._gemini_factory is not None else None
            )
            return GeminiProviderAdapter(
                client=client,
                default_model=self._defaults.gemini_model,
            )
        if provider is ProviderName.GLM:
            from vestry.infrastructure.clients.glm_responses import GLMResponsesClient

            from .glm import GLMProviderAdapter

            client = (
                self._glm_factory()
                if self._glm_factory is not None
                else GLMResponsesClient()
            )
            return GLMProviderAdapter(
                client=client,
                default_model=self._defaults.glm_model,
                generation_policy=ProviderGenerationPolicy(
                    fresh_chain_fallback_models=(
                        (self._defaults.glm_fresh_chain_fallback_model,)
                        if self._defaults.glm_fresh_chain_fallback_model is not None
                        else ()
                    )
                ),
            )
        if provider is ProviderName.DEEPSEEK:
            from vestry.infrastructure.clients.deepseek_responses import (
                DeepSeekResponsesClient,
            )

            from .deepseek import DeepSeekGenerationPolicy, DeepSeekProviderAdapter

            client = (
                self._deepseek_factory()
                if self._deepseek_factory is not None
                else DeepSeekResponsesClient()
            )
            return DeepSeekProviderAdapter(
                client=client,
                default_model=self._defaults.deepseek_model,
                generation_policy=DeepSeekGenerationPolicy(
                    thinking_output_token_floor=(
                        self._defaults.deepseek_thinking_output_token_floor
                    )
                ),
            )
        if provider is ProviderName.QWEN:
            from vestry.infrastructure.clients.qwen_responses import QwenResponsesClient

            from .qwen import QwenProviderAdapter

            client = (
                self._qwen_factory()
                if self._qwen_factory is not None
                else QwenResponsesClient(
                    thinking_max_output_tokens=(
                        self._defaults.qwen_thinking_output_token_floor
                    )
                )
            )
            return QwenProviderAdapter(
                client=client,
                default_model=self._defaults.qwen_model,
                context_window_override=(self._defaults.qwen_context_window_override),
                generation_policy=ProviderGenerationPolicy(
                    thinking_output_token_floor=(
                        self._defaults.qwen_thinking_output_token_floor
                    )
                ),
            )

        from .xai import XAIProviderAdapter

        client = self._xai_factory() if self._xai_factory is not None else None
        return XAIProviderAdapter(
            client=client,
            default_model=self._defaults.xai_model,
        )


__all__ = [
    "BaseProviderAdapter",
    "ProviderDefaults",
    "ProviderRegistry",
]
