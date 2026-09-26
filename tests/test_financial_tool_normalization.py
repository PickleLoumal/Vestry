from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from tests.support.analysis_runtime import (
    CONSTRUCTION_ONLY_ANALYSIS_EXECUTOR,
    CONSTRUCTION_ONLY_WEB_SEARCH_CLIENT,
    construction_only_proposal_service,
)
from vestry.market.models import FxRateSnapshot
from vestry.orchestrator.tool_pool import compile_tool_execution_snapshot
from vestry.orchestrator.tools.registry import create_tool_registry


def _validate_and_materialize(tool, output: dict[str, Any]) -> dict[str, Any]:
    from vestry.orchestrator.tool_evidence_runtime import attach_tool_evidence

    validated = tool.results.validate_output(output)
    assert isinstance(validated, dict)
    materialized = attach_tool_evidence(tool.name, validated, tool.evidence)
    assert tool.results.validate_materialized_output is not None
    return tool.results.validate_materialized_output(materialized)


class _LedgerRepo:
    async def resolved_ledger_id(self) -> str:
        return "ledger-normalized"

    async def get_reporting_currency(self) -> str:
        return "HKD"


@pytest.fixture(autouse=True)
def _use_scoped_market_repository(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "vestry.orchestrator.tools.handlers.financial.LedgerAnalyticsRepository",
        lambda **_kwargs: _LedgerRepo(),
    )


class _MarketDataEngine:
    async def get_macro_indicators(self) -> dict[str, object]:
        return {
            "observations": [
                {
                    "metric_id": "inflation_rate",
                    "value_ratio": 0.025,
                    "unit": "ratio",
                    "entity_id": "country:US",
                    "observation_date": "2026-07-01",
                    "provider": "openbb",
                    "source_key": "cpi_yoy_us",
                },
                {
                    "metric_id": "risk_free_rate",
                    "value_ratio": 0.041,
                    "unit": "ratio",
                    "entity_id": "instrument:US10Y",
                    "observation_date": "2026-08-13",
                    "provider": "openbb",
                    "source_key": "treasury_10y_us",
                },
                {
                    "metric_id": "gdp_growth",
                    "value_ratio": 0.02,
                    "unit": "ratio",
                    "entity_id": "country:US",
                    "observation_date": "2026-04-01",
                    "provider": "openbb",
                    "source_key": "gdp_real_growth_yoy_us",
                },
            ],
            "source": "openbb",
            "retrieved_at": "2026-08-14T09:30:00+00:00",
            "source_issues": [],
        }


class _UnavailableMarketDataEngine:
    async def get_macro_indicators(self) -> dict[str, object]:
        return {
            "observations": [],
            "source": "unavailable",
            "retrieved_at": "2026-08-14T09:30:00+00:00",
            "source_issues": ["macro_provider_unavailable"],
        }


class _FxMarketDataEngine:
    async def get_fx_pair_rate(
        self, base_currency: str, quote_currency: str
    ) -> FxRateSnapshot:
        return FxRateSnapshot(
            base_currency=base_currency,
            quote_currency=quote_currency,
            rate=0.128,
            rate_as_of="2026-08-14",
            availability="available",
            source="yfinance",
            retrieved_at="2026-08-14T09:30:00+00:00",
            source_issues=[],
        )


class _UnavailableQuoteMarketDataEngine:
    async def get_quote_history(
        self,
        *,
        tickers: list[str],
        period: str,
    ) -> dict[str, object]:
        return {
            "requested_tickers": tickers,
            "period": period,
            "market_data": {},
            "history_summary": {},
            "series": {},
            "availability": "unavailable",
            "source": "unavailable",
            "retrieved_at": "2026-08-14T09:30:00+00:00",
            "source_issues": ["quote_provider_unavailable"],
        }


@pytest.mark.asyncio
async def test_fx_rates_use_explicit_pair_and_typed_scope() -> None:
    snapshot = compile_tool_execution_snapshot(
        create_tool_registry(
            proposal_service=construction_only_proposal_service(),
            analysis_workspace_service=CONSTRUCTION_ONLY_ANALYSIS_EXECUTOR,
            web_search_client=CONSTRUCTION_ONLY_WEB_SEARCH_CLIENT,
            market_data_provider=_FxMarketDataEngine(),
            quant_agent=SimpleNamespace(sql_repo=_LedgerRepo()),
        )
    )
    tool = next(item for item in snapshot.tool_defs if item.name == "market_fx_rates")

    assert tool.tool_ref == "market_fx_rates@3"
    assert set(tool.input_schema["required"]) == {"base_currency", "quote_currency"}
    assert tool.results.output_schema is not None
    assert tool.results.validate_output is not None
    assert tool.handler is not None

    output = await tool.handler({"base_currency": "HKD", "quote_currency": "USD"})
    assert "evidence" not in output
    assert "tool_name" not in output
    with pytest.raises(ValueError):
        tool.results.validate_output({**output, "tool_name": "market_fx_rates"})

    validated = _validate_and_materialize(tool, output)
    assert validated["tool_name"] == "market_fx_rates"
    assert tool.results.validate_materialized_output is not None
    with pytest.raises(ValueError, match="market_quote_history"):
        tool.results.validate_materialized_output(
            {**validated, "tool_name": "market_quote_history"}
        )

    assert validated["availability"] == "available"
    assert validated["health"]["status"] == "healthy"
    assert validated["base_currency"] == "HKD"
    assert validated["rate"] == 0.128
    assert validated["quote_currency"] == "USD"
    assert validated["query_scope"]["arguments"] == {
        "base_currency": "HKD",
        "quote_currency": "USD",
    }
    assert (
        validated["scope_fingerprint"] == validated["query_scope"]["scope_fingerprint"]
    )


@pytest.mark.asyncio
async def test_fx_failure_keeps_attempt_evidence_through_registered_tool() -> None:
    from vestry.orchestrator.tool_result_store import project_model_output

    class UnavailableProvider:
        async def get_fx_pair_rate(self, base_currency, quote_currency):
            return FxRateSnapshot(
                base_currency=base_currency,
                quote_currency=quote_currency,
                availability="unavailable",
                source="yfinance",
                retrieved_at="2026-09-20T09:47:48+00:00",
                source_issues=["fx_provider_timeout"],
            )

    snapshot = compile_tool_execution_snapshot(
        create_tool_registry(
            proposal_service=construction_only_proposal_service(),
            analysis_workspace_service=CONSTRUCTION_ONLY_ANALYSIS_EXECUTOR,
            web_search_client=CONSTRUCTION_ONLY_WEB_SEARCH_CLIENT,
            market_data_provider=UnavailableProvider(),
            quant_agent=SimpleNamespace(sql_repo=_LedgerRepo()),
        )
    )
    tool = next(item for item in snapshot.tool_defs if item.name == "market_fx_rates")
    with pytest.raises((ValueError, KeyError)):
        await tool.handler({"base_currency": "CNY"})
    validated = _validate_and_materialize(
        tool, await tool.handler({"base_currency": "CNY", "quote_currency": "HKD"})
    )
    assert validated["availability"] == "unavailable"
    assert validated["rate"] is None
    projected = project_model_output(validated, "evidence_only")
    assert projected["retrieved_at"] == "2026-09-20T09:47:48+00:00"
    assert projected["source_issues"] == ["fx_provider_timeout"]
    assert "currently unavailable" not in projected["summary_text"]
    assert len(projected["evidence"]) == 1
    assert projected["evidence"][0]["metadata"]["source_issues"] == [
        "fx_provider_timeout"
    ]
    assert project_model_output(projected, "evidence_only") == projected


@pytest.mark.asyncio
async def test_quote_provider_unavailable_is_a_typed_read_result() -> None:
    snapshot = compile_tool_execution_snapshot(
        create_tool_registry(
            proposal_service=construction_only_proposal_service(),
            analysis_workspace_service=CONSTRUCTION_ONLY_ANALYSIS_EXECUTOR,
            web_search_client=CONSTRUCTION_ONLY_WEB_SEARCH_CLIENT,
            market_data_provider=_UnavailableQuoteMarketDataEngine(),
            quant_agent=SimpleNamespace(sql_repo=_LedgerRepo()),
        )
    )
    tool = next(
        item for item in snapshot.tool_defs if item.name == "market_quote_history"
    )

    assert tool.tool_ref == "market_quote_history@2"
    assert tool.results.output_schema is not None
    assert tool.results.validate_output is not None
    assert tool.handler is not None

    validated = _validate_and_materialize(
        tool,
        await tool.handler({"tickers": ["aapl"], "period": "3mo"}),
    )

    assert validated["availability"] == "unavailable"
    assert validated["health"]["status"] == "unavailable"
    assert validated["source"] == "unavailable"
    assert validated["market_data"] == {}
    assert validated["query_scope"]["arguments"] == {
        "tickers": ["AAPL"],
        "period": "3mo",
    }


@pytest.mark.asyncio
async def test_macro_indicators_preserve_provider_and_typed_availability(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from datetime import date

    monkeypatch.setattr(
        "vestry.orchestrator.tools.handlers.market.ledger_business_date",
        lambda: date(2026, 8, 14),
    )
    snapshot = compile_tool_execution_snapshot(
        create_tool_registry(
            proposal_service=construction_only_proposal_service(),
            analysis_workspace_service=CONSTRUCTION_ONLY_ANALYSIS_EXECUTOR,
            web_search_client=CONSTRUCTION_ONLY_WEB_SEARCH_CLIENT,
            market_data_provider=_MarketDataEngine(),
            quant_agent=SimpleNamespace(sql_repo=_LedgerRepo()),
        )
    )
    tool = next(
        item for item in snapshot.tool_defs if item.name == "market_macro_indicators"
    )

    assert tool.tool_ref == "market_macro_indicators@2"
    assert tool.results.output_schema is not None
    assert tool.results.validate_output is not None
    assert tool.handler is not None

    output = await tool.handler({"as_of": "2026-08-14"})
    validated = _validate_and_materialize(tool, output)

    assert validated["availability"] == "available"
    assert validated["health"]["status"] == "healthy"
    assert validated["source"] == "openbb"
    assert validated["retrieved_at"] == "2026-08-14T09:30:00+00:00"
    assert validated["source_issues"] == []
    assert [item["metric_id"] for item in validated["observations"]] == [
        "inflation_rate",
        "risk_free_rate",
        "gdp_growth",
    ]
    assert "fx_rates" not in validated
    assert "inflation_rate" not in validated
    assert validated["query_scope"]["as_of"] == "2026-08-14"
    assert validated["evidence"]
    assert all(
        item["metadata"]["provider"] == "openbb"
        for item in validated["evidence"]
        if item["kind"] != "context"
    )
    inflation_evidence = next(
        item
        for item in validated["evidence"]
        if item["label"] == "Inflation Rate (CPI)"
    )
    assert inflation_evidence["quantity"]["temporal_scope"] == "2026-07-01"
    assert inflation_evidence["quantity"]["entity_scope"] == "country:US"


@pytest.mark.asyncio
async def test_macro_provider_failure_is_typed_unavailable_without_fake_rates(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from datetime import date

    monkeypatch.setattr(
        "vestry.orchestrator.tools.handlers.market.ledger_business_date",
        lambda: date(2026, 8, 14),
    )
    snapshot = compile_tool_execution_snapshot(
        create_tool_registry(
            proposal_service=construction_only_proposal_service(),
            analysis_workspace_service=CONSTRUCTION_ONLY_ANALYSIS_EXECUTOR,
            web_search_client=CONSTRUCTION_ONLY_WEB_SEARCH_CLIENT,
            market_data_provider=_UnavailableMarketDataEngine(),
            quant_agent=SimpleNamespace(sql_repo=_LedgerRepo()),
        )
    )
    tool = next(
        item for item in snapshot.tool_defs if item.name == "market_macro_indicators"
    )

    assert tool.handler is not None
    output = await tool.handler({"as_of": "2026-08-14"})
    validated = _validate_and_materialize(tool, output)

    assert validated["availability"] == "unavailable"
    assert validated["health"]["status"] == "unavailable"
    assert validated["source"] == "unavailable"
    assert validated["observations"] == []
    assert [item["label"] for item in validated["evidence"]] == ["Data availability"]


@pytest.mark.asyncio
async def test_macro_indicators_reject_a_historical_scope_the_provider_cannot_serve(
    monkeypatch,
) -> None:
    from datetime import date

    monkeypatch.setattr(
        "vestry.orchestrator.tools.handlers.market.ledger_business_date",
        lambda: date(2026, 8, 14),
    )
    snapshot = compile_tool_execution_snapshot(
        create_tool_registry(
            proposal_service=construction_only_proposal_service(),
            analysis_workspace_service=CONSTRUCTION_ONLY_ANALYSIS_EXECUTOR,
            web_search_client=CONSTRUCTION_ONLY_WEB_SEARCH_CLIENT,
            market_data_provider=_MarketDataEngine(),
            quant_agent=SimpleNamespace(sql_repo=_LedgerRepo()),
        )
    )
    tool = next(
        item for item in snapshot.tool_defs if item.name == "market_macro_indicators"
    )

    assert tool.handler is not None
    with pytest.raises(ValueError, match="only serves the current business date"):
        await tool.handler({"as_of": "2026-08-13"})
