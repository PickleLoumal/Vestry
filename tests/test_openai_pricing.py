"""GPT costs survive both recording and historical analytics projection."""

import os
from datetime import UTC, datetime

import asyncpg
import pytest

from vestry.infrastructure.ai_pricing import (
    OPENAI_PRICING_VERSION,
    estimate_ai_cost_usd_ticks,
    historical_cost_join_sql,
    provider_pricing_version,
)
from vestry.infrastructure.ai_usage import NormalizedAiUsage, _resolve_cost
from vestry.runtime.providers.openai_models import OPENAI_MODELS


@pytest.mark.parametrize(
    ("model", "expected"),
    [
        ("gpt-6.1-sol", 3_480_000),
        ("gpt-6.1-terra", 1_740_000),
        ("gpt-6-astra", 17_800_000),
        ("gpt-6-sol", 3_560_000),
        ("gpt-6-luna", 178_000),
    ],
)
def test_gpt_recording_prices_cached_input_without_double_counting_reasoning(
    model, expected
):
    assert _resolve_cost(
        provider="openai",
        model=model,
        raw_usage={},
        normalized=NormalizedAiUsage(100, 80, 30, 20),
        explicit_cost_usd_ticks=None,
    ) == (expected, "estimated")
    assert (
        provider_pricing_version(provider="openai", model=model)
        == OPENAI_PRICING_VERSION
    )


@pytest.mark.parametrize(
    ("input_tokens", "expected"),
    [
        (272_000, 137_500_000),
        (272_001, 274_270_000),
    ],
)
def test_gpt_long_context_uses_total_input_including_cache(input_tokens, expected):
    assert (
        estimate_ai_cost_usd_ticks(
            provider="openai",
            model="gpt-6.1-terra",
            input_tokens=input_tokens,
            cached_input_tokens=272_000,
            output_tokens=30,
            reasoning_tokens=20,
        )
        == expected
    )


def test_actual_cost_wins_and_subscription_or_unknown_models_are_not_api_bills():
    for provider, model in (("chatgpt", "gpt-6.1-terra"), ("openai", "unknown")):
        kwargs = {
            "provider": provider,
            "model": model,
            "raw_usage": {},
            "normalized": NormalizedAiUsage(100, 80, 30, 20),
        }
        assert _resolve_cost(**kwargs, explicit_cost_usd_ticks=None) == (None, None)
        assert _resolve_cost(**kwargs, explicit_cost_usd_ticks=0) == (0, "actual")


@pytest.mark.skipif(
    not os.getenv("VESTRY_TEST_POSTGRES_DSN"), reason="Requires PostgreSQL"
)
@pytest.mark.asyncio
async def test_historical_sql_matches_recording_and_preserves_existing_costs():
    # VALUES-only projection, inside a read-only transaction: no fixture writes.
    conn = await asyncpg.connect(os.environ["VESTRY_TEST_POSTGRES_DSN"])
    try:
        async with conn.transaction(readonly=True):
            for model in OPENAI_MODELS:
                for input_tokens in (100, 272_000, 272_001, 400_000):
                    expected = estimate_ai_cost_usd_ticks(
                        provider="openai",
                        model=model.id,
                        input_tokens=input_tokens,
                        cached_input_tokens=80,
                        output_tokens=30,
                        reasoning_tokens=20,
                    )
                    for provider, cost, source, ticks, effective_source in (
                        ("openai", None, None, expected, "estimated"),
                        ("openai", 0, "actual", 0, "actual"),
                        ("openai", 123, "actual", 123, "actual"),
                        ("openai", 456, "estimated", 456, "estimated"),
                        ("chatgpt", None, None, None, None),
                        ("unknown", None, None, None, None),
                    ):
                        row = await conn.fetchrow(
                            """SELECT effective_cost.* FROM (VALUES
                            ($1::text, $2::text, $3::bigint, 80, 30,
                             $4::bigint, $5::text, $6::timestamptz, $6::timestamptz))
                            AS usage(provider, model, input_tokens, cached_input_tokens,
                              output_tokens, cost_usd_ticks, cost_source,
                              created_at, provider_occurred_at)
                            """
                            + historical_cost_join_sql(),
                            provider,
                            model.id,
                            input_tokens,
                            cost,
                            source,
                            datetime(2026, 10, 30, tzinfo=UTC),
                        )
                        assert row["ticks"] == ticks
                        assert row["source"] == effective_source
                        if provider == "openai":
                            assert row["pricing_version"] == OPENAI_PRICING_VERSION
            # Preserve dated DeepSeek and request-based web costs after moving
            # shared projection ownership into ai_pricing.
            for model, cost, source, expected in (
                ("deepseek-flash", None, None, 212_400),
                ("deepseek-web-search", 7_500_000, "estimated", 7_500_000),
                ("unknown", None, None, None),
            ):
                row = await conn.fetchrow(
                    """SELECT effective_cost.* FROM (VALUES
                    ('deepseek', $1::text, 100, 80, 30, $2::bigint, $3::text,
                     '2026-10-11T02:00:00Z'::timestamptz, NULL::timestamptz))
                    AS usage(provider, model, input_tokens, cached_input_tokens,
                      output_tokens, cost_usd_ticks, cost_source,
                      created_at, provider_occurred_at)
                    """
                    + historical_cost_join_sql(),
                    model,
                    cost,
                    source,
                )
                assert row["ticks"] == expected
    finally:
        await conn.close()
