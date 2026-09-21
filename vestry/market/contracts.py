"""Typed producer and materialized contracts for canonical market tools."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal, cast

from pydantic import BaseModel, ConfigDict, Field, model_validator

from vestry.application.services.financial_tool_contract import (
    FinancialHealth,
    FinancialToolQueryScope,
    FinancialToolResultEnvelope,
    FiniteNumber,
    make_financial_query_scope,
)
from vestry.domain.financial_metrics import assert_finite_numbers
from vestry.market.models import FxRateSnapshot, MacroObservation

MarketToolName = Literal[
    "market_fx_rates",
    "market_macro_indicators",
    "market_quote_history",
]


class _StrictMarketModel(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", allow_inf_nan=False)


class MarketToolQueryScope(FinancialToolQueryScope):
    """Canonical ledger and request identity for one market read."""

    tool_name: MarketToolName


class MarketHealth(FinancialHealth):
    status: Literal["healthy", "partial", "unavailable"]


class MarketToolProducerResult(FinancialToolResultEnvelope):
    """Fields authored by a market producer before attribution materialization."""

    availability: Literal["available", "partial", "unavailable"]
    query_scope: MarketToolQueryScope
    health: MarketHealth


def _validate_provider_timestamp(value: str, *, label: str) -> None:
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"{label} must be an ISO timestamp") from exc
    if parsed.tzinfo is None:
        raise ValueError(f"{label} must include a timezone")


class MarketMacroIndicatorsResult(MarketToolProducerResult):
    observations: list[MacroObservation]
    source: Literal["openbb", "unavailable"]
    retrieved_at: str
    source_issues: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_provider_availability(self) -> MarketMacroIndicatorsResult:
        _validate_provider_timestamp(self.retrieved_at, label="macro retrieved_at")
        metric_ids = [observation.metric_id for observation in self.observations]
        if len(metric_ids) != len(set(metric_ids)):
            raise ValueError("macro observations must contain unique metric ids")
        available_count = len(metric_ids)
        if self.source == "unavailable":
            if available_count or not self.source_issues:
                raise ValueError(
                    "an unavailable macro provider requires a reason and cannot "
                    "publish values"
                )
        elif available_count == 3:
            if self.health.status != "healthy":
                raise ValueError("complete macro indicators require healthy status")
        elif available_count:
            if self.health.status != "partial" or not self.source_issues:
                raise ValueError(
                    "incomplete macro indicators require partial health and "
                    "source issues"
                )
        else:
            raise ValueError(
                "a named macro provider must publish at least one indicator"
            )
        return self


class MarketFxRatesResult(FxRateSnapshot, MarketToolProducerResult):
    """The same directional observation under the financial query envelope."""

    @model_validator(mode="after")
    def validate_provider_availability(self) -> MarketFxRatesResult:
        expected = "healthy" if self.rate is not None else "unavailable"
        if self.health.status != expected:
            raise ValueError("FX health must match the requested pair observation")
        return self


class MarketQuote(_StrictMarketModel):
    price: FiniteNumber
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    change_percent: FiniteNumber | None = None
    as_of: str
    source_url: str = Field(min_length=1)

    @model_validator(mode="after")
    def validate_as_of(self) -> MarketQuote:
        date.fromisoformat(self.as_of)
        if float(self.price) <= 0:
            raise ValueError("market quote price must be positive")
        return self


class MarketHistorySummary(_StrictMarketModel):
    period: Literal["1mo", "3mo", "6mo", "1y", "2y", "5y", "10y"]
    start_date: str
    as_of: str
    start_price: FiniteNumber
    end_price: FiniteNumber
    period_return_percent: FiniteNumber | None = None
    period_high: FiniteNumber
    period_low: FiniteNumber
    max_drawdown_percent: FiniteNumber
    observation_count: int = Field(ge=1)
    currency: str = Field(pattern=r"^[A-Z]{3}$")

    @model_validator(mode="after")
    def validate_dates_and_prices(self) -> MarketHistorySummary:
        start = date.fromisoformat(self.start_date)
        end = date.fromisoformat(self.as_of)
        if start > end:
            raise ValueError("market history start_date exceeds as_of")
        if (
            min(
                float(self.start_price),
                float(self.end_price),
                float(self.period_high),
                float(self.period_low),
            )
            <= 0
        ):
            raise ValueError("market history prices must be positive")
        if float(self.period_low) > float(self.period_high):
            raise ValueError("market history low exceeds high")
        return self


class MarketSeriesPoint(_StrictMarketModel):
    date: str
    close: FiniteNumber

    @model_validator(mode="after")
    def validate_point(self) -> MarketSeriesPoint:
        date.fromisoformat(self.date)
        if float(self.close) <= 0:
            raise ValueError("market series close must be positive")
        return self


class MarketQuoteHistoryResult(MarketToolProducerResult):
    requested_tickers: list[str] = Field(min_length=1)
    period: Literal["1mo", "3mo", "6mo", "1y", "2y", "5y", "10y"]
    market_data: dict[str, MarketQuote]
    history_summary: dict[str, MarketHistorySummary]
    series: dict[str, list[MarketSeriesPoint]]
    source: Literal["yfinance", "unavailable"]
    retrieved_at: str
    source_issues: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_provider_availability(self) -> MarketQuoteHistoryResult:
        _validate_provider_timestamp(
            self.retrieved_at,
            label="market quote retrieved_at",
        )
        if len(set(self.requested_tickers)) != len(self.requested_tickers) or any(
            not ticker or ticker != ticker.strip().upper()
            for ticker in self.requested_tickers
        ):
            raise ValueError(
                "requested market tickers must be unique canonical symbols"
            )
        observed = set(self.market_data)
        if observed != set(self.history_summary) or observed != set(self.series):
            raise ValueError("market quote, summary, and series identities differ")
        requested = set(self.requested_tickers)
        if not observed.issubset(requested):
            raise ValueError("market result contains an unrequested ticker")
        for ticker in observed:
            quote = self.market_data[ticker]
            summary = self.history_summary[ticker]
            points = self.series[ticker]
            if (
                quote.currency != summary.currency
                or quote.as_of != summary.as_of
                or summary.period != self.period
                or not points
                or points[0].date != summary.start_date
                or points[-1].date != summary.as_of
            ):
                raise ValueError("market quote and history payloads are inconsistent")

        if self.source == "unavailable":
            if observed or not self.source_issues:
                raise ValueError(
                    "unavailable market result requires a reason and cannot "
                    "publish data"
                )
        elif observed == requested:
            if self.health.status != "healthy":
                raise ValueError(
                    "complete market history requires healthy availability"
                )
        elif not observed or self.health.status != "partial" or not self.source_issues:
            raise ValueError(
                "incomplete market history requires partial health and source issues"
            )
        return self


class MarketFxRatesToolResult(MarketFxRatesResult):
    evidence: list[dict[str, Any]]
    summary: str = Field(min_length=1)
    tool_name: Literal["market_fx_rates"]


class MarketMacroIndicatorsToolResult(MarketMacroIndicatorsResult):
    evidence: list[dict[str, Any]]
    summary: str = Field(min_length=1)
    tool_name: Literal["market_macro_indicators"]


class MarketQuoteHistoryToolResult(MarketQuoteHistoryResult):
    evidence: list[dict[str, Any]]
    summary: str = Field(min_length=1)
    tool_name: Literal["market_quote_history"]


_PRODUCER_MODELS: dict[MarketToolName, type[MarketToolProducerResult]] = {
    "market_fx_rates": MarketFxRatesResult,
    "market_macro_indicators": MarketMacroIndicatorsResult,
    "market_quote_history": MarketQuoteHistoryResult,
}
_MATERIALIZED_MODELS: dict[MarketToolName, type[MarketToolProducerResult]] = {
    "market_fx_rates": MarketFxRatesToolResult,
    "market_macro_indicators": MarketMacroIndicatorsToolResult,
    "market_quote_history": MarketQuoteHistoryToolResult,
}
NORMALIZED_MARKET_TOOL_NAMES = frozenset(_PRODUCER_MODELS)


def _market_tool_name(tool_name: str) -> MarketToolName:
    if tool_name not in NORMALIZED_MARKET_TOOL_NAMES:
        raise ValueError(f"unknown normalized market tool: {tool_name}")
    return cast(MarketToolName, tool_name)


def market_tool_output_schema(tool_name: str) -> dict[str, Any]:
    return _PRODUCER_MODELS[_market_tool_name(tool_name)].model_json_schema()


def market_tool_materialized_output_schema(tool_name: str) -> dict[str, Any]:
    return _MATERIALIZED_MODELS[_market_tool_name(tool_name)].model_json_schema()


def validate_market_tool_result(
    tool_name: str,
    payload: Any,
) -> dict[str, Any]:
    assert_finite_numbers(payload, path="result")
    canonical_name = _market_tool_name(tool_name)
    validated = _PRODUCER_MODELS[canonical_name].model_validate(payload)
    if validated.query_scope.tool_name != canonical_name:
        raise ValueError("market result tool identity mismatch")
    return validated.model_dump(mode="json")


def validate_market_materialized_tool_result(
    tool_name: str,
    payload: Any,
) -> dict[str, Any]:
    assert_finite_numbers(payload, path="result")
    canonical_name = _market_tool_name(tool_name)
    validated = _MATERIALIZED_MODELS[canonical_name].model_validate(payload)
    if (
        validated.query_scope.tool_name != canonical_name
        or validated.tool_name != canonical_name
    ):
        raise ValueError("market materialized result tool identity mismatch")
    return validated.model_dump(mode="json")


def make_market_query_scope(
    *,
    ledger_id: str,
    tool_name: str,
    as_of: str,
    timezone: str,
    reporting_currency: str,
    arguments: dict[str, Any],
) -> dict[str, Any]:
    canonical_name = _market_tool_name(tool_name)
    payload = make_financial_query_scope(
        ledger_id=ledger_id,
        tool_name=canonical_name,
        as_of=as_of,
        timezone=timezone,
        reporting_currency=reporting_currency,
        arguments=arguments,
    )
    return MarketToolQueryScope.model_validate(payload).model_dump(mode="json")


__all__ = [
    "NORMALIZED_MARKET_TOOL_NAMES",
    "MarketToolQueryScope",
    "make_market_query_scope",
    "market_tool_materialized_output_schema",
    "market_tool_output_schema",
    "validate_market_materialized_tool_result",
    "validate_market_tool_result",
]
