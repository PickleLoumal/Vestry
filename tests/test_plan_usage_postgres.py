"""Monthly usage agrees across totals, model groups, dates and request pages."""

import os
from datetime import UTC, date, datetime
from uuid import uuid4

import asyncpg
import pytest

from vestry.infrastructure.ai_usage import load_ai_usage_summary
from vestry.ledger.business_date import actor_timezone_scope
from vestry.presentation.routers.ai_usage import AiUsageResponse

pytestmark = pytest.mark.skipif(
    not os.getenv("VESTRY_TEST_POSTGRES_DSN"), reason="Requires isolated PostgreSQL"
)


@pytest.mark.asyncio
async def test_monthly_models_cover_all_pages_and_respect_owner_and_local_dates():
    owner, other = str(uuid4()), str(uuid4())
    conn = await asyncpg.connect(os.environ["VESTRY_TEST_POSTGRES_DSN"])
    try:
        rows = (
            [
                (
                    uuid4(),
                    owner,
                    "alpha",
                    None,
                    100,
                    10,
                    datetime(2026, 10, 5, 12, tzinfo=UTC),
                )
                for _ in range(100)
            ]
            + [
                (
                    uuid4(),
                    owner,
                    "alpha",
                    "high",
                    200,
                    20,
                    datetime(2026, 10, 5, 12, tzinfo=UTC),
                )
                for _ in range(50)
            ]
            + [
                (
                    uuid4(),
                    owner,
                    "beta",
                    None,
                    100,
                    None,
                    datetime(2026, 10, 5, 12, tzinfo=UTC),
                ),
                (
                    uuid4(),
                    owner,
                    "boundary",
                    None,
                    13,
                    3,
                    datetime(2026, 9, 30, 16, tzinfo=UTC),
                ),
                (
                    uuid4(),
                    owner,
                    "prior",
                    None,
                    999,
                    99,
                    datetime(2026, 9, 30, 15, 59, tzinfo=UTC),
                ),
                (
                    uuid4(),
                    owner,
                    "next",
                    None,
                    999,
                    99,
                    datetime(2026, 10, 31, 16, tzinfo=UTC),
                ),
                (
                    uuid4(),
                    other,
                    "other",
                    None,
                    999,
                    99,
                    datetime(2026, 10, 5, 12, tzinfo=UTC),
                ),
            ]
        )
        await conn.executemany(
            """INSERT INTO ai_usage_events
            (id,user_id,scenario,provider,model,reasoning_effort,input_tokens,
             total_tokens,cost_usd_ticks,cost_source,created_at,provider_occurred_at)
            VALUES ($1,$2,'chat','test',$3,$4,$5,$5,$6,
                    CASE WHEN $6::bigint IS NULL THEN NULL ELSE 'estimated' END,$7,$7)
            """,
            rows,
        )
        with actor_timezone_scope("Asia/Hong_Kong"):
            payload = await load_ai_usage_summary(
                user_id=owner,
                start_date=date(2026, 10, 1),
                end_date=date(2026, 10, 31),
                page_size=25,
            )
            monthly = AiUsageResponse.model_validate(payload)
            assert monthly.timezone == "Asia/Hong_Kong"
            assert monthly.available_months == ["2026-11", "2026-10", "2026-09"]
            assert monthly.totals.requests == 152
            assert monthly.totals.total_tokens == 20_113
            assert monthly.totals.cost_usd_ticks == 2003
            assert monthly.totals.costed_requests == 151
            assert len(monthly.recent) == 25
            assert sum(group.requests for group in monthly.models) == 152
            assert sum(group.total_tokens for group in monthly.models) == 20_113
            assert sum(day.total_tokens for day in monthly.daily) == 20_113
            assert monthly.comparison.requests.percent == 15_100
            assert monthly.comparison.total_tokens.direction == "up"
            for key in (
                "requests",
                "total_tokens",
                "cost_usd_ticks",
                "costed_requests",
                "actual_cost_usd_ticks",
                "estimated_cost_usd_ticks",
                "missing_cost_requests",
            ):
                assert sum(getattr(day, key) for day in monthly.daily) == getattr(
                    monthly.totals, key
                )
                assert sum(getattr(model, key) for model in monthly.models) == getattr(
                    monthly.totals, key
                )
            assert {group.model_label for group in monthly.models} == {
                "alpha",
                "alpha-high",
                "beta",
                "boundary",
            }
            page2 = await load_ai_usage_summary(
                user_id=owner,
                start_date=date(2026, 10, 1),
                end_date=date(2026, 10, 31),
                page=2,
                page_size=25,
            )
            assert page2["totals"] == payload["totals"]
            assert page2["models"] == payload["models"]
            assert page2["available_months"] == payload["available_months"]
            assert page2["daily"] == payload["daily"]
            assert page2["recent"] != payload["recent"]
            first_day = await load_ai_usage_summary(
                user_id=owner, start_date=date(2026, 10, 1), end_date=date(2026, 10, 1)
            )
            assert first_day["daily"][0]["date"] == "2026-10-01"
            assert first_day["totals"]["total_tokens"] == 13
        with actor_timezone_scope("UTC"):
            first_utc = await load_ai_usage_summary(
                user_id=owner, start_date=date(2026, 10, 1), end_date=date(2026, 10, 1)
            )
            assert first_utc["totals"]["requests"] == 0
            assert first_utc["models"] == []
            assert first_utc["daily"] == []
    finally:
        await conn.close()
