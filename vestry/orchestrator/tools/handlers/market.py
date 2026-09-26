"""Handlers for canonical provider-backed market reads."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from pydantic_core import to_jsonable_python

from vestry.ledger.business_date import ledger_business_date
from vestry.market.contracts import (
    make_market_query_scope,
    validate_market_tool_result,
)
from vestry.market.tools import (
    MarketDataProvider,
)
from vestry.market.tools import (
    market_fx_rates as fetch_market_fx_rates,
)
from vestry.market.tools import (
    market_macro_indicators as fetch_market_macro_indicators,
)
from vestry.market.tools import (
    market_quote_history as fetch_market_quote_history,
)
from vestry.orchestrator.tools.handlers.financial import (
    FinancialToolContext,
    resolve_actor_financial_tool_context,
)

MarketContextResolver = Callable[..., Awaitable[FinancialToolContext]]

_MARKET_SUMMARY_TEXT: dict[str, str] = {
    "market_fx_rates": (
        "The requested FX pair observation was retrieved."
    ),
    "market_macro_indicators": "Macroeconomic indicators retrieved.",
    "market_quote_history": (
        "Latest quote and historical trend summary retrieved in one market-data request."
    ),
}

_UNAVAILABLE_SUMMARY_TEXT: dict[str, str] = {
    "market_fx_rates": (
        "This FX retrieval returned no rate; see its retrieval time and source issues."
    ),
    "market_macro_indicators": (
        "Macroeconomic indicators are unavailable from the provider."
    ),
    "market_quote_history": (
        "Market quote and history data are unavailable from the provider."
    ),
}

_MARKET_CLAIM_CONSTRAINTS: dict[str, list[str]] = {
    "market_fx_rates": [
        "The quote date and retrieval time describe this observation, "
        "not a historical settlement rate.",
        "A failed retrieval establishes only that dated attempt. Re-query before "
        "claiming current availability or continuing downtime.",
    ],
    "market_macro_indicators": [
        "Macroeconomic observations do not by themselves establish portfolio impact."
    ],
    "market_quote_history": [
        "Market price history does not establish future performance."
    ],
}


def _contractualize_market_result(
    *,
    tool_name: str,
    arguments: dict[str, Any],
    result: Any,
    context: FinancialToolContext,
) -> dict[str, Any]:
    if not isinstance(result, dict):
        raise TypeError("market producers must return an object")
    canonical_result = to_jsonable_python(
        result,
        temporal_mode="iso8601",
        timedelta_mode="iso8601",
    )
    public_arguments = {
        key: value for key, value in arguments.items() if not str(key).startswith("_")
    }
    canonical_arguments = to_jsonable_python(
        public_arguments,
        temporal_mode="iso8601",
        timedelta_mode="iso8601",
    )
    query_scope = make_market_query_scope(
        ledger_id=context.ledger_id,
        tool_name=tool_name,
        as_of=context.as_of,
        timezone=context.timezone,
        reporting_currency=context.reporting_currency,
        arguments=canonical_arguments,
    )
    health = canonical_result.get("health")
    health_status = (
        str(health.get("status") or "").strip().lower()
        if isinstance(health, dict)
        else ""
    )
    try:
        availability = {
            "healthy": "available",
            "partial": "partial",
            "unavailable": "unavailable",
        }[health_status]
    except KeyError as exc:
        raise ValueError("market result requires typed provider health") from exc

    summary_text = (
        _UNAVAILABLE_SUMMARY_TEXT[tool_name]
        if availability == "unavailable"
        else _MARKET_SUMMARY_TEXT[tool_name]
    )
    if availability == "partial":
        summary_text = f"{summary_text} Some requested market data is missing."

    return validate_market_tool_result(
        tool_name,
        {
            **canonical_result,
            "availability": availability,
            "query_scope": query_scope,
            "scope_fingerprint": query_scope["scope_fingerprint"],
            "summary_text": summary_text,
            "reporting_currency": context.reporting_currency,
            "claim_constraints": _MARKET_CLAIM_CONSTRAINTS[tool_name],
        },
    )


def build_market_handlers(
    market_data_provider: MarketDataProvider,
    *,
    context_resolver: MarketContextResolver | None = None,
) -> dict[str, Any]:
    async def resolve_context(**kwargs: Any) -> FinancialToolContext:
        if context_resolver is not None:
            return await context_resolver(**kwargs)
        return await resolve_actor_financial_tool_context(
            market_data_provider=market_data_provider,
            **kwargs,
        )

    async def market_fx_rates(arguments: dict[str, Any]) -> dict[str, Any]:
        context = await resolve_context(as_of=None)
        effective_arguments = {
            "base_currency": str(arguments["base_currency"]).strip().upper(),
            "quote_currency": str(arguments["quote_currency"]).strip().upper(),
        }
        result = await fetch_market_fx_rates(market_data_provider, **effective_arguments)
        return _contractualize_market_result(
            tool_name="market_fx_rates",
            arguments=effective_arguments,
            result=result,
            context=context,
        )

    async def market_macro_indicators(arguments: dict[str, Any]) -> dict[str, Any]:
        context = await resolve_context(
            as_of=arguments.get("as_of"),
            require_as_of=True,
        )
        if context.as_of != ledger_business_date().isoformat():
            raise ValueError(
                "market_macro_indicators only serves the current business date"
            )
        effective_arguments = {"as_of": context.as_of}
        result = await fetch_market_macro_indicators(
            market_data_provider,
            as_of=context.as_of,
            reporting_currency=context.reporting_currency,
        )
        return _contractualize_market_result(
            tool_name="market_macro_indicators",
            arguments=effective_arguments,
            result=result,
            context=context,
        )

    async def market_quote_history(arguments: dict[str, Any]) -> dict[str, Any]:
        context = await resolve_context(as_of=None)
        result = await fetch_market_quote_history(
            market_data_provider,
            tickers=arguments.get("tickers"),
            period=arguments.get("period") or "3mo",
        )
        effective_arguments = {
            "tickers": result["requested_tickers"],
            "period": result["period"],
        }
        return _contractualize_market_result(
            tool_name="market_quote_history",
            arguments=effective_arguments,
            result=result,
            context=context,
        )

    return {
        "market_fx_rates": market_fx_rates,
        "market_macro_indicators": market_macro_indicators,
        "market_quote_history": market_quote_history,
    }


__all__ = ["build_market_handlers"]
