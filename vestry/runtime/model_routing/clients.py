"""Open LLM clients from a resolved ModelSlot — the only sanctioned factory."""

from __future__ import annotations

from typing import Any

from vestry.infrastructure.clients.llm import AsyncLLMClient
from vestry.runtime.model_routing.catalog import ModelSlot
from vestry.runtime.model_routing.preferences import UserModelPreferences
from vestry.runtime.model_routing.resolver import ResolvedModelBinding, resolve


def resolve_binding(
    slot: ModelSlot | str,
    *,
    prefs: UserModelPreferences | None = None,
) -> ResolvedModelBinding:
    return resolve(slot, prefs=prefs)


def open_llm(
    slot: ModelSlot | str,
    *,
    prefs: UserModelPreferences | None = None,
    timeout: int = 120,
) -> tuple[AsyncLLMClient, ResolvedModelBinding]:
    """Construct an ``AsyncLLMClient`` for ``slot`` using the unified resolver."""

    binding = resolve(slot, prefs=prefs)
    if not binding.enabled:
        raise RuntimeError(f"Model slot {binding.slot.value} is disabled")
    client = AsyncLLMClient(provider=binding.provider, timeout=timeout)
    return client, binding


def resolve_provider_client(
    slot: ModelSlot | str,
    *,
    provider_registry: Any,
    prefs: UserModelPreferences | None = None,
) -> tuple[Any, ResolvedModelBinding]:
    """Resolve a LangGraph provider-registry client for ``slot``."""

    from vestry.orchestrator.langgraph.types import ProviderName

    binding = resolve(slot, prefs=prefs)
    if not binding.enabled:
        raise RuntimeError(f"Model slot {binding.slot.value} is disabled")
    provider = ProviderName(binding.provider)
    resolved = provider_registry.resolve(
        provider=provider,
        provider_model=binding.model,
    )
    return resolved.client, binding
