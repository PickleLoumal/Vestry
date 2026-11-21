"""Open LLM clients from a resolved ModelSlot — the only sanctioned factory."""

from __future__ import annotations

from typing import Any, Literal

from vestry.infrastructure.clients.llm import AsyncLLMClient
from vestry.runtime.model_routing.catalog import ModelSlot
from vestry.runtime.model_routing.preferences import UserModelPreferences
from vestry.runtime.model_routing.resolver import ResolvedModelBinding, resolve
from vestry.runtime.providers.contracts import ProviderGenerationPolicy


def provider_options_for_binding(
    binding: ResolvedModelBinding,
) -> dict[str, Any] | None:
    """Translate the binding's canonical mode into provider request options."""

    if binding.mode is None:
        return None
    from vestry.orchestrator.chat_model_modes import (
        provider_options_for_chat_model_mode,
    )

    return provider_options_for_chat_model_mode(binding.mode)


class _SlotProviderClient:
    """Apply the model slot mode and the caller's output ceiling at dispatch."""

    def __init__(
        self,
        client: Any,
        provider_options: dict[str, Any],
        generation_policy: ProviderGenerationPolicy,
        output_token_limit: int | None,
    ) -> None:
        self._client = client
        self._generation_policy = generation_policy
        self._output_token_limit = output_token_limit
        self._provider_options = dict(provider_options)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._client, name)

    async def create(self, **kwargs: Any) -> Any:
        extra_body = dict(kwargs.get("extra_body") or {})
        existing = dict(extra_body.get("provider_options") or {})
        extra_body["provider_options"] = {
            **self._provider_options,
            # A model-slot mode is the default. A specialized call site may
            # narrow it (for example, disabling reasoning for a latency-bound
            # classification) without discarding the actor's provider/model.
            **existing,
        }
        kwargs["extra_body"] = extra_body
        budget = self._generation_policy.output_budget(
            kwargs.get("max_output_tokens"), extra_body["provider_options"]
        )
        if self._output_token_limit is not None:
            budget = (
                min(budget, self._output_token_limit)
                if budget is not None
                else self._output_token_limit
            )
        if budget is not None:
            kwargs["max_output_tokens"] = budget
        return await self._client.create(**kwargs)


def resolve_binding(
    slot: ModelSlot | str,
    *,
    prefs: UserModelPreferences | None = None,
    input_modality: Literal["text", "image"] = "text",
) -> ResolvedModelBinding:
    return resolve(slot, prefs=prefs, input_modality=input_modality)


def open_llm(
    slot: ModelSlot | str,
    *,
    prefs: UserModelPreferences | None = None,
    timeout: int = 120,
    input_modality: Literal["text", "image"] = "text",
) -> tuple[AsyncLLMClient, ResolvedModelBinding]:
    """Construct an ``AsyncLLMClient`` for ``slot`` using the unified resolver."""

    binding = resolve(slot, prefs=prefs, input_modality=input_modality)
    if not binding.enabled:
        raise RuntimeError(f"Model slot {binding.slot.value} is disabled")
    if binding.provider == "typesafe":
        raise RuntimeError("TypeSafe requires its native System One client")
    provider_options = provider_options_for_binding(binding)
    client_kwargs: dict[str, Any] = {
        "provider": binding.provider,
        "model": binding.model,
        "timeout": timeout,
    }
    if provider_options is not None:
        client_kwargs["provider_options"] = provider_options
    client = AsyncLLMClient(**client_kwargs)
    return client, binding


def resolve_provider_client(
    slot: ModelSlot | str,
    *,
    provider_registry: Any,
    prefs: UserModelPreferences | None = None,
    input_modality: Literal["text", "image"] = "text",
    output_token_limit: int | None = None,
) -> tuple[Any, ResolvedModelBinding]:
    """Resolve a runtime provider-registry client for ``slot``."""

    from vestry.runtime.providers.contracts import ProviderName

    binding = resolve(slot, prefs=prefs, input_modality=input_modality)
    if not binding.enabled:
        raise RuntimeError(f"Model slot {binding.slot.value} is disabled")
    provider = ProviderName(binding.provider)
    resolved = provider_registry.resolve(
        provider=provider,
        provider_model=binding.model,
    )
    provider_options = provider_options_for_binding(binding)
    client = (
        _SlotProviderClient(
            resolved.client,
            provider_options or {},
            resolved.generation_policy,
            output_token_limit,
        )
        if provider_options is not None or output_token_limit is not None
        else resolved.client
    )
    return client, binding
