from __future__ import annotations

from datetime import date
from uuid import uuid4

from vestry.infrastructure.ai_pricing import estimate_ai_cost_usd_ticks
from vestry.infrastructure.ai_usage import normalize_ai_usage, range_start
from vestry.presentation.routers.ai_usage import AiUsageResponse


def test_normalize_ai_usage_reads_zai_cache_details() -> None:
    usage = normalize_ai_usage(
        {
            "prompt_tokens": 120,
            "completion_tokens": 30,
            "prompt_tokens_details": {"cached_tokens": 80},
            "completion_tokens_details": {"reasoning_tokens": 5},
        }
    )

    assert usage.input_tokens == 120
    assert usage.cached_input_tokens == 80
    assert usage.output_tokens == 30
    assert usage.reasoning_tokens == 5


def test_normalize_ai_usage_reads_gemini_cache_details() -> None:
    usage = normalize_ai_usage(
        {
            "promptTokenCount": 240,
            "cachedContentTokenCount": 160,
            "candidatesTokenCount": 40,
            "thoughtsTokenCount": 12,
        }
    )

    assert usage.input_tokens == 240
    assert usage.cached_input_tokens == 160
    assert usage.output_tokens == 40
    assert usage.reasoning_tokens == 12


def test_normalize_ai_usage_reads_xai_responses_cache_details() -> None:
    usage = normalize_ai_usage(
        {
            "input_tokens": 90,
            "input_tokens_details": {"cached_tokens": 45},
            "output_tokens": 20,
            "output_tokens_details": {"reasoning_tokens": 8},
        }
    )

    assert usage.input_tokens == 90
    assert usage.cached_input_tokens == 45
    assert usage.output_tokens == 20
    assert usage.reasoning_tokens == 8


def test_range_start_is_inclusive() -> None:
    today = date(2026, 7, 18)

    assert range_start("7d", today=today) == date(2026, 7, 12)
    assert range_start("30d", today=today) == date(2026, 6, 19)
    assert range_start("all", today=today) is None


def test_glm_cost_estimate_applies_cached_input_rate() -> None:
    assert estimate_ai_cost_usd_ticks(
        provider="glm",
        model="glm-5.2",
        input_tokens=120,
        cached_input_tokens=80,
        output_tokens=30,
        reasoning_tokens=5,
    ) == 2_088_000


def test_gemini_cost_estimate_bills_thinking_as_output() -> None:
    assert estimate_ai_cost_usd_ticks(
        provider="gemini",
        model="gemini-3.5-flash",
        input_tokens=240,
        cached_input_tokens=160,
        output_tokens=40,
        reasoning_tokens=12,
    ) == 6_120_000


def test_free_and_unknown_model_costs_remain_distinct() -> None:
    assert (
        estimate_ai_cost_usd_ticks(
            provider="glm",
            model="glm-4.7-flash",
            input_tokens=1_000,
            cached_input_tokens=500,
            output_tokens=200,
            reasoning_tokens=0,
        )
        == 0
    )
    assert (
        estimate_ai_cost_usd_ticks(
            provider="unknown",
            model="custom-model",
            input_tokens=1_000,
            cached_input_tokens=0,
            output_tokens=200,
            reasoning_tokens=0,
        )
        is None
    )


def test_ai_usage_response_accepts_native_database_uuid() -> None:
    event_id = uuid4()

    response = AiUsageResponse.model_validate(
        {
            "range": "30d",
            "start_date": "2026-06-19",
            "totals": {
                "requests": 1,
                "input_tokens": 120,
                "cached_input_tokens": 80,
                "output_tokens": 30,
                "reasoning_tokens": 5,
                "total_tokens": 150,
            },
            "daily": [],
            "recent": [
                {
                    "id": event_id,
                    "created_at": "2026-07-18T04:17:00+00:00",
                    "scenario": "chat",
                    "provider": "glm",
                    "model": "glm-5.2",
                    "input_tokens": 120,
                    "cached_input_tokens": 80,
                    "output_tokens": 30,
                    "reasoning_tokens": 5,
                    "total_tokens": 150,
                    "cost_usd_ticks": 2_088_000,
                    "cost_source": "estimated",
                    "duration_ms": 250,
                }
            ],
        }
    )

    assert response.recent[0].id == event_id
    assert response.model_dump(mode="json")["recent"][0]["id"] == str(event_id)
    assert response.recent[0].cost_source == "estimated"
    assert response.recent[0].cost_usd_ticks == 2_088_000
