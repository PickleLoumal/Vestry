"""
Engine-specific evidence extractors for Cashflow, Risk, Valuation, Scoring,
and Market tools.

Each extractor takes a normalized payload dict and returns structured value
candidates consumed by the attribution evidence adapter.
"""

from __future__ import annotations

import ast
from decimal import Decimal, InvalidOperation
from typing import Any

from vestry.agents.quant.evidence_contract import (
    materialize_quant_observations as _materialize_observations,
)
from vestry.attribution.contracts import CanonicalLiteral, LiteralSemanticKey
from vestry.attribution.scope import canonical_scope_payload
from vestry.attribution.tool_evidence import (
    EvidenceObservation,
)


def _coerce_decimal(value: Any) -> Decimal | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        result = (
            value
            if isinstance(value, Decimal)
            else Decimal(str(value).replace(",", ""))
        )
    except (InvalidOperation, TypeError, ValueError):
        return None
    return result if result.is_finite() else None


def _fmt_months(m: Decimal) -> str:
    return f"{m:.1f}个月"


def _fmt_runway_months(m: Decimal) -> str:
    return _fmt_months(m)


def _fmt_currency(amount: Decimal, currency: str) -> str:
    return f"{currency} {amount:,.2f}"


def _payload_currency(payload: dict[str, Any]) -> str:
    return (
        str(
            payload.get("reporting_currency")
            or payload.get("currency")
            or payload.get("base_currency")
            or ""
        )
        .strip()
        .upper()
    )


def _fmt_pct(value: Decimal) -> str:
    return f"{value:.1f}%"


def _fmt_pct_precise(value: Decimal) -> str:
    return f"{value:.2f}%"


def _formula_input_names(expression: str) -> tuple[str, ...]:
    try:
        parsed = ast.parse(expression, mode="eval")
    except SyntaxError:
        return ()
    return tuple(
        sorted({node.id for node in ast.walk(parsed) if isinstance(node, ast.Name)})
    )


# ---------------------------------------------------------------------------
# Balance (used by quant_get_balance exclusively — deep_scan no longer emits these)
# ---------------------------------------------------------------------------


def extract_balance_evidence(payload: dict[str, Any]) -> list[EvidenceObservation]:
    rows: list[dict[str, Any]] = []
    bal = payload.get("balance")
    if not isinstance(bal, dict):
        return _materialize_observations(rows)

    currency = str(bal.get("currency") or _payload_currency(payload))

    nw = _coerce_decimal(bal.get("net_worth"))
    if nw is not None:
        rows.append(
            {
                "source": "quant",
                "kind": "metric",
                "label": "Net Worth",
                "numeric_value": nw,
                "display_value": _fmt_currency(nw, currency),
                "unit": "currency",
                "currency": currency,
                "scope": "user_financial",
                "locator": "balance.net_worth",
                "api_endpoint": "ledger_sql/get_net_worth",
                "group": "balance",
                "metadata": {"metric_type": "net_worth"},
            }
        )

    ta = _coerce_decimal(bal.get("total_assets"))
    if ta is not None:
        rows.append(
            {
                "source": "quant",
                "kind": "metric",
                "label": "Total Assets",
                "numeric_value": ta,
                "display_value": _fmt_currency(ta, currency),
                "unit": "currency",
                "currency": currency,
                "scope": "user_financial",
                "locator": "balance.total_assets",
                "api_endpoint": "ledger_sql/get_net_worth",
                "group": "balance",
                "metadata": {"metric_type": "total_assets"},
            }
        )

    tl = _coerce_decimal(bal.get("total_liabilities"))
    if tl is not None:
        rows.append(
            {
                "source": "quant",
                "kind": "metric",
                "label": "Total Liabilities",
                "numeric_value": tl,
                "display_value": _fmt_currency(tl, currency),
                "unit": "currency",
                "currency": currency,
                "scope": "user_financial",
                "locator": "balance.total_liabilities",
                "api_endpoint": "ledger_sql/get_net_worth",
                "group": "balance",
                "metadata": {"metric_type": "total_liabilities"},
            }
        )

    la = _coerce_decimal(bal.get("liquid_assets"))
    if la is not None:
        rows.append(
            {
                "source": "quant",
                "kind": "metric",
                "label": "Liquid Assets",
                "numeric_value": la,
                "display_value": _fmt_currency(la, currency),
                "unit": "currency",
                "currency": currency,
                "scope": "user_financial",
                "locator": "balance.liquid_assets",
                "api_endpoint": "ledger_sql/get_net_worth",
                "group": "balance",
                "metadata": {"metric_type": "liquid_assets"},
            }
        )

    for index, account in enumerate(bal.get("assets_breakdown") or []):
        amount = _coerce_decimal(account.get("value"))
        if amount is None:
            continue
        rows.append(
            {
                "source": "quant",
                "kind": "metric",
                "label": f"{account['name']} asset balance",
                "numeric_value": amount,
                "display_value": _fmt_currency(amount, currency),
                "unit": "currency",
                "currency": currency,
                "scope": "user_financial",
                "locator": f"balance.assets_breakdown.{index}.value",
                "api_endpoint": "ledger_sql/get_net_worth",
                "group": "balance",
                "metadata": {
                    "metric_type": "account_asset_balance",
                    "account_id": account.get("account_id"),
                    "entity_scope": (
                        f"account:{account['account_id']}"
                        if account.get("account_id")
                        else None
                    ),
                    "is_liquid": account.get("is_liquid"),
                },
            }
        )

    structure = bal.get("financial_structure")
    commitments = _coerce_decimal(
        structure.get("installment_commitments")
        if isinstance(structure, dict)
        else None
    )
    if commitments is not None:
        rows.append(
            {
                "source": "quant",
                "kind": "metric",
                "label": "Installment Commitments",
                "numeric_value": commitments,
                "display_value": _fmt_currency(commitments, currency),
                "unit": "currency",
                "currency": currency,
                "scope": "user_financial",
                "locator": "balance.financial_structure.installment_commitments",
                "api_endpoint": "ledger_sql/get_net_worth",
                "group": "balance",
                "metadata": {"metric_type": "installment_commitments"},
            }
        )

    return _materialize_observations(rows)


def extract_account_snapshot_evidence(
    payload: dict[str, Any],
) -> list[EvidenceObservation]:
    account = payload.get("account")
    if not isinstance(account, dict):
        return []

    balance = _coerce_decimal(account.get("current_balance"))
    if balance is None:
        return []

    currency = str(account.get("currency_code") or "")
    name = str(account.get("name") or "Account")
    return _materialize_observations(
        [
            {
                "source": "quant",
                "kind": "metric",
                "label": f"{name} balance",
                "numeric_value": balance,
                "display_value": _fmt_currency(balance, currency),
                "unit": "currency",
                "currency": currency,
                "scope": "user_financial",
                "locator": "account.current_balance",
                "api_endpoint": "ledger_sql/get_account_snapshot",
            }
        ]
    )


# ---------------------------------------------------------------------------
# Market data (used by market_snapshot — source is "scout")
# ---------------------------------------------------------------------------


def extract_market_evidence(payload: dict[str, Any]) -> list[EvidenceObservation]:
    rows: list[dict[str, Any]] = []
    market_data = payload.get("market_data")
    if not isinstance(market_data, dict):
        return _materialize_observations(rows)

    for ticker, raw in market_data.items():
        if not isinstance(raw, dict):
            continue
        pvf = _coerce_decimal(raw.get("price"))
        price_key = "price"
        if pvf is None:
            pvf = _coerce_decimal(raw.get("current_price"))
            price_key = "current_price"
        if pvf is None:
            continue
        currency = str(raw.get("currency") or "USD")
        src_url = raw.get("source_url") or f"https://finance.yahoo.com/quote/{ticker}"
        rows.append(
            {
                "source": "scout",
                "kind": "price",
                "label": f"{ticker} Price",
                "numeric_value": pvf,
                "display_value": f"{currency} {pvf:,.2f}",
                "unit": "currency",
                "currency": currency,
                "scope": "external_market",
                "locator": f"market_data.{ticker}.{price_key}",
                "url": str(src_url),
            }
        )

        change = _coerce_decimal(raw.get("change_percent"))
        if change is not None:
            rows.append(
                {
                    "source": "scout",
                    "kind": "ratio",
                    "label": f"{ticker} Change %",
                    "numeric_value": change,
                    "display_value": _fmt_pct_precise(change),
                    "unit": "percent",
                    "scope": "external_market",
                    "locator": f"market_data.{ticker}.change_percent",
                }
            )

        pe = _coerce_decimal(raw.get("pe_ratio"))
        if pe is not None:
            rows.append(
                {
                    "source": "scout",
                    "kind": "ratio",
                    "label": f"{ticker} P/E",
                    "numeric_value": pe,
                    "display_value": f"{pe:.2f}",
                    "unit": "ratio",
                    "scope": "external_market",
                    "locator": f"market_data.{ticker}.pe_ratio",
                }
            )

        vol = _coerce_decimal(raw.get("volatility_30d"))
        if vol is not None:
            rows.append(
                {
                    "source": "scout",
                    "kind": "ratio",
                    "label": f"{ticker} 30d Vol",
                    "numeric_value": vol,
                    "display_value": _fmt_pct_precise(vol),
                    "unit": "percent",
                    "scope": "external_market",
                    "locator": f"market_data.{ticker}.volatility_30d",
                }
            )

    return _materialize_observations(rows)


def extract_market_history_evidence(
    payload: dict[str, Any],
) -> list[EvidenceObservation]:
    """Project compact, citable trend evidence from quote-history summaries."""

    rows: list[dict[str, Any]] = []
    summaries = payload.get("history_summary")
    if not isinstance(summaries, dict):
        return _materialize_observations(rows)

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
            value = _coerce_decimal(raw.get(field))
            if value is None:
                continue
            if unit == "currency":
                display_value = _fmt_currency(value, currency)
            elif unit == "percent":
                display_value = _fmt_pct_precise(value)
            else:
                display_value = f"{int(value):,}"
            rows.append(
                {
                    "source": "scout",
                    "kind": "price" if unit == "currency" else "metric",
                    "label": f"{ticker} {period} {suffix}",
                    "numeric_value": value,
                    "display_value": display_value,
                    "unit": unit,
                    "currency": currency if unit == "currency" else None,
                    "scope": "external_market",
                    "locator": f"history_summary.{ticker}.{field}",
                    "url": source_url,
                }
            )

        for field, suffix in (("start_date", "Start Date"), ("as_of", "As Of")):
            value = raw.get(field)
            if isinstance(value, str) and value.strip():
                rows.append(
                    {
                        "source": "scout",
                        "kind": "context",
                        "label": f"{ticker} {period} {suffix}",
                        "display_value": value.strip(),
                        "scope": "external_market",
                        "locator": f"history_summary.{ticker}.{field}",
                        "url": source_url,
                    }
                )
    return _materialize_observations(rows)


def extract_historical_return_evidence(
    payload: dict[str, Any],
) -> list[EvidenceObservation]:
    """Summarize raw return arrays into localized evidence observations."""

    rows: list[dict[str, Any]] = []
    raw_returns = payload.get("returns")
    locator_prefix = "returns." if isinstance(raw_returns, dict) else ""
    if not isinstance(raw_returns, dict):
        raw_returns = payload
    period = str(payload.get("period") or "period")
    for ticker, raw_values in raw_returns.items():
        if ticker == "period" or not isinstance(raw_values, list):
            continue
        values = [
            value for item in raw_values if (value := _coerce_decimal(item)) is not None
        ]
        if not values:
            continue
        compounded = Decimal(1)
        for value in values:
            compounded *= Decimal(1) + value
        period_return = (compounded - Decimal(1)) * Decimal(100)
        rows.extend(
            (
                {
                    "source": "scout",
                    "kind": "metric",
                    "label": f"{ticker} {period} Return",
                    "numeric_value": period_return,
                    "display_value": _fmt_pct_precise(period_return),
                    "unit": "percent",
                    "scope": "external_market",
                    "locator": f"{locator_prefix}{ticker}",
                    "calculation_method": "Compounded provider daily returns.",
                    "url": f"https://finance.yahoo.com/quote/{ticker}",
                },
                {
                    "source": "scout",
                    "kind": "metric",
                    "label": f"{ticker} {period} Return Observations",
                    "numeric_value": Decimal(len(values)),
                    "display_value": f"{len(values):,}",
                    "unit": "count",
                    "scope": "external_market",
                    "locator": f"{locator_prefix}{ticker}",
                },
            )
        )
    return _materialize_observations(rows)


# ---------------------------------------------------------------------------
# Cashflow engines
# ---------------------------------------------------------------------------


def extract_runway_projection_evidence(
    payload: dict[str, Any],
) -> list[EvidenceObservation]:
    rows: list[dict[str, Any]] = []
    health = payload.get("health")
    if isinstance(health, dict) and str(health.get("status") or "").lower() in {
        "empty",
        "unavailable",
    }:
        return _materialize_observations(rows)
    currency = _payload_currency(payload)
    input_snapshot = payload.get("input_snapshot")
    input_snapshot = input_snapshot if isinstance(input_snapshot, dict) else {}

    def input_value(
        field: str,
        *,
        label: str,
        per_month: bool = False,
    ) -> Decimal | None:
        item = input_snapshot.get(field)
        if not isinstance(item, dict):
            return None
        value = _coerce_decimal(item.get("value"))
        if value is None:
            return None
        source_kind = str(item.get("source") or "").strip()
        evidence_source = (
            "user"
            if source_kind == "explicit"
            else "calc"
            if source_kind == "derived"
            else "quant"
        )
        row: dict[str, Any] = {
            "source": evidence_source,
            "kind": "observation",
            "label": label,
            "numeric_value": value,
            "display_value": (
                f"{_fmt_currency(value, currency)}/月"
                if per_month
                else _fmt_currency(value, currency)
            ),
            "unit": "currency",
            "currency": currency or None,
            "per_unit": "month" if per_month else None,
            "scope": "runway_input",
            "locator": f"input_snapshot.{field}.value",
            "measure": "cash_flow_amount" if per_month else "liquid_assets",
            "metadata": {"input_source": source_kind},
        }
        if field == "monthly_net_burn" and source_kind == "derived" and value > 0:
            row["derivation"] = {
                "expression": "x0 - x1",
                "evaluator_version": "decimal-expression-v1",
                "inputs": (
                    {"locator": "input_snapshot.monthly_expense.value"},
                    {"locator": "input_snapshot.monthly_income.value"},
                ),
            }
        rows.append(row)
        return value

    liquid_assets = input_value(
        "liquid_assets",
        label="Runway Input: Liquid Assets",
    )
    input_value(
        "monthly_income",
        label="Runway Input: Monthly Income",
        per_month=True,
    )
    input_value(
        "monthly_expense",
        label="Runway Input: Monthly Expense",
        per_month=True,
    )
    monthly_net_burn = input_value(
        "monthly_net_burn",
        label="Runway Input: Monthly Net Burn",
        per_month=True,
    )

    calculation_method = (
        "Deterministic liquid-assets / observed-burn runway with sensitivity bands"
    )
    scenario_specs = (
        (
            "base",
            "Income-Stable Runway",
            "Income-Stable Runway State",
            None,
        ),
        (
            "optimistic",
            "Optimistic Income-Stable Runway",
            "Optimistic Income-Stable Runway State",
            "x0 * 1.2",
        ),
        (
            "pessimistic",
            "Pessimistic Income-Stable Runway",
            "Pessimistic Income-Stable Runway State",
            "x0 * 0.8",
        ),
    )
    for scenario_id, value_label, state_label, sensitivity_expression in scenario_specs:
        value_locator = f"{scenario_id}_scenario_months"
        state_locator = f"{scenario_id}_scenario_state"
        value = _coerce_decimal(payload.get(value_locator))
        if value is not None:
            if sensitivity_expression is None:
                derivation = (
                    {
                        "expression": "x0 / x1",
                        "evaluator_version": "decimal-expression-v1",
                        "inputs": (
                            {"locator": "input_snapshot.liquid_assets.value"},
                            {"locator": "input_snapshot.monthly_net_burn.value"},
                        ),
                    }
                    if liquid_assets is not None
                    and monthly_net_burn is not None
                    and monthly_net_burn > 0
                    else None
                )
            else:
                derivation = {
                    "expression": sensitivity_expression,
                    "evaluator_version": "decimal-expression-v1",
                    "inputs": ({"locator": "base_scenario_months"},),
                }
            rows.append(
                {
                    "source": "calc",
                    "kind": "simulation",
                    "label": value_label,
                    "numeric_value": value,
                    "display_value": _fmt_runway_months(value),
                    "unit": "months",
                    "scope": "derived",
                    "locator": value_locator,
                    "scenario_id": scenario_id,
                    "measure": "runway_duration",
                    "calculation_method": calculation_method,
                    "derivation": derivation,
                }
            )

        state = str(payload.get(state_locator) or "").strip()
        if state:
            rows.append(
                {
                    "source": "calc",
                    "kind": "context",
                    "label": state_label,
                    "display_value": state,
                    "literal": CanonicalLiteral(
                        lexical_value=state,
                        datatype="string",
                        semantic_key=LiteralSemanticKey(
                            field_id="runway_state",
                            entity_id=f"runway:{scenario_id}",
                        ),
                    ),
                    "scope": "derived",
                    "locator": state_locator,
                    "entity_scope": f"runway:{scenario_id}",
                    "scenario_id": scenario_id,
                    "calculation_method": calculation_method,
                }
            )

    return _materialize_observations(rows)


def extract_life_event_evidence(payload: dict[str, Any]) -> list[EvidenceObservation]:
    rows: list[dict[str, Any]] = []
    currency = _payload_currency(payload)
    event_type = str(payload.get("event_type") or "event")

    before = _coerce_decimal(payload.get("runway_before"))
    if before is not None:
        rows.append(
            {
                "source": "calc",
                "kind": "simulation",
                "label": f"Income-Stable Runway Before {event_type}",
                "numeric_value": before,
                "display_value": _fmt_months(before),
                "unit": "months",
                "scope": "derived",
                "locator": "runway_before",
                "calculation_method": (
                    f"Income-stable runway before the {event_type} event."
                ),
            }
        )

    after = _coerce_decimal(payload.get("runway_after"))
    if after is not None:
        rows.append(
            {
                "source": "calc",
                "kind": "simulation",
                "label": f"Income-Stable Runway After {event_type}",
                "numeric_value": after,
                "display_value": _fmt_months(after),
                "unit": "months",
                "scope": "derived",
                "locator": "runway_after",
                "calculation_method": (
                    f"Income-stable runway after the {event_type} event."
                ),
            }
        )

    impact = _coerce_decimal(payload.get("impact_months"))
    if impact is not None:
        rows.append(
            {
                "source": "calc",
                "kind": "derived",
                "label": "Income-Stable Runway Impact",
                "numeric_value": impact,
                "display_value": _fmt_months(abs(impact)),
                "unit": "months",
                "scope": "derived",
                "locator": "impact_months",
                "calculation_method": (
                    f"income_stable_runway_after - income_stable_runway_before "
                    f"({event_type})"
                ),
            }
        )

    monthly = _coerce_decimal(payload.get("monthly_impact"))
    if monthly is not None and monthly != 0:
        rows.append(
            {
                "source": "calc",
                "kind": "derived",
                "label": "Monthly Cash Impact",
                "numeric_value": monthly,
                "display_value": f"{currency} {monthly:,.2f}/月".strip(),
                "unit": "currency",
                "currency": currency or None,
                "per_unit": "month",
                "scope": "derived",
                "locator": "monthly_impact",
            }
        )

    return _materialize_observations(rows)


def extract_bankruptcy_prob_evidence(
    payload: dict[str, Any],
) -> list[EvidenceObservation]:
    rows: list[dict[str, Any]] = []
    currency = _payload_currency(payload)

    bp = _coerce_decimal(payload.get("bankruptcy_probability"))
    if bp is not None:
        display = _fmt_pct(bp * 100) if bp <= Decimal(1) else _fmt_pct(bp)
        rows.append(
            {
                "source": "calc",
                "kind": "simulation",
                "label": "Bankruptcy Probability",
                "numeric_value": bp * 100 if bp <= Decimal(1) else bp,
                "display_value": display,
                "unit": "percent",
                "scope": "derived",
                "locator": "bankruptcy_probability",
                "calculation_method": (
                    f"Monte Carlo ({payload.get('num_simulations', 10000)} sims)"
                ),
            }
        )

    median = _coerce_decimal(payload.get("median_final_assets"))
    if median is not None:
        rows.append(
            {
                "source": "calc",
                "kind": "simulation",
                "label": "Median Final Assets",
                "numeric_value": median,
                "display_value": _fmt_currency(median, currency),
                "unit": "currency",
                "currency": currency or None,
                "scope": "derived",
                "locator": "median_final_assets",
                "calculation_method": "Monte Carlo median outcome",
            }
        )

    p5 = _coerce_decimal(payload.get("percentile_5"))
    if p5 is not None:
        rows.append(
            {
                "source": "calc",
                "kind": "simulation",
                "label": "5th Percentile Assets",
                "numeric_value": p5,
                "display_value": _fmt_currency(p5, currency),
                "unit": "currency",
                "currency": currency or None,
                "scope": "derived",
                "locator": "percentile_5",
                "calculation_method": "Monte Carlo P5 (worst case)",
            }
        )

    p95 = _coerce_decimal(payload.get("percentile_95"))
    if p95 is not None:
        rows.append(
            {
                "source": "calc",
                "kind": "simulation",
                "label": "95th Percentile Assets",
                "numeric_value": p95,
                "display_value": _fmt_currency(p95, currency),
                "unit": "currency",
                "currency": currency or None,
                "scope": "derived",
                "locator": "percentile_95",
                "calculation_method": "Monte Carlo P95 (best case)",
            }
        )

    return _materialize_observations(rows)


# ---------------------------------------------------------------------------
# Risk / Portfolio engines
# ---------------------------------------------------------------------------


def extract_portfolio_risk_evidence(
    payload: dict[str, Any],
) -> list[EvidenceObservation]:
    rows: list[dict[str, Any]] = []

    cvar = _coerce_decimal(payload.get("cvar_95"))
    if cvar is not None:
        rows.append(
            {
                "source": "calc",
                "kind": "ratio",
                "label": "CVaR 95%",
                "numeric_value": cvar * 100,
                "display_value": _fmt_pct_precise(cvar * 100),
                "unit": "percent",
                "scope": "derived",
                "locator": "cvar_95",
                "calculation_method": "Riskfolio-Lib CVaR",
            }
        )

    var = _coerce_decimal(payload.get("var_95"))
    if var is not None:
        rows.append(
            {
                "source": "calc",
                "kind": "ratio",
                "label": "VaR 95%",
                "numeric_value": var * 100,
                "display_value": _fmt_pct_precise(var * 100),
                "unit": "percent",
                "scope": "derived",
                "locator": "var_95",
                "calculation_method": "Riskfolio-Lib VaR",
            }
        )

    mdd = _coerce_decimal(payload.get("max_drawdown"))
    if mdd is not None:
        rows.append(
            {
                "source": "calc",
                "kind": "ratio",
                "label": "Max Drawdown",
                "numeric_value": mdd * 100,
                "display_value": _fmt_pct_precise(mdd * 100),
                "unit": "percent",
                "scope": "derived",
                "locator": "max_drawdown",
            }
        )

    vol = _coerce_decimal(payload.get("volatility"))
    if vol is not None:
        rows.append(
            {
                "source": "calc",
                "kind": "ratio",
                "label": "Portfolio Volatility",
                "numeric_value": vol * 100,
                "display_value": _fmt_pct_precise(vol * 100),
                "unit": "percent",
                "scope": "derived",
                "locator": "volatility",
            }
        )

    sharpe = _coerce_decimal(payload.get("sharpe_ratio"))
    if sharpe is not None:
        rows.append(
            {
                "source": "calc",
                "kind": "ratio",
                "label": "Sharpe Ratio",
                "numeric_value": sharpe,
                "display_value": f"{sharpe:.2f}",
                "unit": "ratio",
                "scope": "derived",
                "locator": "sharpe_ratio",
            }
        )

    return _materialize_observations(rows)


def extract_allocation_evidence(payload: dict[str, Any]) -> list[EvidenceObservation]:
    rows: list[dict[str, Any]] = []
    method = str(payload.get("optimization_method") or "optimization")

    er = _coerce_decimal(payload.get("expected_return"))
    if er is not None:
        rows.append(
            {
                "source": "calc",
                "kind": "ratio",
                "label": "Expected Return",
                "numeric_value": er * 100,
                "display_value": _fmt_pct_precise(er * 100),
                "unit": "percent",
                "scope": "derived",
                "locator": "expected_return",
                "calculation_method": method,
            }
        )

    eri = _coerce_decimal(payload.get("expected_risk"))
    if eri is not None:
        rows.append(
            {
                "source": "calc",
                "kind": "ratio",
                "label": "Expected Risk",
                "numeric_value": eri * 100,
                "display_value": _fmt_pct_precise(eri * 100),
                "unit": "percent",
                "scope": "derived",
                "locator": "expected_risk",
                "calculation_method": method,
            }
        )

    recommended = payload.get("recommended_allocation")
    if isinstance(recommended, dict):
        for ticker, weight in recommended.items():
            w = _coerce_decimal(weight)
            if w is None:
                continue
            rows.append(
                {
                    "source": "calc",
                    "kind": "ratio",
                    "label": f"Allocation: {ticker}",
                    "numeric_value": w * 100,
                    "display_value": _fmt_pct(w * 100),
                    "unit": "percent",
                    "scope": "derived",
                    "locator": f"recommended_allocation.{ticker}",
                    "calculation_method": method,
                    "group": "allocation",
                }
            )

    return _materialize_observations(rows)


def extract_stress_test_evidence(payload: dict[str, Any]) -> list[EvidenceObservation]:
    rows: list[dict[str, Any]] = []
    scenario = str(payload.get("scenario") or "stress")

    pr = _coerce_decimal(payload.get("portfolio_return"))
    if pr is not None:
        rows.append(
            {
                "source": "calc",
                "kind": "simulation",
                "label": f"Portfolio Return ({scenario})",
                "numeric_value": pr * 100,
                "display_value": _fmt_pct_precise(pr * 100),
                "unit": "percent",
                "scope": "derived",
                "locator": "portfolio_return",
                "calculation_method": f"Historical stress test: {scenario}",
            }
        )

    mdd = _coerce_decimal(payload.get("max_drawdown"))
    if mdd is not None:
        rows.append(
            {
                "source": "calc",
                "kind": "simulation",
                "label": f"Max Drawdown ({scenario})",
                "numeric_value": mdd * 100,
                "display_value": _fmt_pct_precise(mdd * 100),
                "unit": "percent",
                "scope": "derived",
                "locator": "max_drawdown",
            }
        )

    worst = _coerce_decimal(payload.get("worst_month_return"))
    if worst is not None:
        rows.append(
            {
                "source": "calc",
                "kind": "simulation",
                "label": f"Worst Month ({scenario})",
                "numeric_value": worst * 100,
                "display_value": _fmt_pct_precise(worst * 100),
                "unit": "percent",
                "scope": "derived",
                "locator": "worst_month_return",
            }
        )

    rec = _coerce_decimal(payload.get("recovery_months"))
    if rec is not None:
        rows.append(
            {
                "source": "calc",
                "kind": "simulation",
                "label": f"Recovery Time ({scenario})",
                "numeric_value": rec,
                "display_value": _fmt_months(rec),
                "unit": "months",
                "scope": "derived",
                "locator": "recovery_months",
            }
        )

    return _materialize_observations(rows)


def extract_drawdown_evidence(payload: dict[str, Any]) -> list[EvidenceObservation]:
    rows: list[dict[str, Any]] = []
    currency = _payload_currency(payload)
    scenario = str(payload.get("scenario_id") or payload.get("scenario") or "drawdown")

    loss_pct = _coerce_decimal(payload.get("peak_to_trough_loss_pct"))
    if loss_pct is not None:
        loss_percent = loss_pct * 100
        rows.append(
            {
                "source": "calc",
                "kind": "simulation",
                "label": f"Peak-to-Trough Loss ({scenario})",
                "numeric_value": loss_percent,
                "display_value": _fmt_pct_precise(loss_percent),
                "unit": "percent",
                "scope": "derived",
                "locator": "peak_to_trough_loss_pct",
                "metadata": {
                    "source_unit": "ratio",
                    "unit_conversion": "multiply_by_100",
                },
            }
        )

    loss_amt = _coerce_decimal(payload.get("peak_to_trough_loss_amount"))
    if loss_amt is not None:
        rows.append(
            {
                "source": "calc",
                "kind": "simulation",
                "label": f"Estimated Loss Amount ({scenario})",
                "numeric_value": loss_amt,
                "display_value": _fmt_currency(loss_amt, currency),
                "unit": "currency",
                "currency": currency or None,
                "scope": "derived",
                "locator": "peak_to_trough_loss_amount",
            }
        )

    mdd = _coerce_decimal(payload.get("max_drawdown"))
    if mdd is not None:
        mdd_percent = mdd * 100
        rows.append(
            {
                "source": "calc",
                "kind": "ratio",
                "label": f"Max Drawdown ({scenario})",
                "numeric_value": mdd_percent,
                "display_value": _fmt_pct_precise(mdd_percent),
                "unit": "percent",
                "scope": "derived",
                "locator": "max_drawdown",
                "metadata": {
                    "source_unit": "ratio",
                    "unit_conversion": "multiply_by_100",
                },
            }
        )

    worst_month = _coerce_decimal(payload.get("worst_month_return_pct"))
    if worst_month is not None:
        worst_month_percent = worst_month * 100
        rows.append(
            {
                "source": "calc",
                "kind": "simulation",
                "label": f"Worst Month ({scenario})",
                "numeric_value": worst_month_percent,
                "display_value": _fmt_pct_precise(worst_month_percent),
                "unit": "percent",
                "scope": "derived",
                "locator": "worst_month_return_pct",
                "metadata": {
                    "source_unit": "ratio",
                    "unit_conversion": "multiply_by_100",
                },
            }
        )

    recovery = _coerce_decimal(payload.get("months_to_recover"))
    if recovery is not None:
        rows.append(
            {
                "source": "calc",
                "kind": "simulation",
                "label": f"Recovery Time ({scenario})",
                "numeric_value": recovery,
                "display_value": _fmt_months(recovery),
                "unit": "months",
                "scope": "derived",
                "locator": "months_to_recover",
            }
        )

    vol = _coerce_decimal(payload.get("volatility_annualized"))
    if vol is not None:
        volatility_percent = vol * 100
        rows.append(
            {
                "source": "calc",
                "kind": "ratio",
                "label": "Annualized Volatility",
                "numeric_value": volatility_percent,
                "display_value": _fmt_pct_precise(volatility_percent),
                "unit": "percent",
                "scope": "derived",
                "locator": "volatility_annualized",
                "metadata": {
                    "source_unit": "ratio",
                    "unit_conversion": "multiply_by_100",
                },
            }
        )

    common_metadata = {
        "scenario_start_date": payload.get("scenario_start_date"),
        "scenario_end_date": payload.get("scenario_end_date"),
        "source_issues": payload.get("source_issues") or [],
    }
    scenario_start = str(payload.get("scenario_start_date") or "").strip()
    scenario_end = str(payload.get("scenario_end_date") or "").strip()
    scenario_temporal_scope = (
        f"{scenario_start}/{scenario_end}" if scenario_start and scenario_end else None
    )
    calculation_method = str(payload["calculation_method"])
    for row in rows:
        row["calculation_method"] = calculation_method
        row["temporal_scope"] = scenario_temporal_scope
        row["metadata"] = {
            **common_metadata,
            **dict(row.get("metadata") or {}),
        }

    return _materialize_observations(rows)


# ---------------------------------------------------------------------------
# Valuation engines
# ---------------------------------------------------------------------------


def extract_debt_score_evidence(payload: dict[str, Any]) -> list[EvidenceObservation]:
    rows: list[dict[str, Any]] = []
    currency = _payload_currency(payload)

    mp = _coerce_decimal(payload.get("monthly_mortgage_payment"))
    if mp is not None:
        rows.append(
            {
                "source": "calc",
                "kind": "metric",
                "label": "Monthly Mortgage Payment",
                "numeric_value": mp,
                "display_value": _fmt_currency(mp, currency),
                "unit": "currency",
                "currency": currency or None,
                "per_unit": "month",
                "scope": "derived",
                "locator": "monthly_mortgage_payment",
                "calculation_method": "Amortization schedule",
            }
        )

    tds = _coerce_decimal(payload.get("total_debt_service"))
    if tds is not None:
        rows.append(
            {
                "source": "calc",
                "kind": "metric",
                "label": "Total Debt Service",
                "numeric_value": tds,
                "display_value": _fmt_currency(tds, currency) + "/月",
                "unit": "currency",
                "currency": currency or None,
                "per_unit": "month",
                "scope": "derived",
                "locator": "total_debt_service",
            }
        )

    dscr = _coerce_decimal(payload.get("dscr"))
    if dscr is not None:
        rows.append(
            {
                "source": "calc",
                "kind": "ratio",
                "label": "DSCR",
                "numeric_value": dscr,
                "display_value": f"{dscr:.2f}x",
                "unit": "ratio",
                "scope": "derived",
                "locator": "dscr",
                "calculation_method": "Income / Total debt service",
            }
        )

    qs = _coerce_decimal(payload.get("quality_score"))
    if qs is not None:
        rows.append(
            {
                "source": "calc",
                "kind": "metric",
                "label": "Debt Quality Score",
                "numeric_value": qs,
                "display_value": f"{qs:.0f}/100",
                "unit": "score",
                "scope": "derived",
                "locator": "quality_score",
                "calculation_method": "Composite debt quality assessment",
            }
        )

    return _materialize_observations(rows)


def extract_prepay_vs_invest_evidence(
    payload: dict[str, Any],
) -> list[EvidenceObservation]:
    rows: list[dict[str, Any]] = []
    currency = _payload_currency(payload)

    prepay_npv = _coerce_decimal(payload.get("prepay_npv"))
    if prepay_npv is not None:
        rows.append(
            {
                "source": "calc",
                "kind": "derived",
                "label": "Prepay NPV",
                "numeric_value": prepay_npv,
                "display_value": _fmt_currency(prepay_npv, currency),
                "unit": "currency",
                "currency": currency or None,
                "scope": "derived",
                "locator": "prepay_npv",
                "calculation_method": "NPV of mortgage interest savings",
            }
        )

    invest_npv = _coerce_decimal(payload.get("invest_npv"))
    if invest_npv is not None:
        rows.append(
            {
                "source": "calc",
                "kind": "derived",
                "label": "Invest NPV",
                "numeric_value": invest_npv,
                "display_value": _fmt_currency(invest_npv, currency),
                "unit": "currency",
                "currency": currency or None,
                "scope": "derived",
                "locator": "invest_npv",
                "calculation_method": "NPV of investment returns",
            }
        )

    net_benefit = _coerce_decimal(payload.get("net_benefit_invest_over_prepay"))
    if net_benefit is not None:
        rows.append(
            {
                "source": "calc",
                "kind": "derived",
                "label": "Net Benefit (Invest - Prepay)",
                "numeric_value": net_benefit,
                "display_value": _fmt_currency(net_benefit, currency),
                "unit": "currency",
                "currency": currency or None,
                "scope": "derived",
                "locator": "net_benefit_invest_over_prepay",
                "calculation_method": "invest_npv - prepay_npv",
                "derivation": (
                    {
                        "expression": "x0 - x1",
                        "evaluator_version": "decimal-expression-v1",
                        "inputs": (
                            {"locator": "invest_npv"},
                            {"locator": "prepay_npv"},
                        ),
                    }
                    if invest_npv is not None and prepay_npv is not None
                    else None
                ),
            }
        )

    for locator, label in (
        ("prepay_irr_percent", "Prepay IRR"),
        ("invest_irr_percent", "Invest IRR"),
    ):
        irr_percent = _coerce_decimal(payload.get(locator))
        if irr_percent is None:
            continue
        rows.append(
            {
                "source": "calc",
                "kind": "ratio",
                "label": label,
                "numeric_value": irr_percent,
                "display_value": _fmt_pct_precise(irr_percent),
                "unit": "percent",
                "scope": "derived",
                "locator": locator,
            }
        )

    inv_final = _coerce_decimal(payload.get("investment_final_value"))
    if inv_final is not None:
        rows.append(
            {
                "source": "calc",
                "kind": "simulation",
                "label": "Investment Final Value",
                "numeric_value": inv_final,
                "display_value": _fmt_currency(inv_final, currency),
                "unit": "currency",
                "currency": currency or None,
                "scope": "derived",
                "locator": "investment_final_value",
            }
        )

    return _materialize_observations(rows)


# ---------------------------------------------------------------------------
# Market / Macro
# ---------------------------------------------------------------------------


def extract_macro_evidence(payload: dict[str, Any]) -> list[EvidenceObservation]:
    rows: list[dict[str, Any]] = []
    observations = payload.get("observations")
    if not isinstance(observations, list):
        return _materialize_observations(rows)

    labels = {
        "inflation_rate": "Inflation Rate (CPI)",
        "risk_free_rate": "Risk-Free Rate (10Y Treasury)",
        "gdp_growth": "GDP Growth",
    }
    for index, observation in enumerate(observations):
        if not isinstance(observation, dict):
            continue
        metric_id = str(observation.get("metric_id") or "").strip()
        value_ratio = _coerce_decimal(observation.get("value_ratio"))
        observation_date = str(observation.get("observation_date") or "").strip()
        entity_id = str(observation.get("entity_id") or "").strip()
        provider = str(observation.get("provider") or "").strip()
        source_key = str(observation.get("source_key") or "").strip()
        if (
            metric_id not in labels
            or value_ratio is None
            or not observation_date
            or not entity_id
            or not provider
            or not source_key
        ):
            continue
        percentage_points = value_ratio * Decimal("100")
        rows.append(
            {
                "source": "scout",
                "kind": "metric",
                "label": labels[metric_id],
                "numeric_value": percentage_points,
                "display_value": _fmt_pct_precise(percentage_points),
                "unit": "percent",
                "scope": "external_market",
                "locator": f"observations.{index}.value_ratio",
                "captured_at": payload.get("retrieved_at"),
                "temporal_scope": observation_date,
                "entity_scope": entity_id,
                "measure": "rate",
                "metric_id": metric_id,
                "entity_id": entity_id,
                "period_id": observation_date,
                "raw_fields": observation,
                "metadata": {
                    "source_unit": "ratio",
                    "unit_conversion": "multiply_by_100",
                    "provider": provider,
                    "source_key": source_key,
                    "retrieved_at": payload.get("retrieved_at"),
                    "source_issues": payload.get("source_issues") or [],
                },
            }
        )

    return _materialize_observations(rows)


def extract_fx_rate_evidence(payload: dict[str, Any]) -> list[EvidenceObservation]:
    rows: list[dict[str, Any]] = []
    rates = payload.get("rates")
    if not isinstance(rates, dict):
        return _materialize_observations(rows)

    for pair, rate_val in rates.items():
        r = _coerce_decimal(rate_val)
        if r is None:
            continue
        normalized_pair = str(pair).strip().upper()
        pair_parts = normalized_pair.split("_", 1)
        directional_pair = len(pair_parts) == 2 and all(
            len(currency) == 3 and currency.isalpha() for currency in pair_parts
        )
        source_currency = pair_parts[0] if directional_pair else None
        target_currency = pair_parts[1] if directional_pair else None
        rows.append(
            {
                "source": "scout",
                "kind": "price",
                "label": f"FX {normalized_pair}",
                "numeric_value": r,
                "display_value": (
                    f"{target_currency} {r:.6f}/{source_currency}"
                    if directional_pair
                    else f"{r:.6f}"
                ),
                # A directional FX quote is a target-currency amount per one
                # source-currency unit. Encoding that identity lets the formula
                # checker prove that CNY * (HKD/CNY) produces HKD.
                "unit": "currency" if directional_pair else "rate",
                "currency": target_currency,
                "per_unit": source_currency,
                "measure": "fx_rate",
                "semantic_role": "conversion_factor"
                if directional_pair
                else "observation",
                "scope": "external_market",
                "locator": f"rates.{pair}",
                "group": "fx_rates",
            }
        )

    return _materialize_observations(rows)


# ---------------------------------------------------------------------------
# Scoring
# ---------------------------------------------------------------------------


def extract_burn_stats_evidence(payload: dict[str, Any]) -> list[EvidenceObservation]:
    rows: list[dict[str, Any]] = []
    health = payload.get("health")
    if isinstance(health, dict) and str(health.get("status") or "").lower() in {
        "empty",
        "unavailable",
    }:
        return _materialize_observations(rows)
    currency = _payload_currency(payload)
    observations = payload.get("observations")
    observation_values: list[tuple[int, Decimal]] = []
    if isinstance(observations, list):
        for index, observation in enumerate(observations):
            if not isinstance(observation, dict):
                continue
            burn = _coerce_decimal(observation.get("burn"))
            period = str(observation.get("period") or "").strip()
            if burn is None or not period:
                continue
            observation_values.append((index, burn))
            rows.append(
                {
                    "source": "quant",
                    "kind": "observation",
                    "label": f"Monthly Net Burn ({period})",
                    "numeric_value": burn,
                    "display_value": f"{currency} {burn:,.2f}/月".strip(),
                    "unit": "currency",
                    "currency": currency or None,
                    "per_unit": "month",
                    "scope": "user_financial",
                    "locator": f"observations.{index}.burn",
                    "temporal_scope": period,
                    "period_id": period,
                    "measure": "cash_flow_amount",
                    "metric_id": "monthly_net_burn",
                    "metadata": {
                        "transaction_count": observation.get("transaction_count")
                    },
                }
            )

    observation_inputs = tuple(
        {"locator": f"observations.{index}.burn"}
        for index, _value in observation_values
    )
    mean_expression = (
        f"({' + '.join(f'x{index}' for index in range(len(observation_inputs)))}) "
        f"/ {len(observation_inputs)}"
        if observation_inputs
        else ""
    )

    mean = _coerce_decimal(payload.get("mean"))
    if mean is not None:
        rows.append(
            {
                "source": "calc",
                "kind": "derived",
                "label": "Mean Burn Rate",
                "numeric_value": mean,
                "display_value": f"{currency} {mean:,.2f}/月".strip(),
                "unit": "currency",
                "currency": currency or None,
                "per_unit": "month",
                "scope": "user_financial",
                "locator": "mean",
                "calculation_method": "Mean of monthly net outflow",
                "measure": "cash_flow_amount",
                "derivation": (
                    {
                        "expression": mean_expression,
                        "evaluator_version": "decimal-expression-v1",
                        "inputs": observation_inputs,
                    }
                    if observation_inputs
                    else None
                ),
            }
        )

    median = _coerce_decimal(payload.get("median"))
    if median is not None:
        sorted_observations = sorted(observation_values, key=lambda item: item[1])
        midpoint = len(sorted_observations) // 2
        if len(sorted_observations) % 2:
            median_members = sorted_observations[midpoint : midpoint + 1]
            median_expression = "x0"
        else:
            median_members = sorted_observations[midpoint - 1 : midpoint + 1]
            median_expression = "(x0 + x1) / 2"
        rows.append(
            {
                "source": "calc",
                "kind": "derived",
                "label": "Median Burn Rate",
                "numeric_value": median,
                "display_value": f"{currency} {median:,.2f}/月".strip(),
                "unit": "currency",
                "currency": currency or None,
                "per_unit": "month",
                "scope": "user_financial",
                "locator": "median",
                "measure": "cash_flow_amount",
                "calculation_method": "Median of monthly net outflow",
                "derivation": (
                    {
                        "expression": median_expression,
                        "evaluator_version": "decimal-expression-v1",
                        "inputs": tuple(
                            {"locator": f"observations.{index}.burn"}
                            for index, _value in median_members
                        ),
                    }
                    if median_members
                    else None
                ),
            }
        )

    std = _coerce_decimal(payload.get("std"))
    if std is not None:
        rows.append(
            {
                "source": "calc",
                "kind": "ratio",
                "label": "Burn Volatility (StdDev)",
                "numeric_value": std,
                "display_value": f"{currency} {std:,.2f}".strip(),
                "unit": "currency",
                "currency": currency or None,
                "per_unit": "month",
                "scope": "derived",
                "locator": "std",
            }
        )

    mad = _coerce_decimal(payload.get("mad"))
    median_value = _coerce_decimal(payload.get("median"))
    if mad is not None:
        deviation_members: list[tuple[int, Decimal]] = []
        if median_value is not None:
            deviation_members = sorted(
                observation_values,
                key=lambda item: abs(item[1] - median_value),
            )
            midpoint = len(deviation_members) // 2
            deviation_members = (
                deviation_members[midpoint : midpoint + 1]
                if len(deviation_members) % 2
                else deviation_members[midpoint - 1 : midpoint + 1]
            )
        deviation_terms = (
            [
                (
                    f"x{len(deviation_members)} - x{index}"
                    if value <= median_value
                    else f"x{index} - x{len(deviation_members)}"
                )
                for index, (_observation_index, value) in enumerate(deviation_members)
            ]
            if median_value is not None
            else []
        )
        if len(deviation_terms) == 1:
            mad_expression = deviation_terms[0]
        elif len(deviation_terms) == 2:
            mad_expression = f"({deviation_terms[0]} + {deviation_terms[1]}) / 2"
        else:
            mad_expression = ""
        rows.append(
            {
                "source": "calc",
                "kind": "derived",
                "label": "Burn MAD",
                "numeric_value": mad,
                "display_value": f"{currency} {mad:,.2f}/月".strip(),
                "unit": "currency",
                "currency": currency or None,
                "per_unit": "month",
                "scope": "derived",
                "locator": "mad",
                "measure": "cash_flow_amount",
                "calculation_method": (
                    "Median absolute deviation of monthly net outflow"
                ),
                "derivation": (
                    {
                        "expression": mad_expression,
                        "evaluator_version": "decimal-expression-v1",
                        "inputs": (
                            *(
                                {"locator": f"observations.{observation_index}.burn"}
                                for observation_index, _value in deviation_members
                            ),
                            {"locator": "median"},
                        ),
                    }
                    if mad_expression
                    else None
                ),
            }
        )

    volatility = str(payload.get("volatility") or "").strip()
    if volatility:
        rows.append(
            {
                "source": "calc",
                "kind": "context",
                "label": "Burn Volatility Band",
                "display_value": volatility,
                "literal": CanonicalLiteral(
                    lexical_value=volatility,
                    datatype="string",
                    semantic_key=LiteralSemanticKey(
                        field_id="burn_volatility_band",
                        entity_id="burn:analysis_window",
                    ),
                ),
                "scope": "derived",
                "locator": "volatility",
                "entity_scope": "burn:analysis_window",
                "calculation_method": "Coefficient-of-variation classification",
            }
        )

    return _materialize_observations(rows)


def extract_anomaly_evidence(payload: dict[str, Any]) -> list[EvidenceObservation]:
    rows: list[dict[str, Any]] = []
    anomalies = payload.get("anomalies")
    if not isinstance(anomalies, list):
        return _materialize_observations(rows)

    rows.append(
        {
            "source": "calc",
            "kind": "metric",
            "label": "Anomalies Detected",
            "numeric_value": Decimal(len(anomalies)),
            "display_value": str(len(anomalies)),
            "unit": "count",
            "scope": "derived",
            "locator": "anomalies.count",
            "calculation_method": "Z-score anomaly detection",
        }
    )

    for i, item in enumerate(anomalies[:10]):
        if not isinstance(item, dict):
            continue
        lbl = str(item.get("label") or f"Anomaly {i + 1}")
        val = _coerce_decimal(item.get("value"))
        zscore = _coerce_decimal(item.get("zscore"))
        if val is None:
            continue
        rows.append(
            {
                "source": "calc",
                "kind": "derived",
                "label": f"Anomaly: {lbl}",
                "numeric_value": val,
                "display_value": f"{val:,.2f} (z={zscore:.1f})"
                if zscore
                else f"{val:,.2f}",
                "scope": "derived",
                "locator": f"anomalies.{i}",
            }
        )

    return _materialize_observations(rows)


def extract_formula_evidence(payload: dict[str, Any]) -> list[EvidenceObservation]:
    rows: list[dict[str, Any]] = []
    results = payload.get("results")
    if not isinstance(results, list):
        return _materialize_observations(rows)

    for i, entry in enumerate(results):
        if not isinstance(entry, dict):
            continue
        if not entry.get("ok"):
            continue
        computed = _coerce_decimal(entry.get("computed"))
        if computed is None:
            continue
        expression = str(entry.get("formula") or "").strip()
        attribution_expression = str(entry.get("attribution_expression") or "").strip()
        label = str(entry.get("label") or expression or f"Formula {i + 1}")
        unit = str(entry.get("unit") or "scalar").strip().lower()
        currency = str(entry.get("currency") or "").strip().upper()
        per_unit = str(entry.get("per_unit") or "").strip().lower() or None
        input_rows = entry.get("inputs")
        derivation_inputs: list[dict[str, str]] = []
        resolved = bool(attribution_expression) and isinstance(input_rows, list)
        if isinstance(input_rows, list):
            for j, raw_input in enumerate(input_rows):
                if not isinstance(raw_input, dict):
                    resolved = False
                    continue
                alias = raw_input.get("evidence_alias")
                if isinstance(alias, str) and alias.strip():
                    derivation_inputs.append({"alias": alias.strip()})
                    continue
                input_value = _coerce_decimal(raw_input.get("value"))
                input_name = str(raw_input.get("name") or f"input_{j + 1}")
                input_unit = str(raw_input.get("unit") or "scalar").strip().lower()
                input_currency = str(raw_input.get("currency") or "").strip().upper()
                input_quantity = raw_input.get("quantity_identity")
                input_quantity = (
                    input_quantity if isinstance(input_quantity, dict) else {}
                )
                if input_value is None or raw_input.get("source") != "constant":
                    resolved = False
                    continue
                input_locator = f"results.{i}.inputs.{j}.value"
                if input_unit == "currency" and input_currency:
                    input_display = _fmt_currency(input_value, input_currency)
                elif input_unit == "month":
                    input_display = _fmt_months(input_value)
                elif input_unit == "day":
                    input_display = f"{input_value:,.0f} days"
                else:
                    input_display = f"{input_value:,.4f}"
                provenance = str(raw_input.get("provenance") or "").strip().lower()
                rows.append(
                    {
                        "source": "calc",
                        "kind": "observation",
                        "semantic_role": "formula_constant",
                        "label": input_name,
                        "numeric_value": input_value,
                        "display_value": input_display,
                        "unit": input_quantity.get("canonical_unit") or input_unit,
                        "currency": input_currency or None,
                        "scope": "formula_input",
                        "locator": input_locator,
                        "temporal_scope": (
                            f"{raw_input.get('start_date')}/{raw_input.get('end_date')}"
                            if provenance == "analysis_horizon"
                            else None
                        ),
                        "measure": input_quantity.get("measure") or provenance or None,
                        "metadata": {
                            "formula_constant_provenance": provenance,
                            **{
                                key: raw_input[key]
                                for key in (
                                    "dimension",
                                    "start_date",
                                    "end_date",
                                    "day_count",
                                    "month_count",
                                    "conversion",
                                )
                                if raw_input.get(key) not in (None, "")
                            },
                        },
                    }
                )
                derivation_inputs.append({"locator": input_locator})

        if unit == "currency" and currency:
            display_value = _fmt_currency(computed, currency)
        elif unit == "percentage":
            display_value = _fmt_pct_precise(computed)
        elif unit == "month":
            display_value = _fmt_months(computed)
        elif unit == "day":
            display_value = f"{computed:,.1f} days"
        else:
            display_value = f"{computed:,.4f}"
        raw_derived_scope = entry.get("derived_scope")
        derived_scope = (
            raw_derived_scope if isinstance(raw_derived_scope, dict) else None
        )
        result_metadata: dict[str, Any] = {}
        if derived_scope is not None:
            result_metadata.update(
                {
                    "scope_kind": "formula_derivation",
                    "scope_payload": canonical_scope_payload(derived_scope),
                    "scope_fingerprint": str(
                        derived_scope.get("scope_fingerprint") or ""
                    ),
                    "ledger_id": derived_scope.get("ledger_id"),
                }
            )
        rows.append(
            {
                "source": "calc",
                "kind": "derived",
                "label": label,
                "numeric_value": computed,
                "display_value": display_value,
                "unit": unit,
                "currency": currency if unit == "currency" else None,
                "per_unit": per_unit,
                "measure": entry.get("measure"),
                "scope": "derived",
                "locator": f"results.{i}.computed",
                "calculation_method": expression,
                "metadata": result_metadata,
                **(
                    {
                        "derivation": {
                            "expression": attribution_expression,
                            "evaluator_version": "decimal-expression-v1",
                            "inputs": tuple(derivation_inputs),
                        }
                    }
                    if resolved and derivation_inputs
                    else {
                        "unresolved_derivation": {
                            "expression": expression,
                            "evaluator_version": "decimal-expression-v1",
                            "input_names": _formula_input_names(expression),
                            "unresolved_reason": "input_evidence_not_materialized",
                        }
                    }
                ),
            }
        )

    return _materialize_observations(rows)


__all__ = [
    "extract_allocation_evidence",
    "extract_anomaly_evidence",
    "extract_balance_evidence",
    "extract_bankruptcy_prob_evidence",
    "extract_burn_stats_evidence",
    "extract_debt_score_evidence",
    "extract_drawdown_evidence",
    "extract_formula_evidence",
    "extract_fx_rate_evidence",
    "extract_historical_return_evidence",
    "extract_life_event_evidence",
    "extract_macro_evidence",
    "extract_market_evidence",
    "extract_market_history_evidence",
    "extract_portfolio_risk_evidence",
    "extract_prepay_vs_invest_evidence",
    "extract_runway_projection_evidence",
    "extract_stress_test_evidence",
]
