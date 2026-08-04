"""Process-wide provider registry shared by product runtimes."""

from __future__ import annotations

from functools import lru_cache

from .base import ProviderRegistry


@lru_cache(maxsize=1)
def get_runtime_provider_registry() -> ProviderRegistry:
    """Return prewarmed, connection-pooled provider adapters for this process."""

    return ProviderRegistry()


__all__ = ["get_runtime_provider_registry"]
