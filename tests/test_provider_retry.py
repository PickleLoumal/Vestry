"""Shared backpressure policy; HTTP and streaming replay safety have own tests."""

import asyncio
from types import SimpleNamespace

import pytest

from vestry.infrastructure.clients.provider_retry import ProviderRetryPolicy


def test_server_minimum_is_not_cut_to_client_backoff_ceiling():
    policy = ProviderRetryPolicy()
    for delay in (0, 60, 120):
        error = SimpleNamespace(retryable=True, retry_after_seconds=delay)
        assert policy.delay_seconds(1, error) == delay
        assert policy.delay_seconds(2, error) == delay
        assert policy.delay_seconds(3, error) is None


def test_concurrent_clients_have_jittered_bounded_exponential_backoff():
    policy = ProviderRetryPolicy(max_attempts=10, max_delay_seconds=8)
    error = SimpleNamespace(status_code=429)
    for attempt, ceiling in ((1, 1), (2, 2), (3, 4), (8, 8)):
        samples = [policy.delay_seconds(attempt, error) for _ in range(100)]
        assert all(ceiling / 2 <= d <= ceiling for d in samples)
        assert len(set(samples)) > 1


@pytest.mark.parametrize("retry_after", [float("nan"), float("inf"), -1, None])
def test_invalid_retry_after_uses_finite_backoff(retry_after):
    error = SimpleNamespace(status_code=429, retry_after_seconds=retry_after)
    assert 0.5 <= ProviderRetryPolicy().delay_seconds(1, error) <= 1


def test_cancellation_permanent_error_and_attempt_budget_stop_retries():
    policy = ProviderRetryPolicy()
    assert policy.delay_seconds(1, asyncio.CancelledError()) is None
    assert (
        policy.delay_seconds(1, SimpleNamespace(status_code=429, retryable=False))
        is None
    )
    assert (
        policy.delay_seconds(1, SimpleNamespace(retryable=True, max_attempts=1)) is None
    )
