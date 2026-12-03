"""Regression seams for requested-pair FX and dated failure evidence."""

import asyncio
import threading
from unittest.mock import patch

import pandas as pd
import pytest
import yfinance
from curl_cffi.requests.exceptions import Timeout as CurlTimeout
from pydantic import ValidationError

from vestry.market import engine as engine_module
from vestry.market.engine import MarketDataEngine
from vestry.market.models import DatedFxRate, FxRateSnapshot
from vestry.market.tools import market_fx_rates
from vestry.orchestrator.tool_result_store import project_model_output


@pytest.mark.asyncio
async def test_provider_transport_timeout_retains_specific_reason(monkeypatch):
    class Ticker:
        def __init__(self, _symbol):
            pass

        def history(self, **_kwargs):
            raise CurlTimeout("provider transport timed out")

    monkeypatch.setattr(yfinance, "Ticker", Ticker)
    result = await MarketDataEngine().get_fx_pair_rate("CNY", "HKD")
    assert result.rate is None
    assert result.source_issues == ["fx_provider_timeout"]


@pytest.mark.parametrize(
    "override",
    [
        {"rate": 1.1},
        {"rate_as_of": "2026-09-18"},
        {"source_issues": []},
        {"retrieved_at": "2026-09-20T09:30:00"},
    ],
)
def test_failed_observations_cannot_claim_rates_or_undated_status(override):
    with pytest.raises(ValidationError):
        FxRateSnapshot.model_validate(
            {
                "base_currency": "CNY",
                "quote_currency": "HKD",
                "availability": "unavailable",
                "source": "yfinance",
                "retrieved_at": "2026-09-20T09:30:00+00:00",
                "source_issues": ["fx_provider_timeout"],
                **override,
            }
        )


@pytest.mark.asyncio
async def test_requested_pair_is_not_blocked_by_unrelated_currency():
    seen = []

    class Ticker:
        def __init__(self, symbol):
            seen.append(symbol)
            self.symbol = symbol

        def history(self, **_kwargs):
            assert self.symbol == "CNYHKD=X", "unrequested FX pair was fetched"
            return pd.DataFrame(
                {"Close": [1.100123456789]}, index=pd.to_datetime(["2026-09-18"])
            )

    with patch.object(yfinance, "Ticker", Ticker):
        result = await market_fx_rates(
            MarketDataEngine(), base_currency="CNY", quote_currency="HKD"
        )
    assert seen == ["CNYHKD=X"]
    assert result["rate"] == 1.100123456789
    assert result["rate_as_of"] == "2026-09-18"
    assert result["quote_currency"] == "HKD"
    assert "rates" not in result


@pytest.mark.asyncio
@pytest.mark.parametrize("historical", [False, True])
async def test_provider_lifetime_owns_shared_request(monkeypatch, historical):
    from datetime import date

    started = threading.Event()
    release = threading.Event()
    calls = 0

    class Ticker:
        def __init__(self, _symbol):
            pass

        def history(self, **_kwargs):
            nonlocal calls
            calls += 1
            started.set()
            release.wait(timeout=2)
            return pd.DataFrame({"Close": [1.1]}, index=pd.to_datetime(["2026-09-18"]))

    monkeypatch.setattr(engine_module, "_FX_PROVIDER_TIMEOUT_SECONDS", 0.05)
    monkeypatch.setattr(yfinance, "Ticker", Ticker)
    engine = MarketDataEngine()

    async def query():
        if historical:
            return await engine.get_historical_fx_pair_rates(
                "CNY", "HKD", as_of_dates=(date(2026, 9, 18),)
            )
        return await engine.get_fx_pair_rate("CNY", "HKD")

    first = asyncio.create_task(query())
    second = None
    try:
        assert await asyncio.to_thread(started.wait, 1)
        await asyncio.sleep(0.03)
        assert not first.done(), "Provider still running must not become missing data"
        second = asyncio.create_task(query())
        await asyncio.sleep(0)
        assert calls == 1
    finally:
        release.set()
    values = await asyncio.gather(first, second)
    assert calls == 1
    if historical:
        day = date(2026, 9, 18)
        assert values == [{day: DatedFxRate(day, 1.1)}] * 2
    else:
        assert all(value.rate == 1.1 and not value.source_issues for value in values)


@pytest.mark.asyncio
async def test_cancelling_one_waiter_does_not_cancel_shared_pair_request(monkeypatch):
    engine = MarketDataEngine()
    started = asyncio.Event()
    release = asyncio.Event()
    calls = 0

    async def fetch(base, quote):
        nonlocal calls
        calls += 1
        started.set()
        await release.wait()
        return FxRateSnapshot(
            base_currency=base,
            quote_currency=quote,
            rate=1.1,
            rate_as_of="2026-09-18",
            availability="available",
            source="yfinance",
            retrieved_at="2026-09-20T09:30:00+00:00",
        )

    monkeypatch.setattr(engine, "_get_fx_pair_rate_uncached", fetch)
    first = asyncio.create_task(engine.get_fx_pair_rate("CNY", "HKD"))
    second = asyncio.create_task(engine.get_fx_pair_rate("cny", "hkd"))
    await asyncio.wait_for(started.wait(), timeout=1)
    first.cancel()
    with pytest.raises(asyncio.CancelledError):
        await first
    release.set()
    result = await second
    assert calls == 1
    assert result.rate == 1.1


def test_failure_time_and_reason_survive_model_projection():
    output = {
        "tool_name": "market_fx_rates",
        "summary_text": "This FX retrieval returned no rate.",
        "availability": "unavailable",
        "retrieved_at": "2026-09-20T09:47:48+00:00",
        "source_issues": ["fx_provider_timeout"],
        "evidence": [],
    }
    projected = project_model_output(output, "evidence_only")
    assert projected["retrieved_at"] == output["retrieved_at"]
    assert projected["source_issues"] == ["fx_provider_timeout"]
    # Replaying or re-projecting a result must not refresh its observation time.
    assert project_model_output(projected, "evidence_only") == projected


@pytest.mark.asyncio
@pytest.mark.parametrize("missing", ["empty", "exception"])
async def test_missing_direct_pair_uses_only_its_inverse(monkeypatch, missing):
    from yfinance.exceptions import YFPricesMissingError

    seen = []

    class Ticker:
        def __init__(self, symbol):
            self.symbol = symbol
            seen.append(symbol)

        def history(self, **_kwargs):
            if self.symbol == "CNYHKD=X":
                if missing == "exception":
                    raise YFPricesMissingError(self.symbol, "missing direct pair")
                return pd.DataFrame()
            assert self.symbol == "HKDCNY=X"
            return pd.DataFrame({"Close": [0.8]}, index=pd.to_datetime(["2026-09-18"]))

    monkeypatch.setattr(yfinance, "Ticker", Ticker)
    result = await MarketDataEngine().get_fx_pair_rate("CNY", "HKD")
    assert seen == ["CNYHKD=X", "HKDCNY=X"]
    assert result.rate == 1.25
    assert result.rate_as_of == "2026-09-18"


@pytest.mark.asyncio
async def test_distinct_pairs_are_independent_and_later_quotes_are_refetched(
    monkeypatch,
):
    seen = []

    class Ticker:
        def __init__(self, symbol):
            self.symbol = symbol
            seen.append(symbol)

        def history(self, **_kwargs):
            if self.symbol == "EURHKD=X":
                raise RuntimeError("one pair failed")
            return pd.DataFrame({"Close": [1.1]}, index=pd.to_datetime(["2026-09-18"]))

    monkeypatch.setattr(yfinance, "Ticker", Ticker)
    engine = MarketDataEngine()
    good, bad = await asyncio.gather(
        engine.get_fx_pair_rate("CNY", "HKD"),
        engine.get_fx_pair_rate("EUR", "HKD"),
    )
    assert good.rate == 1.1
    assert bad.rate is None
    assert bad.source_issues == ["fx_provider_error"]
    await engine.get_fx_pair_rate("CNY", "HKD")
    assert seen.count("CNYHKD=X") == 2


@pytest.mark.asyncio
async def test_same_currency_does_not_query_provider(monkeypatch):
    from datetime import date

    def unexpected(*_args, **_kwargs):
        raise AssertionError("same currency has no market dependency")

    monkeypatch.setattr(yfinance, "Ticker", unexpected)
    engine = MarketDataEngine()
    result = await engine.get_fx_pair_rate("hkd", "HKD")
    assert result.rate == 1.0
    assert result.source == "identity"
    day = date(2026, 9, 18)
    historical = await engine.get_historical_fx_pair_rates(
        "hkd", "HKD", as_of_dates=(day,)
    )
    assert historical == {day: DatedFxRate(day, 1.0)}


@pytest.mark.parametrize("invalid_rate", [0, -1, float("nan"), float("inf")])
@pytest.mark.asyncio
async def test_invalid_provider_values_never_become_rates(monkeypatch, invalid_rate):
    class Ticker:
        def __init__(self, _symbol):
            pass

        def history(self, **_kwargs):
            return pd.DataFrame(
                {"Close": [invalid_rate]}, index=pd.to_datetime(["2026-09-18"])
            )

    monkeypatch.setattr(yfinance, "Ticker", Ticker)
    result = await MarketDataEngine().get_fx_pair_rate("CNY", "HKD")
    assert result.rate is None
    assert result.source_issues == ["fx_pair_unavailable"]


def test_unavailable_evidence_retains_original_attempt_timestamp():
    from tests.support.tool_evidence import materialize_configured_evidence

    output = {
        "base_currency": "CNY",
        "quote_currency": "HKD",
        "rate": None,
        "availability": "unavailable",
        "source": "yfinance",
        "retrieved_at": "2026-09-20T09:47:48+00:00",
        "source_issues": ["fx_provider_timeout"],
        "health": {"status": "unavailable"},
    }
    materialized = materialize_configured_evidence("market_fx_rates", output)
    fact = materialized["evidence"][0]
    assert str(fact["captured_at"]).startswith("2026-09-20")
    assert fact["metadata"]["source_issues"] == ["fx_provider_timeout"]
    projected = project_model_output(materialized, "evidence_only")
    assert projected["retrieved_at"] == output["retrieved_at"]
    assert projected["evidence"][0] == fact
