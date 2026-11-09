"""Shared retry decisions for runtime streams and direct non-stream calls.

The caller owns replay safety and accounting; this module never sends requests.
"""

from __future__ import annotations

import asyncio
import math
import random
from dataclasses import dataclass

import httpx


def is_retryable_provider_failure(exc: BaseException) -> bool:
    if isinstance(exc, asyncio.CancelledError):
        return False
    explicit = getattr(exc, "retryable", None)
    if explicit is False:
        return False
    status = getattr(exc, "status_code", None)
    if status is None:
        response = getattr(exc, "response", None)
        status = getattr(response, "status_code", None)
    retryable_statuses = {408, 409, 425, 429, 500, 502, 503, 504}
    text = str(exc).lower()
    retryable_transport = any(
        token in text
        for token in (
            "timeout",
            "timed out",
            "connection reset",
            "connection refused",
            "stream closed",
            "temporarily unavailable",
            "remote protocol",
            "rate limit",
            "api error 429",
            "api error 500",
            "api error 502",
            "api error 503",
            "api error 504",
        )
    )
    return bool(
        explicit is True
        or isinstance(exc, httpx.TransportError)
        or status in retryable_statuses
        or retryable_transport
    )


@dataclass(frozen=True, slots=True)
class ProviderRetryPolicy:
    """Retry transport failures until a provider turn is canonically sealed."""

    max_attempts: int = 3
    base_delay_seconds: float = 1.0
    max_delay_seconds: float = 30.0

    def is_retryable(self, exc: BaseException) -> bool:
        return is_retryable_provider_failure(exc)

    def delay_seconds(self, attempt: int, exc: BaseException) -> float | None:
        error_max_attempts = getattr(exc, "max_attempts", self.max_attempts)
        effective_max_attempts = (
            min(self.max_attempts, error_max_attempts)
            if isinstance(error_max_attempts, int) and error_max_attempts > 0
            else self.max_attempts
        )
        if attempt >= effective_max_attempts or not self.is_retryable(exc):
            return None
        retry_after = getattr(exc, "retry_after_seconds", None)
        if (
            isinstance(retry_after, int | float)
            and math.isfinite(retry_after)
            and retry_after >= 0
        ):
            # Retry-After is a minimum, not subject to our backoff ceiling.
            return float(retry_after)
        ceiling = min(
            self.base_delay_seconds * (2 ** max(0, attempt - 1)),
            self.max_delay_seconds,
        )
        # Equal jitter prevents synchronized retries while retaining a minimum pause.
        return random.uniform(ceiling / 2, ceiling)
