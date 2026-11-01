from __future__ import annotations

import asyncio
import threading

import pandas as pd
import pytest

from vestry.application.services.financial_context import FinancialReadContext
from vestry.market.engine import MarketDataEngine
from vestry.market.evidence import (
    extract_market_evidence,
    extract_market_history_evidence,
)
from tests.support.tool_evidence import materialize_configured_evidence
from vestry.orchestrator.tools.handlers.market import build_market_handlers


def _btc_prices() -> pd.DataFrame:
    return pd.DataFrame(
        {"BTC-USD": [100.0, 90.0, 110.0]},
        index=pd.to_datetime(["2026-07-01", "2026-07-02", "2026-07-03"]),
    )


@pytest.mark.asyncio
async def test_price_history_coalesces_concurrent_requests(monkeypatch) -> None:
    engine = MarketDataEngine()
    provider_calls = 0

    def fake_fetch(_tickers: list[str], _period: str) -> pd.DataFrame:
        nonlocal provider_calls
        provider_calls += 1
        return _btc_prices()

    monkeypatch.setattr(engine, "_fetch_price_history_yfinance", fake_fetch)

    first, second = await asyncio.gather(
        engine.get_price_history(tickers=["BTC-USD"], period="3mo"),
        engine.get_price_history(tickers=["btc-usd"], period="3mo"),
    )

    assert provider_calls == 1
    pd.testing.assert_frame_equal(first, second)


@pytest.mark.asyncio
@pytest.mark.parametrize("first_outcome", ["available", "unavailable", "error"])
async def test_price_history_finishes_after_last_waiter_is_cancelled(
    monkeypatch, first_outcome: str
) -> None:
    engine = MarketDataEngine()
    loop = asyncio.get_running_loop()
    started = asyncio.Event()
    release = threading.Event()
    provider_calls = 0

    def fake_fetch(_tickers: list[str], _period: str) -> pd.DataFrame:
        nonlocal provider_calls
        provider_calls += 1
        if provider_calls == 1:
            loop.call_soon_threadsafe(started.set)
            if not release.wait(timeout=5):
                raise TimeoutError("test did not release provider")
            if first_outcome == "error":
                raise RuntimeError("provider request failed")
            if first_outcome == "unavailable":
                return pd.DataFrame()
        return _btc_prices()

    monkeypatch.setattr(engine, "_fetch_price_history_yfinance", fake_fetch)
    waiter = asyncio.create_task(
        engine.get_price_history(tickers=["BTC-USD"], period="3mo")
    )
    try:
        await asyncio.wait_for(started.wait(), timeout=5)
        provider_task = next(iter(engine._price_history_inflight.values()))
        waiter.cancel()
        with pytest.raises(asyncio.CancelledError):
            await waiter
    finally:
        release.set()
    await asyncio.gather(provider_task, return_exceptions=True)

    # A later query must refresh an expired success or retry a failed retrieval.
    engine._price_history_ttl_seconds = 0

    result = await engine.get_price_history(tickers=["BTC-USD"], period="3mo")

    pd.testing.assert_frame_equal(result, _btc_prices())
    assert provider_calls == 2
    assert not engine._price_history_inflight


@pytest.mark.asyncio
async def test_quote_history_emits_citable_quote_and_trend_evidence(
    monkeypatch,
) -> None:
    engine = MarketDataEngine()
    monkeypatch.setattr(
        engine,
        "_fetch_price_history_yfinance",
        lambda _tickers, _period: _btc_prices(),
    )

    payload = await engine.get_quote_history(tickers=["BTC-USD"], period="3mo")
    evidence = [
        *extract_market_evidence(payload),
        *extract_market_history_evidence(payload),
    ]

    assert payload["market_data"]["BTC-USD"]["price"] == 110.0
    summary = payload["history_summary"]["BTC-USD"]
    assert summary["period_return_percent"] == pytest.approx(10.0)
    assert summary["max_drawdown_percent"] == pytest.approx(-10.0)
    assert {fact.label for fact in evidence} >= {
        "BTC-USD Price",
        "BTC-USD 3mo Period Return",
        "BTC-USD 3mo Maximum Drawdown",
    }


@pytest.mark.asyncio
async def test_quote_history_marks_all_missing_symbols_unavailable(monkeypatch) -> None:
    engine = MarketDataEngine()
    monkeypatch.setattr(
        engine,
        "_fetch_price_history_yfinance",
        lambda _tickers, _period: _btc_prices(),
    )

    payload = await engine.get_quote_history(tickers=["ETH-USD"], period="3mo")

    assert payload["availability"] == "unavailable"
    assert payload["source"] == "unavailable"
    assert payload["market_data"] == {}
    assert payload["source_issues"] == ["quote_provider_missing:ETH-USD"]


@pytest.mark.asyncio
async def test_market_handler_returns_evidence_from_combined_result(
    monkeypatch,
) -> None:
    engine = MarketDataEngine()
    monkeypatch.setattr(
        engine,
        "_fetch_price_history_yfinance",
        lambda _tickers, _period: _btc_prices(),
    )

    class _Repo:
        async def resolved_ledger_id(self) -> str:
            return "ledger-market"

        async def get_reporting_currency(self) -> str:
            return "HKD"

    async def resolve_context(**_kwargs) -> FinancialReadContext:
        return FinancialReadContext(
            ledger_id=await _Repo().resolved_ledger_id(),
            as_of="2026-08-14",
            timezone="UTC",
            reporting_currency=await _Repo().get_reporting_currency(),
        )

    handlers = build_market_handlers(engine, context_resolver=resolve_context)

    output = await handlers["market_quote_history"](
        {"tickers": ["BTC-USD"], "period": "3mo"}
    )
    output = materialize_configured_evidence("market_quote_history", output)

    assert output["evidence"]
    assert output["availability"] == "available"
    assert output["query_scope"]["arguments"] == {
        "tickers": ["BTC-USD"],
        "period": "3mo",
    }
    assert output["summary_text"].startswith("Latest quote")
