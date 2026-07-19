"""
Engine-specific fact extractors for Cashflow, Risk, Valuation, Scoring, and Market tools.

Each extractor takes a normalized payload dict (from _normalize_output) and returns
a list of fact-kwargs dicts compatible with FactCollector.add().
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


def _fmt_months(m: float) -> str:
    return f"{m:.1f}个月"


def _fmt_runway_months(m: float) -> str:
    return _fmt_months(m)


def _fmt_currency(amount: float, currency: str = "HKD") -> str:
    return f"{currency} {amount:,.2f}"


def _fmt_pct(value: float) -> str:
    return f"{value:.1f}%"


def _fmt_pct_precise(value: float) -> str:
    return f"{value:.2f}%"


# ---------------------------------------------------------------------------
# Balance (used by quant_get_balance exclusively — deep_scan no longer emits these)
# ---------------------------------------------------------------------------

def extract_balance_facts(payload: dict[str, Any]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    bal = payload.get("balance")
    if not isinstance(bal, dict):
        return rows

    currency = str(bal.get("currency") or "HKD")

    nw = _coerce_float(bal.get("net_worth"))
    if nw is not None:
        rows.append({
            "source": "quant", "kind": "metric",
            "label": "Net Worth",
            "numeric_value": nw,
            "display_value": f"{currency} {nw:,.0f}",
            "unit": "currency", "currency": currency,
            "fact_scope": "user_financial",
            "field_path": "balance.net_worth",
            "api_endpoint": "ledger_sql/get_net_worth",
        })

    ta = _coerce_float(bal.get("total_assets"))
    if ta is not None:
        rows.append({
            "source": "quant", "kind": "metric",
            "label": "Total Assets",
            "numeric_value": ta,
            "display_value": f"{currency} {ta:,.0f}",
            "unit": "currency", "currency": currency,
            "fact_scope": "user_financial",
            "field_path": "balance.total_assets",
            "api_endpoint": "ledger_sql/get_net_worth",
        })

    tl = _coerce_float(bal.get("total_liabilities"))
    if tl is not None:
        rows.append({
            "source": "quant", "kind": "metric",
            "label": "Total Liabilities",
            "numeric_value": tl,
            "display_value": f"{currency} {tl:,.0f}",
            "unit": "currency", "currency": currency,
            "fact_scope": "user_financial",
            "field_path": "balance.total_liabilities",
            "api_endpoint": "ledger_sql/get_net_worth",
        })

    la = _coerce_float(bal.get("liquid_assets"))
    if la is not None:
        rows.append({
            "source": "quant", "kind": "metric",
            "label": "Liquid Assets",
            "numeric_value": la,
            "display_value": f"{currency} {la:,.0f}",
            "unit": "currency", "currency": currency,
            "fact_scope": "user_financial",
            "field_path": "balance.liquid_assets",
            "api_endpoint": "ledger_sql/get_net_worth",
        })

    return rows


def extract_deep_scan_balance_facts(payload: dict[str, Any]) -> list[dict[str, Any]]:
    metrics = payload.get("metrics")
    if not isinstance(metrics, dict):
        report = payload.get("report")
        metrics = report.get("metrics") if isinstance(report, dict) else None
    if not isinstance(metrics, dict):
        return []

    nw = metrics.get("net_worth")
    if not isinstance(nw, dict):
        return []

    currency = str(nw.get("reporting_currency") or "HKD")

    structure = nw.get("financial_structure")
    liquid_assets = (
        structure.get("liquid_assets") if isinstance(structure, dict) else None
    )

    specs = [
        ("Net Worth", nw.get("net_worth"), "metrics.net_worth.net_worth"),
        ("Total Assets", nw.get("total_assets"), "metrics.net_worth.total_assets"),
        (
            "Total Liabilities",
            nw.get("total_liabilities"),
            "metrics.net_worth.total_liabilities",
        ),
        (
            "Liquid Assets",
            liquid_assets,
            "metrics.net_worth.financial_structure.liquid_assets",
        ),
    ]

    rows: list[dict[str, Any]] = []
    for label, raw, field_path in specs:
        value = _coerce_float(raw)
        if value is None:
            continue
        rows.append({
            "source": "quant", "kind": "metric",
            "label": label,
            "numeric_value": value,
            "display_value": f"{currency} {value:,.0f}",
            "unit": "currency", "currency": currency,
            "fact_scope": "user_financial",
            "field_path": field_path,
            "api_endpoint": "quant_deep_scan",
        })

    return rows


def extract_account_snapshot_facts(payload: dict[str, Any]) -> list[dict[str, Any]]:
    account = payload.get("account")
    if not isinstance(account, dict):
        return []

    balance = _coerce_float(account.get("current_balance"))
    if balance is None:
        return []

    currency = str(account.get("currency_code") or "HKD")
    name = str(account.get("name") or "Account")
    return [
        {
            "source": "quant",
            "kind": "metric",
            "label": f"{name} balance",
            "numeric_value": balance,
            "display_value": _fmt_currency(balance, currency),
            "unit": "currency",
            "currency": currency,
            "fact_scope": "user_financial",
            "field_path": "account.current_balance",
            "api_endpoint": "ledger_sql/get_account_snapshot",
        }
    ]


# ---------------------------------------------------------------------------
# Market data (used by market_snapshot — source is "scout")
# ---------------------------------------------------------------------------

def extract_market_facts(payload: dict[str, Any]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    market_data = payload.get("market_data")
    if not isinstance(market_data, dict):
        return rows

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
        src_url = raw.get("source_url") or f"https://finance.yahoo.com/quote/{ticker}"
        rows.append({
            "source": "scout", "kind": "price",
            "label": f"{ticker} Price",
            "numeric_value": pvf,
            "display_value": f"{currency} {pvf:,.2f}",
            "unit": "currency",
            "currency": currency,
            "fact_scope": "external_market",
            "field_path": f"market_data.{ticker}.{price_key}",
            "url": str(src_url),
        })

        change = _coerce_float(raw.get("change_percent"))
        if change is not None:
            rows.append({
                "source": "scout", "kind": "ratio",
                "label": f"{ticker} Change %",
                "numeric_value": change,
                "display_value": _fmt_pct_precise(change),
                "unit": "percent",
                "fact_scope": "external_market",
                "field_path": f"market_data.{ticker}.change_percent",
            })

        pe = _coerce_float(raw.get("pe_ratio"))
        if pe is not None:
            rows.append({
                "source": "scout", "kind": "ratio",
                "label": f"{ticker} P/E",
                "numeric_value": pe,
                "display_value": f"{pe:.2f}",
                "unit": "ratio",
                "fact_scope": "external_market",
                "field_path": f"market_data.{ticker}.pe_ratio",
            })

        vol = _coerce_float(raw.get("volatility_30d"))
        if vol is not None:
            rows.append({
                "source": "scout", "kind": "ratio",
                "label": f"{ticker} 30d Vol",
                "numeric_value": vol,
                "display_value": _fmt_pct_precise(vol),
                "unit": "percent",
                "fact_scope": "external_market",
                "field_path": f"market_data.{ticker}.volatility_30d",
            })

    return rows


def extract_market_history_facts(payload: dict[str, Any]) -> list[dict[str, Any]]:
    """Project compact, citable trend facts from quote-history summaries."""

    rows: list[dict[str, Any]] = []
    summaries = payload.get("history_summary")
    if not isinstance(summaries, dict):
        return rows

    metric_specs = (
        ("start_price", "Start Price", "currency"),
        ("end_price", "End Price", "currency"),
        ("period_return_percent", "Period Return", "percent"),
        ("period_high", "Period High", "currency"),
        ("period_low", "Period Low", "currency"),
        ("max_drawdown_percent", "Maximum Drawdown", "percent"),
        ("observation_count", "Observations", "count"),
    )
    for ticker, raw in summaries.items():
        if not isinstance(raw, dict):
            continue
        currency = str(raw.get("currency") or "USD")
        period = str(raw.get("period") or payload.get("period") or "period")
        source_url = f"https://finance.yahoo.com/quote/{ticker}"
        for field, suffix, unit in metric_specs:
            value = _coerce_float(raw.get(field))
            if value is None:
                continue
            if unit == "currency":
                display_value = _fmt_currency(value, currency)
            elif unit == "percent":
                display_value = _fmt_pct_precise(value)
            else:
                display_value = f"{int(value):,}"
            rows.append({
                "source": "scout",
                "kind": "price" if unit == "currency" else "metric",
                "label": f"{ticker} {period} {suffix}",
                "numeric_value": value,
                "display_value": display_value,
                "unit": unit,
                "currency": currency if unit == "currency" else None,
                "fact_scope": "external_market",
                "field_path": f"history_summary.{ticker}.{field}",
                "url": source_url,
            })

        for field, suffix in (("start_date", "Start Date"), ("as_of", "As Of")):
            value = raw.get(field)
            if isinstance(value, str) and value.strip():
                rows.append({
                    "source": "scout",
                    "kind": "context",
                    "label": f"{ticker} {period} {suffix}",
                    "display_value": value.strip(),
                    "fact_scope": "external_market",
                    "field_path": f"history_summary.{ticker}.{field}",
                    "url": source_url,
                })
    return rows


def extract_historical_return_facts(payload: dict[str, Any]) -> list[dict[str, Any]]:
    """Summarize legacy raw return arrays so facts-only output remains useful."""

    rows: list[dict[str, Any]] = []
    raw_returns = payload.get("returns")
    if not isinstance(raw_returns, dict):
        raw_returns = payload
    period = str(payload.get("period") or "period")
    for ticker, raw_values in raw_returns.items():
        if ticker == "period" or not isinstance(raw_values, list):
            continue
        values = [
            value
            for item in raw_values
            if (value := _coerce_float(item)) is not None
        ]
        if not values:
            continue
        compounded = 1.0
        for value in values:
            compounded *= 1.0 + value
        period_return = (compounded - 1.0) * 100.0
        rows.extend((
            {
                "source": "scout",
                "kind": "metric",
                "label": f"{ticker} {period} Return",
                "numeric_value": period_return,
                "display_value": _fmt_pct_precise(period_return),
                "unit": "percent",
                "fact_scope": "external_market",
                "field_path": f"returns.{ticker}",
                "calculation_method": "Compounded provider daily returns.",
                "url": f"https://finance.yahoo.com/quote/{ticker}",
            },
            {
                "source": "scout",
                "kind": "metric",
                "label": f"{ticker} {period} Return Observations",
                "numeric_value": float(len(values)),
                "display_value": f"{len(values):,}",
                "unit": "count",
                "fact_scope": "external_market",
                "field_path": f"returns.{ticker}",
            },
        ))
    return rows


# ---------------------------------------------------------------------------
# Cashflow engines
# ---------------------------------------------------------------------------

def extract_runway_projection_facts(payload: dict[str, Any]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []

    base = _coerce_float(payload.get("base_scenario_months"))
    if base is not None:
        rows.append({
            "source": "calc", "kind": "simulation",
            "label": "Income-Stable Runway",
            "numeric_value": base,
            "display_value": _fmt_runway_months(base),
            "unit": "months", "fact_scope": "derived",
            "field_path": "base_scenario_months",
            "calculation_method": (
                "Cashflower projection using current income and expense assumptions "
                "(base scenario)."
            ),
        })

    bp = _coerce_float(payload.get("bankruptcy_probability"))
    if bp is not None:
        rows.append({
            "source": "calc", "kind": "ratio",
            "label": "Bankruptcy Probability",
            "numeric_value": bp * 100,
            "display_value": _fmt_pct(bp * 100),
            "unit": "percent", "fact_scope": "derived",
            "field_path": "bankruptcy_probability",
            "calculation_method": "Monte Carlo simulation",
        })

    return rows


def extract_life_event_facts(payload: dict[str, Any]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    event_type = str(payload.get("event_type") or "event")

    before = _coerce_float(payload.get("runway_before"))
    if before is not None:
        rows.append({
            "source": "calc", "kind": "simulation",
            "label": f"Income-Stable Runway Before {event_type}",
            "numeric_value": before,
            "display_value": _fmt_months(before),
            "unit": "months", "fact_scope": "derived",
            "field_path": "runway_before",
            "calculation_method": (
                f"Income-stable runway before the {event_type} event."
            ),
        })

    after = _coerce_float(payload.get("runway_after"))
    if after is not None:
        rows.append({
            "source": "calc", "kind": "simulation",
            "label": f"Income-Stable Runway After {event_type}",
            "numeric_value": after,
            "display_value": _fmt_months(after),
            "unit": "months", "fact_scope": "derived",
            "field_path": "runway_after",
            "calculation_method": (
                f"Income-stable runway after the {event_type} event."
            ),
        })

    impact = _coerce_float(payload.get("impact_months"))
    if impact is not None:
        rows.append({
            "source": "calc", "kind": "derived",
            "label": "Income-Stable Runway Impact",
            "numeric_value": impact,
            "display_value": _fmt_months(abs(impact)),
            "unit": "months", "fact_scope": "derived",
            "field_path": "impact_months",
            "calculation_method": (
                f"income_stable_runway_after - income_stable_runway_before "
                f"({event_type})"
            ),
        })

    monthly = _coerce_float(payload.get("monthly_impact"))
    if monthly is not None and monthly != 0:
        rows.append({
            "source": "calc", "kind": "derived",
            "label": "Monthly Cash Impact",
            "numeric_value": monthly,
            "display_value": f"HKD {monthly:,.0f}/月",
            "unit": "currency", "currency": "HKD",
            "fact_scope": "derived",
            "field_path": "monthly_impact",
        })

    return rows


def extract_bankruptcy_prob_facts(payload: dict[str, Any]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []

    bp = _coerce_float(payload.get("bankruptcy_probability"))
    if bp is not None:
        display = _fmt_pct(bp * 100) if bp <= 1.0 else _fmt_pct(bp)
        rows.append({
            "source": "calc", "kind": "simulation",
            "label": "Bankruptcy Probability",
            "numeric_value": bp * 100 if bp <= 1.0 else bp,
            "display_value": display,
            "unit": "percent", "fact_scope": "derived",
            "field_path": "bankruptcy_probability",
            "calculation_method": f"Monte Carlo ({payload.get('num_simulations', 10000)} sims)",
        })

    median = _coerce_float(payload.get("median_final_assets"))
    if median is not None:
        rows.append({
            "source": "calc", "kind": "simulation",
            "label": "Median Final Assets",
            "numeric_value": median,
            "display_value": _fmt_currency(median),
            "unit": "currency", "currency": "HKD",
            "fact_scope": "derived",
            "field_path": "median_final_assets",
            "calculation_method": "Monte Carlo median outcome",
        })

    p5 = _coerce_float(payload.get("percentile_5"))
    if p5 is not None:
        rows.append({
            "source": "calc", "kind": "simulation",
            "label": "5th Percentile Assets",
            "numeric_value": p5,
            "display_value": _fmt_currency(p5),
            "unit": "currency", "currency": "HKD",
            "fact_scope": "derived",
            "field_path": "percentile_5",
            "calculation_method": "Monte Carlo P5 (worst case)",
        })

    p95 = _coerce_float(payload.get("percentile_95"))
    if p95 is not None:
        rows.append({
            "source": "calc", "kind": "simulation",
            "label": "95th Percentile Assets",
            "numeric_value": p95,
            "display_value": _fmt_currency(p95),
            "unit": "currency", "currency": "HKD",
            "fact_scope": "derived",
            "field_path": "percentile_95",
            "calculation_method": "Monte Carlo P95 (best case)",
        })

    return rows


# ---------------------------------------------------------------------------
# Risk / Portfolio engines
# ---------------------------------------------------------------------------

def extract_portfolio_risk_facts(payload: dict[str, Any]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []

    cvar = _coerce_float(payload.get("cvar_95"))
    if cvar is not None:
        rows.append({
            "source": "calc", "kind": "ratio",
            "label": "CVaR 95%",
            "numeric_value": cvar * 100,
            "display_value": _fmt_pct_precise(cvar * 100),
            "unit": "percent", "fact_scope": "derived",
            "field_path": "cvar_95",
            "calculation_method": "Riskfolio-Lib CVaR",
        })

    var = _coerce_float(payload.get("var_95"))
    if var is not None:
        rows.append({
            "source": "calc", "kind": "ratio",
            "label": "VaR 95%",
            "numeric_value": var * 100,
            "display_value": _fmt_pct_precise(var * 100),
            "unit": "percent", "fact_scope": "derived",
            "field_path": "var_95",
            "calculation_method": "Riskfolio-Lib VaR",
        })

    mdd = _coerce_float(payload.get("max_drawdown"))
    if mdd is not None:
        rows.append({
            "source": "calc", "kind": "ratio",
            "label": "Max Drawdown",
            "numeric_value": mdd * 100,
            "display_value": _fmt_pct_precise(mdd * 100),
            "unit": "percent", "fact_scope": "derived",
            "field_path": "max_drawdown",
        })

    vol = _coerce_float(payload.get("volatility"))
    if vol is not None:
        rows.append({
            "source": "calc", "kind": "ratio",
            "label": "Portfolio Volatility",
            "numeric_value": vol * 100,
            "display_value": _fmt_pct_precise(vol * 100),
            "unit": "percent", "fact_scope": "derived",
            "field_path": "volatility",
        })

    sharpe = _coerce_float(payload.get("sharpe_ratio"))
    if sharpe is not None:
        rows.append({
            "source": "calc", "kind": "ratio",
            "label": "Sharpe Ratio",
            "numeric_value": sharpe,
            "display_value": f"{sharpe:.2f}",
            "unit": "ratio",
            "fact_scope": "derived",
            "field_path": "sharpe_ratio",
        })

    return rows


def extract_allocation_facts(payload: dict[str, Any]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    method = str(payload.get("optimization_method") or "optimization")

    er = _coerce_float(payload.get("expected_return"))
    if er is not None:
        rows.append({
            "source": "calc", "kind": "ratio",
            "label": "Expected Return",
            "numeric_value": er * 100,
            "display_value": _fmt_pct_precise(er * 100),
            "unit": "percent", "fact_scope": "derived",
            "field_path": "expected_return",
            "calculation_method": method,
        })

    eri = _coerce_float(payload.get("expected_risk"))
    if eri is not None:
        rows.append({
            "source": "calc", "kind": "ratio",
            "label": "Expected Risk",
            "numeric_value": eri * 100,
            "display_value": _fmt_pct_precise(eri * 100),
            "unit": "percent", "fact_scope": "derived",
            "field_path": "expected_risk",
            "calculation_method": method,
        })

    recommended = payload.get("recommended_allocation")
    if isinstance(recommended, dict):
        for ticker, weight in recommended.items():
            w = _coerce_float(weight)
            if w is None:
                continue
            rows.append({
                "source": "calc", "kind": "ratio",
                "label": f"Allocation: {ticker}",
                "numeric_value": w * 100,
                "display_value": _fmt_pct(w * 100),
                "unit": "percent", "fact_scope": "derived",
                "field_path": f"recommended_allocation.{ticker}",
                "calculation_method": method,
                "group": "allocation",
            })

    return rows


def extract_stress_test_facts(payload: dict[str, Any]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    scenario = str(payload.get("scenario") or "stress")

    pr = _coerce_float(payload.get("portfolio_return"))
    if pr is not None:
        rows.append({
            "source": "calc", "kind": "simulation",
            "label": f"Portfolio Return ({scenario})",
            "numeric_value": pr * 100,
            "display_value": _fmt_pct_precise(pr * 100),
            "unit": "percent", "fact_scope": "derived",
            "field_path": "portfolio_return",
            "calculation_method": f"Historical stress test: {scenario}",
        })

    mdd = _coerce_float(payload.get("max_drawdown"))
    if mdd is not None:
        rows.append({
            "source": "calc", "kind": "simulation",
            "label": f"Max Drawdown ({scenario})",
            "numeric_value": mdd * 100,
            "display_value": _fmt_pct_precise(mdd * 100),
            "unit": "percent", "fact_scope": "derived",
            "field_path": "max_drawdown",
        })

    worst = _coerce_float(payload.get("worst_month_return"))
    if worst is not None:
        rows.append({
            "source": "calc", "kind": "simulation",
            "label": f"Worst Month ({scenario})",
            "numeric_value": worst * 100,
            "display_value": _fmt_pct_precise(worst * 100),
            "unit": "percent", "fact_scope": "derived",
            "field_path": "worst_month_return",
        })

    rec = _coerce_float(payload.get("recovery_months"))
    if rec is not None:
        rows.append({
            "source": "calc", "kind": "simulation",
            "label": f"Recovery Time ({scenario})",
            "numeric_value": rec,
            "display_value": _fmt_months(rec),
            "unit": "months", "fact_scope": "derived",
            "field_path": "recovery_months",
        })

    return rows


def extract_drawdown_facts(payload: dict[str, Any]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    scenario = str(payload.get("scenario_id") or payload.get("scenario") or "drawdown")

    loss_pct = _coerce_float(payload.get("peak_to_trough_loss_pct"))
    if loss_pct is not None:
        rows.append({
            "source": "calc", "kind": "simulation",
            "label": f"Peak-to-Trough Loss ({scenario})",
            "numeric_value": loss_pct * 100 if abs(loss_pct) < 1 else loss_pct,
            "display_value": _fmt_pct_precise(loss_pct * 100 if abs(loss_pct) < 1 else loss_pct),
            "unit": "percent", "fact_scope": "derived",
            "field_path": "peak_to_trough_loss_pct",
        })

    loss_amt = _coerce_float(payload.get("peak_to_trough_loss_amount"))
    if loss_amt is not None:
        rows.append({
            "source": "calc", "kind": "simulation",
            "label": f"Estimated Loss Amount ({scenario})",
            "numeric_value": loss_amt,
            "display_value": _fmt_currency(loss_amt),
            "unit": "currency", "currency": "HKD",
            "fact_scope": "derived",
            "field_path": "peak_to_trough_loss_amount",
        })

    mdd = _coerce_float(payload.get("max_drawdown"))
    if mdd is not None:
        rows.append({
            "source": "calc", "kind": "ratio",
            "label": f"Max Drawdown ({scenario})",
            "numeric_value": mdd * 100 if abs(mdd) < 1 else mdd,
            "display_value": _fmt_pct_precise(mdd * 100 if abs(mdd) < 1 else mdd),
            "unit": "percent", "fact_scope": "derived",
            "field_path": "max_drawdown",
        })

    worst_month = _coerce_float(payload.get("worst_month_return_pct"))
    if worst_month is not None:
        rows.append({
            "source": "calc", "kind": "simulation",
            "label": f"Worst Month ({scenario})",
            "numeric_value": worst_month * 100 if abs(worst_month) < 1 else worst_month,
            "display_value": _fmt_pct_precise(worst_month * 100 if abs(worst_month) < 1 else worst_month),
            "unit": "percent", "fact_scope": "derived",
            "field_path": "worst_month_return_pct",
        })

    recovery = _coerce_float(payload.get("months_to_recover"))
    if recovery is not None:
        rows.append({
            "source": "calc", "kind": "simulation",
            "label": f"Recovery Time ({scenario})",
            "numeric_value": recovery,
            "display_value": _fmt_months(recovery),
            "unit": "months", "fact_scope": "derived",
            "field_path": "months_to_recover",
        })

    vol = _coerce_float(payload.get("volatility_annualized"))
    if vol is not None:
        rows.append({
            "source": "calc", "kind": "ratio",
            "label": "Annualized Volatility",
            "numeric_value": vol * 100 if abs(vol) < 1 else vol,
            "display_value": _fmt_pct_precise(vol * 100 if abs(vol) < 1 else vol),
            "unit": "percent", "fact_scope": "derived",
            "field_path": "volatility_annualized",
        })

    return rows


# ---------------------------------------------------------------------------
# Valuation engines
# ---------------------------------------------------------------------------

def extract_debt_score_facts(payload: dict[str, Any]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []

    mp = _coerce_float(payload.get("monthly_mortgage_payment"))
    if mp is not None:
        rows.append({
            "source": "calc", "kind": "metric",
            "label": "Monthly Mortgage Payment",
            "numeric_value": mp,
            "display_value": _fmt_currency(mp),
            "unit": "currency", "currency": "HKD", "fact_scope": "derived",
            "field_path": "monthly_mortgage_payment",
            "calculation_method": "Amortization schedule",
        })

    tds = _coerce_float(payload.get("total_debt_service"))
    if tds is not None:
        rows.append({
            "source": "calc", "kind": "metric",
            "label": "Total Debt Service",
            "numeric_value": tds,
            "display_value": _fmt_currency(tds) + "/月",
            "unit": "currency", "currency": "HKD", "fact_scope": "derived",
            "field_path": "total_debt_service",
        })

    dscr = _coerce_float(payload.get("dscr"))
    if dscr is not None:
        rows.append({
            "source": "calc", "kind": "ratio",
            "label": "DSCR",
            "numeric_value": dscr,
            "display_value": f"{dscr:.2f}x",
            "unit": "ratio",
            "fact_scope": "derived",
            "field_path": "dscr",
            "calculation_method": "Income / Total debt service",
        })

    qs = _coerce_float(payload.get("quality_score"))
    if qs is not None:
        rows.append({
            "source": "calc", "kind": "metric",
            "label": "Debt Quality Score",
            "numeric_value": qs,
            "display_value": f"{qs:.0f}/100",
            "unit": "score",
            "fact_scope": "derived",
            "field_path": "quality_score",
            "calculation_method": "Composite debt quality assessment",
        })

    return rows


def extract_prepay_vs_invest_facts(payload: dict[str, Any]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []

    prepay_npv = _coerce_float(payload.get("prepay_npv"))
    if prepay_npv is not None:
        rows.append({
            "source": "calc", "kind": "derived",
            "label": "Prepay NPV",
            "numeric_value": prepay_npv,
            "display_value": _fmt_currency(prepay_npv),
            "unit": "currency", "currency": "HKD",
            "fact_scope": "derived",
            "field_path": "prepay_npv",
            "calculation_method": "NPV of mortgage interest savings",
        })

    invest_npv = _coerce_float(payload.get("invest_npv"))
    if invest_npv is not None:
        rows.append({
            "source": "calc", "kind": "derived",
            "label": "Invest NPV",
            "numeric_value": invest_npv,
            "display_value": _fmt_currency(invest_npv),
            "unit": "currency", "currency": "HKD",
            "fact_scope": "derived",
            "field_path": "invest_npv",
            "calculation_method": "NPV of investment returns",
        })

    diff = _coerce_float(payload.get("difference"))
    if diff is not None:
        rows.append({
            "source": "calc", "kind": "derived",
            "label": "Net Benefit (Invest − Prepay)",
            "numeric_value": diff,
            "display_value": _fmt_currency(diff),
            "unit": "currency", "currency": "HKD",
            "fact_scope": "derived",
            "field_path": "difference",
        })

    inv_final = _coerce_float(payload.get("investment_final_value"))
    if inv_final is not None:
        rows.append({
            "source": "calc", "kind": "simulation",
            "label": "Investment Final Value",
            "numeric_value": inv_final,
            "display_value": _fmt_currency(inv_final),
            "unit": "currency", "currency": "HKD",
            "fact_scope": "derived",
            "field_path": "investment_final_value",
        })

    return rows


# ---------------------------------------------------------------------------
# Market / Macro
# ---------------------------------------------------------------------------

def extract_macro_facts(payload: dict[str, Any]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []

    inflation = _coerce_float(payload.get("inflation_rate"))
    if inflation is not None:
        rows.append({
            "source": "scout", "kind": "metric",
            "label": "Inflation Rate (CPI)",
            "numeric_value": inflation,
            "display_value": _fmt_pct_precise(inflation) if inflation > 1 else _fmt_pct_precise(inflation * 100),
            "unit": "percent", "fact_scope": "external_market",
            "field_path": "inflation_rate",
        })

    rfr = _coerce_float(payload.get("risk_free_rate"))
    if rfr is not None:
        rows.append({
            "source": "scout", "kind": "metric",
            "label": "Risk-Free Rate (10Y Treasury)",
            "numeric_value": rfr,
            "display_value": _fmt_pct_precise(rfr) if rfr > 1 else _fmt_pct_precise(rfr * 100),
            "unit": "percent", "fact_scope": "external_market",
            "field_path": "risk_free_rate",
        })

    gdp = _coerce_float(payload.get("gdp_growth"))
    if gdp is not None:
        rows.append({
            "source": "scout", "kind": "metric",
            "label": "GDP Growth",
            "numeric_value": gdp,
            "display_value": _fmt_pct_precise(gdp) if abs(gdp) > 1 else _fmt_pct_precise(gdp * 100),
            "unit": "percent", "fact_scope": "external_market",
            "field_path": "gdp_growth",
        })

    fx_rates = payload.get("fx_rates")
    if isinstance(fx_rates, dict):
        for pair, rate_val in fx_rates.items():
            r = _coerce_float(rate_val)
            if r is None:
                continue
            rows.append({
                "source": "scout", "kind": "price",
                "label": f"FX {pair}",
                "numeric_value": r,
                "display_value": f"{r:.6f}",
                "unit": "rate",
                "fact_scope": "external_market",
                "field_path": f"fx_rates.{pair}",
                "group": "fx_rates",
            })

    return rows


def extract_fx_rate_facts(payload: dict[str, Any]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    base = str(payload.get("base_currency") or "HKD")
    rates = payload.get("rates")
    if not isinstance(rates, dict):
        return rows

    for pair, rate_val in rates.items():
        r = _coerce_float(rate_val)
        if r is None:
            continue
        rows.append({
            "source": "scout", "kind": "price",
            "label": f"FX {pair}",
            "numeric_value": r,
            "display_value": f"{r:.6f}",
            "unit": "rate",
            "fact_scope": "external_market",
            "field_path": f"rates.{pair}",
            "group": "fx_rates",
        })

    return rows


# ---------------------------------------------------------------------------
# Scoring
# ---------------------------------------------------------------------------

def extract_burn_stats_facts(payload: dict[str, Any]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []

    mean = _coerce_float(payload.get("mean"))
    if mean is not None:
        rows.append({
            "source": "quant", "kind": "metric",
            "label": "Mean Burn Rate",
            "numeric_value": mean,
            "display_value": f"HKD {mean:,.0f}/月",
            "unit": "currency", "currency": "HKD",
            "fact_scope": "user_financial",
            "field_path": "mean",
            "calculation_method": "Mean of monthly net outflow",
        })

    median = _coerce_float(payload.get("median"))
    if median is not None:
        rows.append({
            "source": "quant", "kind": "metric",
            "label": "Median Burn Rate",
            "numeric_value": median,
            "display_value": f"HKD {median:,.0f}/月",
            "unit": "currency", "currency": "HKD",
            "fact_scope": "user_financial",
            "field_path": "median",
        })

    std = _coerce_float(payload.get("std"))
    if std is not None:
        rows.append({
            "source": "calc", "kind": "ratio",
            "label": "Burn Volatility (StdDev)",
            "numeric_value": std,
            "display_value": f"HKD {std:,.0f}",
            "unit": "currency", "currency": "HKD",
            "fact_scope": "derived",
            "field_path": "std",
        })

    return rows


def extract_anomaly_facts(payload: dict[str, Any]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    anomalies = payload.get("anomalies")
    if not isinstance(anomalies, list):
        return rows

    rows.append({
        "source": "calc", "kind": "metric",
        "label": "Anomalies Detected",
        "numeric_value": float(len(anomalies)),
        "display_value": str(len(anomalies)),
        "unit": "count",
        "fact_scope": "derived",
        "field_path": "anomalies.count",
        "calculation_method": "Z-score anomaly detection",
    })

    for i, item in enumerate(anomalies[:10]):
        if not isinstance(item, dict):
            continue
        lbl = str(item.get("label") or f"Anomaly {i+1}")
        val = _coerce_float(item.get("value"))
        zscore = _coerce_float(item.get("zscore"))
        if val is None:
            continue
        rows.append({
            "source": "calc", "kind": "derived",
            "label": f"Anomaly: {lbl}",
            "numeric_value": val,
            "display_value": f"{val:,.2f} (z={zscore:.1f})" if zscore else f"{val:,.2f}",
            "fact_scope": "derived",
            "field_path": f"anomalies.{i}",
        })

    return rows


def extract_formula_facts(payload: dict[str, Any]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    results = payload.get("results")
    if not isinstance(results, list):
        return rows

    for i, entry in enumerate(results):
        if not isinstance(entry, dict):
            continue
        if not entry.get("ok"):
            continue
        computed = _coerce_float(entry.get("computed"))
        if computed is None:
            continue
        label = str(entry.get("label") or entry.get("formula") or f"Formula {i+1}")
        rows.append({
            "source": "calc", "kind": "derived",
            "label": label,
            "numeric_value": computed,
            "display_value": f"{computed:,.4f}",
            "fact_scope": "derived",
            "field_path": f"results.{i}.computed",
            "calculation_method": str(entry.get("formula") or ""),
        })

    return rows


# no-fact extractors for tools that return non-numeric or structural data

def extract_no_facts(_payload: dict[str, Any]) -> list[dict[str, Any]]:
    return []


__all__ = [
    "extract_allocation_facts",
    "extract_anomaly_facts",
    "extract_balance_facts",
    "extract_bankruptcy_prob_facts",
    "extract_burn_stats_facts",
    "extract_debt_score_facts",
    "extract_deep_scan_balance_facts",
    "extract_drawdown_facts",
    "extract_formula_facts",
    "extract_fx_rate_facts",
    "extract_historical_return_facts",
    "extract_life_event_facts",
    "extract_macro_facts",
    "extract_market_facts",
    "extract_market_history_facts",
    "extract_no_facts",
    "extract_portfolio_risk_facts",
    "extract_prepay_vs_invest_facts",
    "extract_runway_projection_facts",
    "extract_stress_test_facts",
]
