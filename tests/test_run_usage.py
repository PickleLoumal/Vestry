from __future__ import annotations

import pytest

from vestry.runtime.run_usage import RunUsageRegistry


def test_provider_attempt_aggregates_only_explicit_completed_usage() -> None:
    registry = RunUsageRegistry()
    attempt_id = registry.start_provider_attempt(
        "run-clean",
        provider_model="glm-5.2",
    )

    in_flight = registry.get("run-clean")
    assert in_flight is not None
    assert in_flight.provider_attempts.in_flight == 1
    assert in_flight.provider_attempts.provider_usage_evaluable is False

    registry.finish_provider_attempt(
        "run-clean",
        attempt_id,
        status="completed",
        usage_reported=True,
        usage={
            "input_tokens": 11,
            "cached_input_tokens": 7,
            "output_tokens": 5,
            "reasoning_tokens": 3,
        },
    )
    snapshot = registry.record(
        "run-clean",
        {
            "input_tokens": 19,
            "cached_input_tokens": 7,
            "output_tokens": 8,
            "reasoning_tokens": 3,
        },
    )

    assert snapshot.usage.input_tokens == 19
    assert snapshot.provider_model == "glm-5.2"
    assert snapshot.provider_attempts.model_dump() == {
        "started": 1,
        "completed": 1,
        "failed": 0,
        "cancelled": 0,
        "retried": 0,
        "in_flight": 0,
        "usage_reported_attempts": 1,
        "usage_missing_attempts": 0,
        "unknown_usage_attempts": 0,
        "usage": {
            "input_tokens": 11,
            "cached_input_tokens": 7,
            "output_tokens": 5,
            "reasoning_tokens": 3,
        },
        "provider_usage_evaluable": True,
    }


def test_completed_attempt_without_explicit_provider_usage_fails_closed() -> None:
    registry = RunUsageRegistry()
    attempt_id = registry.start_provider_attempt("run-missing")

    snapshot = registry.finish_provider_attempt(
        "run-missing",
        attempt_id,
        status="completed",
        usage={"input_tokens": 999},
    )

    assert snapshot is not None
    assert snapshot.provider_attempts.usage_reported_attempts == 0
    assert snapshot.provider_attempts.usage_missing_attempts == 1
    assert snapshot.provider_attempts.usage.input_tokens == 0
    assert snapshot.provider_attempts.provider_usage_evaluable is False


@pytest.mark.parametrize("usage_reported", [False, True])
def test_retry_preserves_failed_attempt_usage_evidence(usage_reported: bool) -> None:
    registry = RunUsageRegistry()
    failed_attempt = registry.start_provider_attempt("run-retry")
    registry.finish_provider_attempt(
        "run-retry",
        failed_attempt,
        status="failed",
        usage_reported=usage_reported,
        usage={"input_tokens": 100},
    )
    retry_attempt = registry.start_provider_attempt(
        "run-retry",
        retry_of_attempt_id=failed_attempt,
    )
    snapshot = registry.finish_provider_attempt(
        "run-retry",
        retry_attempt,
        status="completed",
        usage_reported=True,
        usage={"input_tokens": 13, "output_tokens": 4},
    )

    assert snapshot is not None
    attempts = snapshot.provider_attempts
    assert attempts.started == 2
    assert attempts.completed == 1
    assert attempts.failed == 1
    assert attempts.retried == 1
    assert attempts.usage_reported_attempts == (2 if usage_reported else 1)
    assert attempts.unknown_usage_attempts == (0 if usage_reported else 1)
    assert attempts.usage.input_tokens == (113 if usage_reported else 13)
    assert attempts.usage.output_tokens == 4
    assert attempts.provider_usage_evaluable is False


def test_duplicate_terminal_is_idempotent_and_completed_attempt_cannot_be_retried() -> (
    None
):
    registry = RunUsageRegistry()
    attempt_id = registry.start_provider_attempt("run-idempotent")
    first = registry.finish_provider_attempt(
        "run-idempotent",
        attempt_id,
        status="completed",
        usage_reported=True,
        usage={"input_tokens": 2},
    )
    duplicate = registry.finish_provider_attempt(
        "run-idempotent",
        attempt_id,
        status="failed",
    )

    assert duplicate == first
    with pytest.raises(ValueError, match="failed or cancelled"):
        registry.start_provider_attempt(
            "run-idempotent",
            retry_of_attempt_id=attempt_id,
        )
    snapshot = registry.get("run-idempotent")
    assert snapshot is not None
    assert snapshot.provider_attempts.started == 1
    assert snapshot.provider_attempts.completed == 1


def test_bounded_registry_never_evicts_an_in_flight_attempt() -> None:
    registry = RunUsageRegistry(max_entries=1)
    active_attempt = registry.start_provider_attempt("run-active")
    registry.record("run-terminal", {"input_tokens": 1})

    assert registry.get("run-active") is not None
    assert registry.get("run-terminal") is not None

    registry.finish_provider_attempt(
        "run-active",
        active_attempt,
        status="cancelled",
    )

    assert registry.get("run-active") is not None
    assert registry.get("run-terminal") is None


@pytest.mark.parametrize(
    "counts",
    [
        {"started": 1, "failed": 1},
        {"started": 1, "failed": 1, "usage_missing_attempts": 1},
        {"started": 1, "completed": 1, "unknown_usage_attempts": 1},
    ],
)
def test_attempt_usage_reconciliation_rejects_missing_or_wrong_classification(counts):
    from vestry.runtime.contracts import ProviderAttemptSummary

    with pytest.raises(ValueError):
        ProviderAttemptSummary(**counts)
