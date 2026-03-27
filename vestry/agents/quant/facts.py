"""
Quant-family fact extraction from normalized tool / report dicts (field paths only).
"""

from __future__ import annotations

import re
from typing import Any

# Cap category rows so the fact catalog stays usable in the UI and LLM context.
_MAX_TOP_EXPENSE_FACTS = 24
_MAX_INCOME_SOURCE_FACTS = 16
_DEFAULT_DEEP_SCAN_WINDOW_MONTHS = 3


def _coerce_float(value: Any) -> float | None:
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    try:
        return float(str(value).replace(",", ""))
    except (TypeError, ValueError):
        return None


def _parse_amount_from_formatted_string(s: str) -> float | None:
    """Parse a numeric amount from strings like '19,594.82 HKD' or 'HKD 32,156'."""
    if not s or not isinstance(s, str):
        return None
    m = re.search(r"([\d]{1,3}(?:,\d{3})*(?:\.\d+)?|\d+(?:\.\d+)?)", s)
    if not m:
        return None
    return _coerce_float(m.group(1).replace(",", ""))


def _display_months_cn(months: float) -> str:
    """Chinese UI: underlined fact chip matches prose like 2.7个月, not only 2.7 months."""
    return f"{months:.1f}个月"


def _display_currency_per_month_cn(base: str, amount: float) -> str:
    """e.g. HKD 32,156/月 — aligns with 平均月收入…元/月 style copy."""
    return f"{base} {amount:,.0f}/月"


def _display_currency_amount(amount: float, currency: str) -> str:
    return f"{amount:,.2f} {currency}"


def _display_percent(value: float) -> str:
    return f"{value:.1f}%"


def _nested_report(payload: dict[str, Any]) -> dict[str, Any] | None:
    report = payload.get("report")
    return report if isinstance(report, dict) else None


def _metrics_payload(payload: dict[str, Any]) -> dict[str, Any] | None:
    metrics = payload.get("metrics")
    if isinstance(metrics, dict):
        return metrics
    report = _nested_report(payload)
    nested_metrics = report.get("metrics") if isinstance(report, dict) else None
    return nested_metrics if isinstance(nested_metrics, dict) else None


def _meta_payload(payload: dict[str, Any]) -> dict[str, Any]:
    meta = payload.get("meta")
    if isinstance(meta, dict):
        return meta
    report = _nested_report(payload)
    nested_meta = report.get("meta") if isinstance(report, dict) else None
    return nested_meta if isinstance(nested_meta, dict) else {}


def _coerce_int(value: Any) -> int | None:
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return None


def _append_income_breakdown_facts(
    rows: list[dict[str, Any]],
    breakdown: dict[str, Any],
    *,
    base_currency_hint: str,
) -> None:
    currency = str(breakdown.get("currency") or base_currency_hint)
    period = str(breakdown.get("period") or "").strip()
    total_income = _coerce_float(breakdown.get("total_income"))

    if total_income is not None:
        rows.append(
            {
                "source": "quant",
                "kind": "metric",
                "label": "Total Income",
                "numeric_value": total_income,
                "display_value": _display_currency_amount(total_income, currency),
                "unit": "currency",
                "currency": currency,
                "fact_scope": "user_financial",
                "field_path": "income_breakdown.total_income",
                "api_endpoint": "ledger_sql/get_income_by_period",
                "group": "income_total",
            }
        )

    sources = breakdown.get("sources") or []
    if not isinstance(sources, list):
        return

    for i, item in enumerate(sources[:_MAX_INCOME_SOURCE_FACTS]):
        if not isinstance(item, dict):
            continue
        src_name = str(
            item.get("name")
            or item.get("source")
            or item.get("label")
            or "Source"
        ).strip()
        amt = _coerce_float(item.get("amount"))
        if amt is None:
            continue

        rows.append(
            {
                "source": "quant",
                "kind": "metric",
                "label": f"Income: {src_name}" if src_name else "Income source",
                "numeric_value": amt,
                "display_value": _display_currency_amount(amt, currency),
                "unit": "currency",
                "currency": currency,
                "fact_scope": "user_financial",
                "field_path": f"income_breakdown.sources.{i}.amount",
                "raw_fields": [src_name] if src_name else [],
                "api_endpoint": "ledger_sql/get_income_by_period",
                "group": "income_source",
            }
        )

        if total_income is not None and total_income > 0:
            share = (amt / total_income) * 100
            rows.append(
                {
                    "source": "calc",
                    "kind": "ratio",
                    "label": f"Income Share: {src_name}" if src_name else "Income Share",
                    "numeric_value": share,
                    "display_value": _display_percent(share),
                    "unit": "percent",
                    "fact_scope": "derived",
                    "field_path": f"income_breakdown.sources.{i}.share_pct",
                    "calculation_method": (
                        f"{src_name} / total income"
                        + (f" ({period})" if period else "")
                    ),
                    "group": "income_share",
                }
            )


def _append_expense_breakdown_facts(
    rows: list[dict[str, Any]],
    breakdown: dict[str, Any],
    *,
    base_currency_hint: str,
) -> None:
    currency = str(breakdown.get("currency") or base_currency_hint)
    period = str(breakdown.get("period") or "").strip()
    total_expense = _coerce_float(breakdown.get("total_expense"))

    if total_expense is not None:
        rows.append(
            {
                "source": "quant",
                "kind": "metric",
                "label": "Total Expense",
                "numeric_value": total_expense,
                "display_value": _display_currency_amount(total_expense, currency),
                "unit": "currency",
                "currency": currency,
                "fact_scope": "user_financial",
                "field_path": "expense_breakdown.total_expense",
                "api_endpoint": "ledger_sql/get_expenses_by_period",
                "group": "expense_total",
            }
        )

    categories = breakdown.get("categories") or []
    if not isinstance(categories, list):
        return

    for i, item in enumerate(categories[:_MAX_TOP_EXPENSE_FACTS]):
        if not isinstance(item, dict):
            continue
        cat_name = str(
            item.get("name")
            or item.get("category")
            or item.get("label")
            or "Category"
        ).strip()
        amt = _coerce_float(item.get("amount"))
        if amt is None:
            continue

        rows.append(
            {
                "source": "quant",
                "kind": "metric",
                "label": f"Expense: {cat_name}" if cat_name else "Expense category",
                "numeric_value": amt,
                "display_value": _display_currency_amount(amt, currency),
                "unit": "currency",
                "currency": currency,
                "fact_scope": "user_financial",
                "field_path": f"expense_breakdown.categories.{i}.amount",
                "raw_fields": [cat_name] if cat_name else [],
                "api_endpoint": "ledger_sql/get_expenses_by_period",
                "group": "expense_category",
            }
        )

        if total_expense is not None and total_expense > 0:
            share = (amt / total_expense) * 100
            rows.append(
                {
                    "source": "calc",
                    "kind": "ratio",
                    "label": f"Expense Share: {cat_name}" if cat_name else "Expense Share",
                    "numeric_value": share,
                    "display_value": _display_percent(share),
                    "unit": "percent",
                    "fact_scope": "derived",
                    "field_path": f"expense_breakdown.categories.{i}.share_pct",
                    "calculation_method": (
                        f"{cat_name} / total expense"
                        + (f" ({period})" if period else "")
                    ),
                    "group": "expense_share",
                }
            )


def extract_quant_facts(payload: dict[str, Any]) -> list[dict[str, Any]]:
    """
    Map quant-shaped payloads (e.g. `QuantReport.model_dump()`) to `FactCollector.add` kwargs.

    v1: market ticks under `market_data` are attributed to the quant family (engine lives in quant).
    v2: monthly cashflow aggregates, category expenses, income sources, financial_structure.
    """
    rows: list[dict[str, Any]] = []
    metrics = _metrics_payload(payload)
    meta = _meta_payload(payload)
    query_type = str(meta.get("query_type") or "").strip().lower()
    cash_flow_window_months = _coerce_int(
        meta.get("cash_flow_months") or meta.get("months") or meta.get("time_window_months")
    )
    income_breakdown = payload.get("income_breakdown")
    expense_breakdown = payload.get("expense_breakdown")
    has_narrow_breakdown = query_type in {"income_breakdown", "expense_breakdown"} or isinstance(
        income_breakdown, dict
    ) or isinstance(expense_breakdown, dict)
    is_cashflow_query = query_type == "cashflow"
    is_balance_query = query_type == "balance"
    skip_runway_metric = has_narrow_breakdown or is_cashflow_query or is_balance_query
    skip_burn_and_average_metrics = has_narrow_breakdown or is_balance_query
    base_currency_hint = "HKD"

    if isinstance(metrics, dict) and not has_narrow_breakdown:
        nw = metrics.get("net_worth")
        if isinstance(nw, dict):
            base = str(nw.get("base_currency") or "HKD")
            base_currency_hint = base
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

            fs = nw.get("financial_structure")
            if isinstance(fs, dict):
                lq = _coerce_float(fs.get("liquidity_coverage_months"))
                if lq is not None:
                    rows.append(
                        {
                            "source": "calc",
                            "kind": "ratio",
                            "label": "Liquidity Coverage",
                            "numeric_value": lq,
                            "display_value": _display_months_cn(lq),
                            "unit": "months",
                            "fact_scope": "derived",
                            "field_path": "metrics.net_worth.financial_structure.liquidity_coverage_months",
                            "calculation_method": "Liquid assets / monthly expenses (from ledger structure)",
                            "group": "liquidity",
                        }
                    )
                dqs = _coerce_float(fs.get("debt_quality_score"))
                if dqs is not None:
                    rows.append(
                        {
                            "source": "calc",
                            "kind": "metric",
                            "label": "Debt Quality Score",
                            "numeric_value": dqs,
                            "display_value": f"{dqs:.0f}/100",
                            "unit": None,
                            "fact_scope": "derived",
                            "field_path": "metrics.net_worth.financial_structure.debt_quality_score",
                            "calculation_method": "Mortgage vs high-interest debt mix (ledger)",
                            "group": "risk",
                        }
                    )

        sr = metrics.get("survival_runway")
        if isinstance(sr, dict) and not skip_runway_metric:
            months = _coerce_float(sr.get("months"))
            if months is not None:
                window = cash_flow_window_months if cash_flow_window_months else _DEFAULT_DEEP_SCAN_WINDOW_MONTHS
                runway_label = f"Runway ({window}-mo)"
                runway_calc_method = f"Liquid assets / avg monthly burn ({window}-mo cash flow)"
                rows.append(
                    {
                        "source": "calc",
                        "kind": "ratio",
                        "label": runway_label,
                        "numeric_value": months,
                        "display_value": _display_months_cn(months),
                        "unit": "months",
                        "fact_scope": "derived",
                        "field_path": "metrics.survival_runway.months",
                        "calculation_method": runway_calc_method,
                    }
                )

        br = metrics.get("burn_rate")
        if isinstance(br, dict) and not skip_burn_and_average_metrics:
            mean = _coerce_float(br.get("mean"))
            if mean is not None:
                rows.append(
                    {
                        "source": "quant",
                        "kind": "metric",
                        "label": "Burn Rate",
                        "numeric_value": mean,
                        "display_value": _display_currency_per_month_cn("HKD", mean),
                        "unit": "currency",
                        "currency": "HKD",
                        "fact_scope": "user_financial",
                        "field_path": "metrics.burn_rate.mean",
                        "raw_fields": ["avg_monthly_expense"],
                        "api_endpoint": "ledger_sql/get_monthly_cashflow",
                    }
                )

        ami = _coerce_float(metrics.get("avg_monthly_income"))
        if ami is not None and not skip_burn_and_average_metrics:
            rows.append(
                {
                    "source": "quant",
                    "kind": "metric",
                    "label": "Avg Monthly Income",
                    "numeric_value": ami,
                    "display_value": _display_currency_per_month_cn(
                        base_currency_hint,
                        ami,
                    ),
                    "unit": "currency",
                    "currency": base_currency_hint,
                    "fact_scope": "user_financial",
                    "field_path": "metrics.avg_monthly_income",
                    "api_endpoint": "ledger_sql/get_monthly_cashflow",
                    "group": "cashflow",
                }
            )
        ame = _coerce_float(metrics.get("avg_monthly_expense"))
        if ame is not None and not skip_burn_and_average_metrics:
            rows.append(
                {
                    "source": "quant",
                    "kind": "metric",
                    "label": "Avg Monthly Expense",
                    "numeric_value": ame,
                    "display_value": _display_currency_per_month_cn(
                        base_currency_hint,
                        ame,
                    ),
                    "unit": "currency",
                    "currency": base_currency_hint,
                    "fact_scope": "user_financial",
                    "field_path": "metrics.avg_monthly_expense",
                    "api_endpoint": "ledger_sql/get_monthly_cashflow",
                    "group": "cashflow",
                }
            )
        amnf = _coerce_float(metrics.get("avg_monthly_net_flow"))
        if amnf is not None and not skip_burn_and_average_metrics:
            rows.append(
                {
                    "source": "quant",
                    "kind": "metric",
                    "label": "Avg Monthly Net Flow",
                    "numeric_value": amnf,
                    "display_value": _display_currency_per_month_cn(
                        base_currency_hint,
                        amnf,
                    ),
                    "unit": "currency",
                    "currency": base_currency_hint,
                    "fact_scope": "user_financial",
                    "field_path": "metrics.avg_monthly_net_flow",
                    "api_endpoint": "ledger_sql/get_monthly_cashflow",
                    "group": "cashflow",
                }
            )
        sav = _coerce_float(metrics.get("savings_rate"))
        if sav is not None:
            rows.append(
                {
                    "source": "calc",
                    "kind": "ratio",
                    "label": "Savings Rate",
                    "numeric_value": sav,
                    "display_value": f"{sav:.1f}%",
                    "unit": "percent",
                    "fact_scope": "derived",
                    "field_path": "metrics.savings_rate",
                    "calculation_method": "avg net flow / avg income (ledger)",
                    "group": "cashflow",
                }
            )

        top_exp = metrics.get("top_expenses") or []
        if isinstance(top_exp, list):
            for i, item in enumerate(top_exp[:_MAX_TOP_EXPENSE_FACTS]):
                cat_name = ""
                amount_str = ""
                if isinstance(item, (list, tuple)) and len(item) >= 2:
                    cat_name = str(item[0]).strip()
                    amount_str = str(item[1])
                elif isinstance(item, dict):
                    cat_name = str(
                        item.get("name")
                        or item.get("category")
                        or item.get("label")
                        or "Category",
                    ).strip()
                    raw_amt = item.get("amount")
                    if raw_amt is not None:
                        amount_str = str(raw_amt)
                    else:
                        amount_str = str(item.get("display", ""))
                else:
                    continue
                amt = _parse_amount_from_formatted_string(amount_str)
                if amt is None:
                    continue
                display = amount_str.strip() if amount_str else f"{base_currency_hint} {amt:,.2f}"
                rows.append(
                    {
                        "source": "quant",
                        "kind": "metric",
                        "label": f"Expense: {cat_name}" if cat_name else "Expense category",
                        "numeric_value": amt,
                        "display_value": display,
                        "unit": "currency",
                        "currency": base_currency_hint,
                        "fact_scope": "user_financial",
                        "field_path": f"metrics.top_expenses.{i}",
                        "raw_fields": [cat_name] if cat_name else [],
                        "api_endpoint": "ledger_sql/get_expenses_by_period",
                        "group": "expense_category",
                    }
                )

        inc_sum = metrics.get("income_summary") or []
        if isinstance(inc_sum, list):
            for i, item in enumerate(inc_sum[:_MAX_INCOME_SOURCE_FACTS]):
                src_name = ""
                amount_str = ""
                if isinstance(item, (list, tuple)) and len(item) >= 2:
                    src_name = str(item[0]).strip()
                    amount_str = str(item[1])
                elif isinstance(item, dict):
                    src_name = str(
                        item.get("name")
                        or item.get("source")
                        or item.get("label")
                        or "Source",
                    ).strip()
                    raw_amt = item.get("amount")
                    if raw_amt is not None:
                        amount_str = str(raw_amt)
                    else:
                        amount_str = str(item.get("display", ""))
                else:
                    continue
                amt = _parse_amount_from_formatted_string(amount_str)
                if amt is None:
                    continue
                display = amount_str.strip() if amount_str else f"{base_currency_hint} {amt:,.2f}"
                rows.append(
                    {
                        "source": "quant",
                        "kind": "metric",
                        "label": f"Income: {src_name}" if src_name else "Income source",
                        "numeric_value": amt,
                        "display_value": display,
                        "unit": "currency",
                        "currency": base_currency_hint,
                        "fact_scope": "user_financial",
                        "field_path": f"metrics.income_summary.{i}",
                        "raw_fields": [src_name] if src_name else [],
                        "api_endpoint": "ledger_sql/get_income_by_period",
                        "group": "income_source",
                    }
                )

    if isinstance(income_breakdown, dict):
        _append_income_breakdown_facts(
            rows,
            income_breakdown,
            base_currency_hint=base_currency_hint,
        )

    if isinstance(expense_breakdown, dict):
        _append_expense_breakdown_facts(
            rows,
            expense_breakdown,
            base_currency_hint=base_currency_hint,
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
                        "display_value": _display_months_cn(months),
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
