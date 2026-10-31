from datetime import datetime
from decimal import Decimal

import pytest

from vestry.infrastructure.ai_pricing import estimate_ai_cost_usd_ticks
from vestry.infrastructure.ai_usage import NormalizedAiUsage, _resolve_cost
from vestry.infrastructure.deepseek_pricing import resolve_tariff


def at(value):
    return datetime.fromisoformat(value)


@pytest.mark.parametrize(
    ("timestamp", "rate"),
    [
        ("2026-10-12T00:59:59Z", ".15"),
        ("2026-10-12T01:00:00Z", ".30"),
        ("2026-10-12T03:59:59Z", ".30"),
        ("2026-10-12T04:00:00Z", ".15"),
        ("2026-10-12T05:59:59Z", ".15"),
        ("2026-10-12T06:00:00Z", ".30"),
        ("2026-10-12T09:59:59Z", ".30"),
        ("2026-10-12T10:00:00Z", ".15"),
        ("2026-10-10T02:00:00Z", ".15"),  # adjusted working Saturday
        ("2026-10-11T02:00:00Z", ".15"),
        ("2026-10-07T02:00:00Z", ".15"),
        ("2026-09-25T02:00:00Z", ".15"),
        ("2026-10-12T09:00:00+08:00", ".30"),
    ],
)
def test_peak_boundaries_weekends_holidays_and_timezones(timestamp, rate):
    assert resolve_tariff("deepseek-flash", at(timestamp))[1][0] == Decimal(rate)


@pytest.mark.parametrize(
    ("model", "timestamp", "rate"),
    [
        ("deepseek-v4-flash", "2026-08-16T15:59:59Z", ".14"),
        ("deepseek-v4-flash", "2026-08-16T16:00:00Z", ".22"),
        ("deepseek-v4-flash-vision-exp", "2026-09-10T03:59:59Z", ".44"),
        ("deepseek-v4-flash-vision-exp", "2026-09-10T04:00:00Z", ".15"),
        ("deepseek-v4-pro", "2026-09-14T03:59:59Z", "1.32"),
        ("deepseek-v4-pro", "2026-09-14T04:00:00Z", ".15"),
        ("deepseek-v4-pro-high", "2026-10-12T01:00:00Z", ".30"),
        ("deepseek-v4-pro", "2026-10-31T07:36:32Z", ".15"),
        ("deepseek-v4-pro", "2026-10-31T07:36:33Z", ".66"),
        ("deepseek-v4-pro", "2026-11-02T01:00:00Z", "1.32"),
    ],
)
def test_historical_effective_prices_and_redirects(model, timestamp, rate):
    assert resolve_tariff(model, at(timestamp))[1][0] == Decimal(rate)


def test_unknown_prices_are_missing_not_free_or_current():
    for model, timestamp in [
        ("deepseek-flash", "2026-08-20T01:00:00Z"),
        ("deepseek-v4-pro", "2026-07-01T01:00:00Z"),
        ("deepseek-flash-unknown", "2026-10-12T01:00:00Z"),
    ]:
        assert resolve_tariff(model, at(timestamp)) is None


def test_cached_input_and_reasoning_not_double_charged():
    assert (
        estimate_ai_cost_usd_ticks(
            provider="deepseek",
            model="deepseek-flash",
            input_tokens=100,
            cached_input_tokens=80,
            output_tokens=30,
            reasoning_tokens=20,
            occurred_at=at("2026-10-11T02:00:00Z"),
        )
        == 212400
    )


def test_provider_actual_cost_always_wins_even_unknown_tariff():
    assert _resolve_cost(
        provider="deepseek",
        model="unknown",
        raw_usage={"cost_in_usd_ticks": 123},
        normalized=NormalizedAiUsage(input_tokens=100),
        explicit_cost_usd_ticks=None,
        occurred_at=at("2026-10-11T02:00:00Z"),
    ) == (123, "actual")
