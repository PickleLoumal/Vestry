from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pandas as pd
import pytest

from vestry.agents.quant.engine_evidence import (
    extract_market_evidence,
    extract_market_history_evidence,
)
from vestry.agents.quant.engines.market_data import MarketDataEngine
from vestry.orchestrator.tools.evidence import _attach_evidence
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
async def test_market_handler_returns_evidence_from_combined_result(
    monkeypatch,
) -> None:
    engine = MarketDataEngine()
    monkeypatch.setattr(
        engine,
        "_fetch_price_history_yfinance",
        lambda _tickers, _period: _btc_prices(),
    )
    handlers = build_market_handlers(
        SimpleNamespace(market_data_engine=engine),
    )

    output = await handlers["market_quote_history"](
        {"tickers": ["BTC-USD"], "period": "3mo"}
    )
    output = _attach_evidence("market_quote_history", output)

    assert output["evidence"]
    assert output["summary_text"].startswith("Latest quote")
