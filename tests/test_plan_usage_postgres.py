"""Monthly usage agrees across totals, model groups, dates and request pages."""

import os
from datetime import UTC, date, datetime
from uuid import uuid4

import asyncpg
import pytest

from vestry.infrastructure.ai_usage import load_ai_usage_summary
from vestry.ledger.business_date import actor_timezone_scope
from vestry.ledger.db import close_ledger_engine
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
        await close_ledger_engine()


@pytest.mark.asyncio
async def test_request_groups_page_before_details_and_preserve_accounting():
    owner, other = str(uuid4()), str(uuid4())
    conn = await asyncpg.connect(os.environ["VESTRY_TEST_POSTGRES_DSN"])
    at = datetime(2026, 10, 5, 12, tzinfo=UTC)
    rows = []

    def add(
        *,
        user=owner,
        run="run",
        session="session",
        provider="test",
        model="alpha",
        effort="high",
        scenario="chat",
        cost=10,
        created=at,
    ):
        row_id = uuid4()
        rows.append(
            (
                row_id,
                user,
                run,
                session,
                provider,
                model,
                effort,
                scenario,
                cost,
                created,
            )
        )
        return row_id

    grouped_ids = {add(cost=None if i == 0 else 10) for i in range(30)}
    # Every dimension is independent; identical timestamps never imply a batch.
    for changes in (
        {"run": "other"},
        {"session": "other"},
        {"provider": "other"},
        {"model": "beta"},
        {"effort": "low"},
        {"scenario": "session_title"},
    ):
        add(**changes)
    for _ in range(27):
        add(run=None, cost=None)
    for _ in range(2):
        add(run="", cost=0)
    add(user=other)
    add(created=datetime(2026, 9, 30, 15, 59, tzinfo=UTC))
    try:
        await conn.executemany(
            """
            INSERT INTO ai_usage_events
                (id,user_id,run_id,session_id,provider,model,reasoning_effort,scenario,
                 cost_usd_ticks,cost_source,created_at,provider_occurred_at,
                 input_tokens,cached_input_tokens,output_tokens,reasoning_tokens,total_tokens)
            VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,
                    CASE WHEN $9::bigint IS NULL THEN NULL ELSE 'actual' END,
                    $10,$10,80,20,20,5,100)
        """,
            rows,
        )
        with actor_timezone_scope("Asia/Hong_Kong"):
            args = {
                "user_id": owner,
                "start_date": date(2026, 10, 1),
                "end_date": date(2026, 10, 31),
                "page_size": 25,
            }
            first = AiUsageResponse.model_validate(await load_ai_usage_summary(**args))
            second = AiUsageResponse.model_validate(
                await load_ai_usage_summary(**args, page=2)
            )
            assert first.recent_total == second.recent_total == 36
            assert len(first.recent) == 25
            assert len(second.recent) == 11
            assert first.totals.requests == 65
            assert first.totals.total_tokens == 6500
            assert first.totals.cost_usd_ticks == 350
            assert first.totals == second.totals
            groups = first.recent + second.recent
            assert len({g.id for g in groups}) == 36
            assert sum(g.request_count for g in groups) == 65
            assert sum(g.total_tokens for g in groups) == first.totals.total_tokens
            assert (
                sum(g.cost_usd_ticks or 0 for g in groups)
                == first.totals.cost_usd_ticks
            )
            group = next(g for g in groups if g.request_count == 30)
            assert {r.id for r in group.requests} == grouped_ids
            assert group.total_tokens == 3000
            assert group.cost_usd_ticks == 290
            assert group.missing_cost_requests == 1
            assert all(g.request_count == 1 for g in groups if g.id != group.id)
            assert all(g.cost_usd_ticks is None for g in groups if g.run_id is None)
            assert all(g.cost_usd_ticks == 0 for g in groups if g.run_id == "")
            clamped = await load_ai_usage_summary(**args, page=999)
            assert clamped["page"] == 2
            empty = await load_ai_usage_summary(**{**args, "user_id": str(uuid4())})
            assert empty["recent_total"] == 0
            assert empty["recent"] == []
    finally:
        await conn.close()
        await close_ledger_engine()
