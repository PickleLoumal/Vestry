"""
Quant-family fact extraction from normalized tool / report dicts (field paths only).
"""

from __future__ import annotations

from typing import Any


def _coerce_float(value: Any) -> float | None:
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    try:
        return float(str(value).replace(",", ""))
    except (TypeError, ValueError):
        return None


def extract_quant_facts(payload: dict[str, Any]) -> list[dict[str, Any]]:
    """
    Map quant-shaped payloads (e.g. `QuantReport.model_dump()`) to `FactCollector.add` kwargs.

    v1: market ticks under `market_data` are attributed to the quant family (engine lives in quant).
    """
    rows: list[dict[str, Any]] = []
    metrics = payload.get("metrics")

    if isinstance(metrics, dict):
        nw = metrics.get("net_worth")
        if isinstance(nw, dict):
            base = str(nw.get("base_currency") or "HKD")
            nwv = _coerce_float(nw.get("net_worth"))
            if nwv is not None:
                rows.append(
                    {
                        "source": "quant",
                        "kind": "metric",
                        "label": "Net Worth",
                        "numeric_value": nwv,
                        "display_value": f"{base} {nwv:,.0f}",
                        "unit": "currency",
                        "currency": base,
                        "fact_scope": "user_financial",
                        "field_path": "metrics.net_worth.net_worth",
                        "raw_fields": ["total_assets", "total_liabilities"],
                        "api_endpoint": "ledger_sql/get_net_worth",
                    }
                )
            ta = _coerce_float(nw.get("total_assets"))
            if ta is not None:
                rows.append(
                    {
                        "source": "quant",
                        "kind": "metric",
                        "label": "Total Assets",
                        "numeric_value": ta,
                        "display_value": f"{base} {ta:,.0f}",
                        "unit": "currency",
                        "currency": base,
                        "fact_scope": "user_financial",
                        "field_path": "metrics.net_worth.total_assets",
                        "raw_fields": ["total_assets"],
                        "api_endpoint": "ledger_sql/get_net_worth",
                    }
                )
            tl = _coerce_float(nw.get("total_liabilities"))
            if tl is not None:
                rows.append(
                    {
                        "source": "quant",
                        "kind": "metric",
                        "label": "Total Liabilities",
                        "numeric_value": tl,
                        "display_value": f"{base} {tl:,.0f}",
                        "unit": "currency",
                        "currency": base,
                        "fact_scope": "user_financial",
                        "field_path": "metrics.net_worth.total_liabilities",
                        "raw_fields": ["total_liabilities"],
                        "api_endpoint": "ledger_sql/get_net_worth",
                    }
                )

        sr = metrics.get("survival_runway")
        if isinstance(sr, dict):
            months = _coerce_float(sr.get("months"))
            if months is not None:
                rows.append(
                    {
                        "source": "calc",
                        "kind": "ratio",
                        "label": "Runway",
                        "numeric_value": months,
                        "display_value": f"{months:.1f} months",
                        "unit": "months",
                        "fact_scope": "derived",
                        "field_path": "metrics.survival_runway.months",
                        "calculation_method": (
                            "Liquid assets / average monthly burn rate"
                        ),
                    }
                )

        br = metrics.get("burn_rate")
        if isinstance(br, dict):
            mean = _coerce_float(br.get("mean"))
            if mean is not None:
                rows.append(
                    {
                        "source": "quant",
                        "kind": "metric",
                        "label": "Burn Rate",
                        "numeric_value": mean,
                        "display_value": f"HKD {mean:,.0f}/mo",
                        "unit": "currency",
                        "currency": "HKD",
                        "fact_scope": "user_financial",
                        "field_path": "metrics.burn_rate.mean",
                        "raw_fields": ["avg_monthly_expense"],
                        "api_endpoint": "ledger_sql/get_monthly_cashflow",
                    }
                )

    sim = payload.get("simulation")
    if isinstance(sim, dict):
        lap = _coerce_float(sim.get("liquid_assets_pre"))
        if lap is not None:
            rows.append(
                {
                    "source": "quant",
                    "kind": "metric",
                    "label": "Liquid Assets",
                    "numeric_value": lap,
                    "display_value": f"HKD {lap:,.0f}",
                    "unit": "currency",
                    "currency": "HKD",
                    "fact_scope": "user_financial",
                    "field_path": "simulation.liquid_assets_pre",
                    "raw_fields": ["liquid_assets_pre"],
                    "api_endpoint": "quant_simulate_spending",
                }
            )
        rp = sim.get("runway_pre_months")
        if rp != "Inf" and rp is not None and rp != "":
            months = _coerce_float(rp)
            if months is not None and not any(
                r.get("label") == "Runway" for r in rows
            ):
                rows.append(
                    {
                        "source": "calc",
                        "kind": "simulation",
                        "label": "Runway",
                        "numeric_value": months,
                        "display_value": f"{months:.1f} months",
                        "unit": "months",
                        "fact_scope": "derived",
                        "field_path": "simulation.runway_pre_months",
                        "calculation_method": "Cashflow projection",
                    }
                )

    risk = payload.get("risk_assessment")
    if isinstance(risk, dict):
        oc = _coerce_float(risk.get("opportunity_cost_10yr"))
        if oc is not None:
            rows.append(
                {
                    "source": "calc",
                    "kind": "derived",
                    "label": "Opportunity Cost",
                    "numeric_value": oc,
                    "display_value": f"HKD {oc:,.0f}",
                    "fact_scope": "derived",
                    "field_path": "risk_assessment.opportunity_cost_10yr",
                    "calculation_method": (
                        "10-year compound growth at 7% annual return"
                    ),
                }
            )
        cr = _coerce_float(risk.get("concentration_ratio"))
        if cr is not None:
            rows.append(
                {
                    "source": "calc",
                    "kind": "ratio",
                    "label": "Concentration Ratio",
                    "numeric_value": cr,
                    "display_value": f"{cr:.1%}",
                    "unit": "percent",
                    "fact_scope": "derived",
                    "field_path": "risk_assessment.concentration_ratio",
                    "calculation_method": "Single expense / liquid assets",
                }
            )

    market_data = payload.get("market_data") or {}
    if isinstance(market_data, dict):
        for ticker, raw in market_data.items():
            if not isinstance(raw, dict):
                continue
            pvf = _coerce_float(raw.get("price"))
            price_key = "price"
            if pvf is None:
                pvf = _coerce_float(raw.get("current_price"))
                price_key = "current_price"
            if pvf is None:
                continue
            currency = str(raw.get("currency") or "USD")
            src_url = raw.get("source_url")
            if not src_url:
                src_url = f"https://finance.yahoo.com/quote/{ticker}"
            rows.append(
                {
                    "source": "quant",
                    "kind": "price",
                    "label": f"{ticker} Price",
                    "numeric_value": pvf,
                    "display_value": f"{currency} {pvf:,.2f}",
                    "unit": None,
                    "currency": currency,
                    "fact_scope": "external_market",
                    "field_path": f"market_data.{ticker}.{price_key}",
                    "url": str(src_url),
                }
            )

    return rows
