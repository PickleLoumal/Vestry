"""Quant-family evidence observations from normalized tool/report locators."""

from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation
from typing import Any

from vestry.agents.quant.evidence_contract import (
    materialize_quant_observations as _materialize_observations,
)
from vestry.attribution.scope import canonical_scope_payload
from vestry.attribution.tool_evidence import (
    EvidenceObservation,
)

# Cap category observations so the evidence catalog stays usable.
_MAX_TOP_EXPENSE_EVIDENCE = 24
_MAX_INCOME_SOURCE_EVIDENCE = 16
_MAX_CASH_FLOW_PERIOD_EVIDENCE = 24
_MAX_CATEGORY_COMPARISON_EVIDENCE = 10
_DEFAULT_DEEP_SCAN_WINDOW_MONTHS = 3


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


def _coerce_months(value: Any) -> Decimal | None:
    return _coerce_decimal(value)


def _parse_amount_from_formatted_string(s: str) -> Decimal | None:
    """Parse a numeric amount from strings like '19,594.82 HKD' or 'HKD 32,156'."""
    if not s or not isinstance(s, str):
        return None
    m = re.search(r"([\d]{1,3}(?:,\d{3})*(?:\.\d+)?|\d+(?:\.\d+)?)", s)
    if not m:
        return None
    return _coerce_decimal(m.group(1).replace(",", ""))


def _display_months_cn(months: Decimal) -> str:
    """Render a Chinese month quantity exactly as it should appear in prose."""
    return f"{months:.1f}个月"


def _display_runway_months_cn(months: Decimal) -> str:
    return _display_months_cn(months)


def _display_currency_per_month_cn(base: str, amount: Decimal) -> str:
    """e.g. HKD 32,156.78/月 — aligns with 平均月收入…元/月 style copy.

    Two decimal places, matching the canonical currency granularity: Guardian
    compares the displayed number against the exact Decimal identity, so the
    rendering must not round away precision the identity keeps.
    """
    return f"{base} {amount:,.2f}/月"


def _display_currency_amount(amount: Decimal, currency: str) -> str:
    return f"{amount:,.2f} {currency}"


def _display_percent(value: Decimal, *, decimal_places: int = 1) -> str:
    return f"{value:.{decimal_places}f}%"


def _clean_metadata(raw: dict[str, Any]) -> dict[str, str]:
    return {
        key: value.strip()
        for key, value in raw.items()
        if isinstance(value, str) and value.strip()
    }


def _nested_report(payload: dict[str, Any]) -> dict[str, Any] | None:
    report = payload.get("report")
    return report if isinstance(report, dict) else None


def _metrics_payload(
    payload: dict[str, Any],
) -> tuple[dict[str, Any] | None, str]:
    metrics = payload.get("metrics")
    if isinstance(metrics, dict):
        return metrics, "metrics"
    report = _nested_report(payload)
    nested_metrics = report.get("metrics") if isinstance(report, dict) else None
    if isinstance(nested_metrics, dict):
        return nested_metrics, "report.metrics"
    return None, "metrics"


def _meta_payload(payload: dict[str, Any]) -> dict[str, Any]:
    meta = payload.get("meta")
    if isinstance(meta, dict):
        return meta
    report = _nested_report(payload)
    nested_meta = report.get("meta") if isinstance(report, dict) else None
    return nested_meta if isinstance(nested_meta, dict) else {}


def _section_payload_with_locator(
    payload: dict[str, Any], key: str
) -> tuple[dict[str, Any] | None, str]:
    """Return ``payload[key]`` or ``payload['report'][key]`` when the tool wraps
    its model dump under ``"report"`` (e.g. ``quant_simulate_spending_impl``).
    """
    direct = payload.get(key)
    if isinstance(direct, dict):
        return direct, key
    report = _nested_report(payload)
    if isinstance(report, dict):
        nested = report.get(key)
        if isinstance(nested, dict):
            return nested, f"report.{key}"
    return None, key


def _section_payload(payload: dict[str, Any], key: str) -> dict[str, Any] | None:
    return _section_payload_with_locator(payload, key)[0]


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


def _append_period_comparison_evidence(
    rows: list[dict[str, Any]],
    breakdown: dict[str, Any],
    *,
    total_key: str,
    total_locator: str,
    metric_id: str,
    quantity_measure: str,
    metric_label: str,
    currency: str,
    api_endpoint: str,
) -> None:
    comparison = breakdown.get("comparison")
    if not isinstance(comparison, dict):
        return

    current_start = str(comparison.get("current_start_date") or "").strip()
    current_end = str(comparison.get("current_end_date") or "").strip()
    previous_start = str(comparison.get("previous_start_date") or "").strip()
    previous_end = str(comparison.get("previous_end_date") or "").strip()
    exact_bounds = (current_start, current_end, previous_start, previous_end)
    if not all(exact_bounds):
        return
    if (
        current_start != str(breakdown.get("start_date") or "").strip()
        or current_end != str(breakdown.get("end_date") or "").strip()
    ):
        return

    current_total = _coerce_decimal(breakdown.get(total_key))
    previous_total = _coerce_decimal(comparison.get("prev_total"))
    change_amount = _coerce_decimal(comparison.get("change_amount"))
    change_percentage = _coerce_decimal(comparison.get("change_pct"))
    if current_total is None or previous_total is None or change_amount is None:
        return

    comparison_locator = total_locator.rsplit(".", 1)[0] + ".comparison"
    comparison_mode = str(comparison.get("compare_to") or "").strip()
    comparison_period_id = (
        f"{current_start}/{current_end}::vs::{previous_start}/{previous_end}"
    )
    common_metadata = _clean_metadata(
        {
            "comparison_mode": comparison_mode,
            "current_period_start_date": current_start,
            "current_period_end_date": current_end,
            "previous_period_start_date": previous_start,
            "previous_period_end_date": previous_end,
            "period_id": comparison_period_id,
            "aggregation": "sum",
            "scope_relation": "comparison",
        }
    )
    previous_total_locator = f"{comparison_locator}.prev_total"

    rows.append(
        {
            "source": "quant",
            "kind": "metric",
            "label": f"Previous Total {metric_label}",
            "numeric_value": previous_total,
            "display_value": _display_currency_amount(previous_total, currency),
            "unit": "currency",
            "currency": currency,
            "scope": "user_financial",
            "locator": previous_total_locator,
            "api_endpoint": api_endpoint,
            "group": f"{metric_id}_comparison",
            "measure": quantity_measure,
            "metric_id": metric_id,
            "period_id": f"{previous_start}/{previous_end}",
            "aggregation": "sum",
            "metadata": {
                "metric_type": metric_id,
                "period": f"{previous_start}_to_{previous_end}",
                "period_start_date": previous_start,
                "period_end_date": previous_end,
                "comparison_mode": comparison_mode,
                "aggregation": "sum",
            },
        }
    )
    rows.append(
        {
            "source": "calc",
            "kind": "derived",
            "label": f"{metric_label} Change",
            "numeric_value": change_amount,
            "display_value": _display_currency_amount(change_amount, currency),
            "unit": "currency",
            "currency": currency,
            "scope": "derived",
            "locator": f"{comparison_locator}.change_amount",
            "api_endpoint": api_endpoint,
            "group": f"{metric_id}_comparison",
            "measure": quantity_measure,
            "metric_id": f"{metric_id}_change_amount",
            "period_id": comparison_period_id,
            "aggregation": "sum",
            "metadata": {
                "metric_type": f"{metric_id}_change_amount",
                **common_metadata,
            },
            "derivation": {
                "expression": "x0 - x1",
                "evaluator_version": "decimal-expression-v1",
                "inputs": (
                    {"locator": total_locator},
                    {"locator": previous_total_locator},
                ),
            },
        }
    )
    if previous_total <= 0 or change_percentage is None:
        return
    rows.append(
        {
            "source": "calc",
            "kind": "derived",
            "label": f"{metric_label} Change Rate",
            "numeric_value": change_percentage,
            "display_value": _display_percent(
                change_percentage,
                decimal_places=2,
            ),
            "unit": "percent",
            "scope": "derived",
            "locator": f"{comparison_locator}.change_pct",
            "api_endpoint": api_endpoint,
            "group": f"{metric_id}_comparison",
            "metric_id": f"{metric_id}_change_percentage",
            "period_id": comparison_period_id,
            "aggregation": "sum",
            "metadata": {
                "metric_type": f"{metric_id}_change_percentage",
                **common_metadata,
            },
            "derivation": {
                "expression": "round((x0 - x1) / x1 * 100, 2)",
                "evaluator_version": "decimal-expression-v1",
                "inputs": (
                    {"locator": total_locator},
                    {"locator": previous_total_locator},
                ),
            },
        }
    )


def _append_cash_flow_evidence(
    rows: list[dict[str, Any]],
    payload: dict[str, Any],
    *,
    base_currency_hint: str,
) -> None:
    cash_flow = payload.get("cash_flow")
    if not isinstance(cash_flow, list):
        return
    currency = (
        str(payload.get("reporting_currency") or base_currency_hint).strip().upper()
    )
    for index, item in enumerate(cash_flow[:_MAX_CASH_FLOW_PERIOD_EVIDENCE]):
        if not isinstance(item, dict):
            continue
        period = str(item.get("period") or "").strip()
        income = _coerce_decimal(item.get("income"))
        expense = _coerce_decimal(item.get("expense"))
        net = _coerce_decimal(item.get("net"))
        if not period or income is None or expense is None:
            continue
        common = {
            "api_endpoint": "ledger_sql/get_monthly_cashflow",
            "temporal_scope": period,
            "period_id": period,
            "aggregation": "sum",
            "entity_scope": f"cash_flow_period:{period}",
            "raw_fields": [period],
        }
        income_locator = f"cash_flow.{index}.income"
        expense_locator = f"cash_flow.{index}.expense"
        rows.extend(
            (
                {
                    "source": "quant",
                    "kind": "metric",
                    "label": f"Monthly Income: {period}",
                    "numeric_value": income,
                    "display_value": _display_currency_amount(income, currency),
                    "unit": "currency",
                    "currency": currency,
                    "scope": "user_financial",
                    "locator": income_locator,
                    "group": "monthly_cash_flow",
                    "measure": "cash_flow_amount",
                    "metric_id": "monthly_income",
                    "metadata": {
                        "metric_type": "monthly_income",
                        "period": period,
                        "is_partial": str(bool(item.get("is_partial"))).lower(),
                    },
                    **common,
                },
                {
                    "source": "quant",
                    "kind": "metric",
                    "label": f"Monthly Expense: {period}",
                    "numeric_value": expense,
                    "display_value": _display_currency_amount(expense, currency),
                    "unit": "currency",
                    "currency": currency,
                    "scope": "user_financial",
                    "locator": expense_locator,
                    "group": "monthly_cash_flow",
                    "measure": "cash_flow_amount",
                    "metric_id": "monthly_expense",
                    "metadata": {
                        "metric_type": "monthly_expense",
                        "period": period,
                        "is_partial": str(bool(item.get("is_partial"))).lower(),
                    },
                    **common,
                },
            )
        )
        if net is not None and net.quantize(Decimal("0.01")) == (
            income - expense
        ).quantize(Decimal("0.01")):
            rows.append(
                {
                    "source": "calc",
                    "kind": "derived",
                    "label": f"Monthly Net Cash Flow: {period}",
                    "numeric_value": net,
                    "display_value": _display_currency_amount(net, currency),
                    "unit": "currency",
                    "currency": currency,
                    "scope": "derived",
                    "locator": f"cash_flow.{index}.net",
                    "group": "monthly_cash_flow",
                    "measure": "cash_flow_amount",
                    "metric_id": "monthly_net_cash_flow",
                    "metadata": {
                        "metric_type": "monthly_net_cash_flow",
                        "period": period,
                        "is_partial": str(bool(item.get("is_partial"))).lower(),
                    },
                    "derivation": {
                        "expression": "x0 - x1",
                        "evaluator_version": "decimal-expression-v1",
                        "inputs": (
                            {"locator": income_locator},
                            {"locator": expense_locator},
                        ),
                    },
                    **common,
                }
            )

    summary = payload.get("cash_flow_summary")
    if not isinstance(summary, dict):
        return
    window = payload.get("cash_flow_window")
    window_map = window if isinstance(window, dict) else {}
    start = str(window_map.get("start_date") or "").strip()
    end = str(window_map.get("end_date") or "").strip()
    period_id = f"{start}/{end}" if start and end else "cash_flow_window"
    income_total = _coerce_decimal(summary.get("income_total"))
    expense_total = _coerce_decimal(summary.get("expense_total"))
    net_total = _coerce_decimal(summary.get("net_total"))
    if income_total is None or expense_total is None:
        return
    summary_common = {
        "api_endpoint": "ledger_sql/get_monthly_cashflow",
        "temporal_scope": period_id,
        "period_id": period_id,
        "aggregation": "sum",
        "entity_scope": "cash_flow_window",
    }
    income_total_locator = "cash_flow_summary.income_total"
    expense_total_locator = "cash_flow_summary.expense_total"
    rows.extend(
        (
            {
                "source": "quant",
                "kind": "metric",
                "label": "Cash Flow Window Income",
                "numeric_value": income_total,
                "display_value": _display_currency_amount(income_total, currency),
                "unit": "currency",
                "currency": currency,
                "scope": "user_financial",
                "locator": income_total_locator,
                "group": "cash_flow_summary",
                "measure": "cash_flow_amount",
                "metric_id": "cash_flow_income_total",
                **summary_common,
            },
            {
                "source": "quant",
                "kind": "metric",
                "label": "Cash Flow Window Expense",
                "numeric_value": expense_total,
                "display_value": _display_currency_amount(expense_total, currency),
                "unit": "currency",
                "currency": currency,
                "scope": "user_financial",
                "locator": expense_total_locator,
                "group": "cash_flow_summary",
                "measure": "cash_flow_amount",
                "metric_id": "cash_flow_expense_total",
                **summary_common,
            },
        )
    )
    if net_total is not None and net_total.quantize(Decimal("0.01")) == (
        income_total - expense_total
    ).quantize(Decimal("0.01")):
        rows.append(
            {
                "source": "calc",
                "kind": "derived",
                "label": "Cash Flow Window Net",
                "numeric_value": net_total,
                "display_value": _display_currency_amount(net_total, currency),
                "unit": "currency",
                "currency": currency,
                "scope": "derived",
                "locator": "cash_flow_summary.net_total",
                "group": "cash_flow_summary",
                "measure": "cash_flow_amount",
                "metric_id": "cash_flow_net_total",
                "derivation": {
                    "expression": "x0 - x1",
                    "evaluator_version": "decimal-expression-v1",
                    "inputs": (
                        {"locator": income_total_locator},
                        {"locator": expense_total_locator},
                    ),
                },
                **summary_common,
            }
        )


def _append_income_breakdown_evidence(
    rows: list[dict[str, Any]],
    breakdown: dict[str, Any],
    *,
    base_currency_hint: str,
) -> None:
    currency = str(breakdown.get("currency") or base_currency_hint)
    period = str(breakdown.get("period") or "").strip()
    period_start_date = str(breakdown.get("start_date") or "").strip()
    period_end_date = str(breakdown.get("end_date") or "").strip()
    total_income = _coerce_decimal(breakdown.get("total_income"))
    period_metadata = _clean_metadata(
        {
            "period": period,
            "period_start_date": period_start_date,
            "period_end_date": period_end_date,
        }
    )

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
                "scope": "user_financial",
                "locator": "income_breakdown.total_income",
                "api_endpoint": "ledger_sql/get_income_by_period",
                "group": "income_total",
                "measure": "income_amount",
                "metric_id": "income_total",
                "aggregation": "sum",
                "metadata": {
                    "metric_type": "income_total",
                    "aggregation": "sum",
                    **period_metadata,
                },
            }
        )

    _append_period_comparison_evidence(
        rows,
        breakdown,
        total_key="total_income",
        total_locator="income_breakdown.total_income",
        metric_id="income_total",
        quantity_measure="income_amount",
        metric_label="Income",
        currency=currency,
        api_endpoint="ledger_sql/get_income_by_period",
    )

    sources = breakdown.get("sources") or []
    if not isinstance(sources, list):
        sources = []

    for item in sources[:_MAX_INCOME_SOURCE_EVIDENCE]:
        if not isinstance(item, dict):
            continue
        src_name = str(
            item.get("name") or item.get("source") or item.get("label") or "Source"
        ).strip()
        amt = _coerce_decimal(item.get("amount"))
        if amt is None:
            continue
        category_id = str(item.get("category_id") or "").strip()
        category_path = str(item.get("path") or src_name).strip()
        record_key = category_id or category_path or src_name
        source_locator = f"income_breakdown.sources.{record_key}"

        rows.append(
            {
                "source": "quant",
                "kind": "metric",
                "label": f"Income: {src_name}" if src_name else "Income source",
                "numeric_value": amt,
                "display_value": _display_currency_amount(amt, currency),
                "unit": "currency",
                "currency": currency,
                "scope": "user_financial",
                "locator": f"{source_locator}.amount",
                "raw_fields": item,
                "api_endpoint": "ledger_sql/get_income_by_period",
                "group": "income_source",
                "measure": "income_amount",
                "metric_id": "income_source",
                "metadata": {
                    "metric_type": "income_source",
                    "source_name": src_name,
                    "category_id": category_id,
                    "root_category_id": item.get("root_category_id"),
                    "category_path": category_path,
                    "category_view": item.get("category_view"),
                    "source_record_key": record_key,
                    "raw_fields_binding": "source_record",
                    **period_metadata,
                },
            }
        )

        if total_income is not None and total_income > 0:
            share = ((amt / total_income) * 100).quantize(Decimal("0.1"))
            rows.append(
                {
                    "source": "calc",
                    "kind": "derived",
                    "label": f"Income Share: {src_name}"
                    if src_name
                    else "Income Share",
                    "numeric_value": share,
                    "display_value": _display_percent(share),
                    "unit": "percent",
                    "scope": "derived",
                    "locator": f"{source_locator}.share_pct",
                    "calculation_method": (
                        f"{src_name} / total income"
                        + (f" ({period})" if period else "")
                    ),
                    "group": "income_share",
                    "metadata": {
                        "metric_type": "income_share",
                        "source_name": src_name,
                        "category_id": category_id,
                        "root_category_id": item.get("root_category_id"),
                        "category_path": category_path,
                        "category_view": item.get("category_view"),
                        **period_metadata,
                    },
                    "derivation": {
                        "expression": "round(x0 / x1 * 100, 1)",
                        "evaluator_version": "decimal-expression-v1",
                        "inputs": (
                            {"locator": f"{source_locator}.amount"},
                            {"locator": "income_breakdown.total_income"},
                        ),
                    },
                }
            )

    trend = breakdown.get("trend") or []
    if not isinstance(trend, list):
        return

    for index, item in enumerate(trend[:_MAX_INCOME_SOURCE_EVIDENCE]):
        if not isinstance(item, dict):
            continue
        trend_period = str(item.get("period") or "").strip()
        amount = _coerce_decimal(item.get("amount"))
        if not trend_period or amount is None:
            continue
        rows.append(
            {
                "source": "quant",
                "kind": "metric",
                "label": f"Monthly Income: {trend_period}",
                "numeric_value": amount,
                "display_value": _display_currency_amount(amount, currency),
                "unit": "currency",
                "currency": currency,
                "scope": "user_financial",
                "locator": f"income_breakdown.trend.{index}.amount",
                "raw_fields": [trend_period],
                "api_endpoint": "ledger_sql/get_income_by_period",
                "group": "income_trend",
                "temporal_scope": trend_period,
                "measure": "income_amount",
                "metric_id": "monthly_income",
                "metadata": {
                    "metric_type": "monthly_income",
                    "period": trend_period,
                    "group_by": "month",
                },
            }
        )


def _append_expense_category_comparison_evidence(
    rows: list[dict[str, Any]],
    breakdown: dict[str, Any],
    *,
    currency: str,
) -> None:
    comparison = breakdown.get("comparison")
    if not isinstance(comparison, dict):
        return
    categories = comparison.get("categories")
    if not isinstance(categories, list):
        return
    current_start = str(comparison.get("current_start_date") or "").strip()
    current_end = str(comparison.get("current_end_date") or "").strip()
    previous_start = str(comparison.get("previous_start_date") or "").strip()
    previous_end = str(comparison.get("previous_end_date") or "").strip()
    if not all((current_start, current_end, previous_start, previous_end)):
        return
    current_period = f"{current_start}/{current_end}"
    previous_period = f"{previous_start}/{previous_end}"
    comparison_period = f"{current_period}::vs::{previous_period}"
    previous_total_locator = "expense_breakdown.comparison.prev_total"
    for index, item in enumerate(categories[:_MAX_CATEGORY_COMPARISON_EVIDENCE]):
        if not isinstance(item, dict):
            continue
        category_name = str(item.get("name") or item.get("path") or "").strip()
        category_id = str(item.get("category_id") or "").strip()
        category_key = category_id or str(item.get("path") or index).strip()
        if not category_name or not category_key:
            continue
        current_amount = _coerce_decimal(item.get("current_amount"))
        previous_amount = _coerce_decimal(item.get("previous_amount"))
        change_amount = _coerce_decimal(item.get("change_amount"))
        change_percentage = _coerce_decimal(item.get("change_pct"))
        previous_share = _coerce_decimal(item.get("previous_percentage"))
        if current_amount is None or previous_amount is None or change_amount is None:
            continue
        base_locator = f"expense_breakdown.comparison.categories.{category_key}"
        current_locator = f"expense_breakdown.categories.{category_key}.amount"
        previous_locator = f"{base_locator}.previous_amount"
        entity_scope = f"category:{category_id or category_key}"
        metadata = _clean_metadata(
            {
                "category": category_name,
                "category_id": category_id,
                "category_path": item.get("path"),
                "category_view": item.get("category_view"),
                "scope_relation": "comparison",
            }
        )
        rows.extend(
            (
                {
                    "source": "quant",
                    "kind": "metric",
                    "label": f"Previous Category Expense: {category_name}",
                    "numeric_value": previous_amount,
                    "display_value": _display_currency_amount(
                        previous_amount,
                        currency,
                    ),
                    "unit": "currency",
                    "currency": currency,
                    "scope": "user_financial",
                    "locator": previous_locator,
                    "api_endpoint": "ledger_sql/get_expenses_by_period",
                    "group": "expense_category_comparison",
                    "temporal_scope": previous_period,
                    "period_id": previous_period,
                    "entity_scope": entity_scope,
                    "measure": "expense_amount",
                    "metric_id": "expense_category_total",
                    "aggregation": "sum",
                    "metadata": metadata,
                },
                {
                    "source": "calc",
                    "kind": "derived",
                    "label": f"Category Expense Change: {category_name}",
                    "numeric_value": change_amount,
                    "display_value": _display_currency_amount(
                        change_amount,
                        currency,
                    ),
                    "unit": "currency",
                    "currency": currency,
                    "scope": "derived",
                    "locator": f"{base_locator}.change_amount",
                    "api_endpoint": "ledger_sql/get_expenses_by_period",
                    "group": "expense_category_comparison",
                    "period_id": comparison_period,
                    "entity_scope": entity_scope,
                    "measure": "expense_amount",
                    "metric_id": "expense_category_change",
                    "aggregation": "sum",
                    "metadata": metadata,
                    "derivation": {
                        "expression": "x0 - x1",
                        "evaluator_version": "decimal-expression-v1",
                        "inputs": (
                            {"locator": current_locator},
                            {"locator": previous_locator},
                        ),
                    },
                },
            )
        )
        if previous_amount > 0 and change_percentage is not None:
            rows.append(
                {
                    "source": "calc",
                    "kind": "derived",
                    "label": f"Category Expense Change Rate: {category_name}",
                    "numeric_value": change_percentage,
                    "display_value": _display_percent(
                        change_percentage,
                        decimal_places=2,
                    ),
                    "unit": "percent",
                    "scope": "derived",
                    "locator": f"{base_locator}.change_pct",
                    "api_endpoint": "ledger_sql/get_expenses_by_period",
                    "group": "expense_category_comparison",
                    "period_id": comparison_period,
                    "entity_scope": entity_scope,
                    "measure": "expense_category_change_rate",
                    "metric_id": "expense_category_change_rate",
                    "aggregation": "sum",
                    "metadata": metadata,
                    "derivation": {
                        "expression": "round((x0 - x1) / x1 * 100, 2)",
                        "evaluator_version": "decimal-expression-v1",
                        "inputs": (
                            {"locator": current_locator},
                            {"locator": previous_locator},
                        ),
                    },
                }
            )
        if previous_share is None:
            continue
        previous_share_locator = f"{base_locator}.previous_percentage"
        rows.append(
            {
                "source": "calc",
                "kind": "derived",
                "label": f"Previous Expense Share: {category_name}",
                "numeric_value": previous_share,
                "display_value": _display_percent(
                    previous_share,
                    decimal_places=2,
                ),
                "unit": "percent",
                "scope": "derived",
                "locator": previous_share_locator,
                "api_endpoint": "ledger_sql/get_expenses_by_period",
                "group": "expense_category_comparison",
                "period_id": previous_period,
                "entity_scope": entity_scope,
                "measure": "expense_category_share",
                "metric_id": "expense_category_share",
                "metadata": metadata,
                "derivation": {
                    "expression": "round(x0 / x1 * 100, 2)",
                    "evaluator_version": "decimal-expression-v1",
                    "inputs": (
                        {"locator": previous_locator},
                        {"locator": previous_total_locator},
                    ),
                },
            }
        )


def _append_expense_breakdown_evidence(
    rows: list[dict[str, Any]],
    breakdown: dict[str, Any],
    *,
    base_currency_hint: str,
) -> None:
    currency = str(breakdown.get("currency") or base_currency_hint)
    period = str(breakdown.get("period") or "").strip()
    period_start_date = str(breakdown.get("start_date") or "").strip()
    period_end_date = str(breakdown.get("end_date") or "").strip()
    total_expense = _coerce_decimal(breakdown.get("total_expense"))
    filters = (
        breakdown.get("filters") if isinstance(breakdown.get("filters"), dict) else {}
    )
    filter_categories = filters.get("categories") if isinstance(filters, dict) else None
    category_context = ""
    if isinstance(filter_categories, list):
        labels = [
            str(value).strip() for value in filter_categories if str(value).strip()
        ]
        category_context = ", ".join(labels)

    context_parts: list[str] = []
    if period:
        context_parts.append(f"period={period}")
    if category_context:
        context_parts.append(f"categories={category_context}")
    group_by = filters.get("group_by") if isinstance(filters, dict) else None
    if isinstance(group_by, str) and group_by.strip():
        context_parts.append(f"group_by={group_by.strip()}")
    calculation_context = "; ".join(context_parts)

    if total_expense is not None:
        total_evidence = {
            "source": "quant",
            "kind": "metric",
            "label": "Total Expense",
            "numeric_value": total_expense,
            "display_value": _display_currency_amount(total_expense, currency),
            "unit": "currency",
            "currency": currency,
            "scope": "user_financial",
            "locator": "expense_breakdown.total_expense",
            "api_endpoint": "ledger_sql/get_expenses_by_period",
            "group": "expense_total",
            "measure": "expense_amount",
            "metric_id": "expense_total",
            "aggregation": "sum",
            "metadata": _clean_metadata(
                {
                    "metric_type": "expense_total",
                    "aggregation": "sum",
                    "period": period,
                    "period_start_date": period_start_date,
                    "period_end_date": period_end_date,
                    "categories": category_context,
                    "group_by": str(group_by or ""),
                }
            ),
        }
        if calculation_context:
            total_evidence["calculation_method"] = calculation_context
        rows.append(total_evidence)

    _append_period_comparison_evidence(
        rows,
        breakdown,
        total_key="total_expense",
        total_locator="expense_breakdown.total_expense",
        metric_id="expense_total",
        quantity_measure="expense_amount",
        metric_label="Expense",
        currency=currency,
        api_endpoint="ledger_sql/get_expenses_by_period",
    )
    _append_expense_category_comparison_evidence(
        rows,
        breakdown,
        currency=currency,
    )

    categories = breakdown.get("categories") or []
    if not isinstance(categories, list):
        categories = []

    for item in categories[:_MAX_TOP_EXPENSE_EVIDENCE]:
        if not isinstance(item, dict):
            continue
        cat_name = str(
            item.get("name") or item.get("category") or item.get("label") or "Category"
        ).strip()
        amt = _coerce_decimal(item.get("amount"))
        if amt is None:
            continue
        category_id = str(item.get("category_id") or "").strip()
        category_path = str(item.get("path") or cat_name).strip()
        record_key = category_id or category_path or cat_name
        category_locator = f"expense_breakdown.categories.{record_key}"

        rows.append(
            {
                "source": "quant",
                "kind": "metric",
                "label": f"Expense: {cat_name}" if cat_name else "Expense category",
                "numeric_value": amt,
                "display_value": _display_currency_amount(amt, currency),
                "unit": "currency",
                "currency": currency,
                "scope": "user_financial",
                "locator": f"{category_locator}.amount",
                "raw_fields": item,
                "api_endpoint": "ledger_sql/get_expenses_by_period",
                "group": "expense_category",
                "temporal_scope": period,
                "period_id": period,
                "entity_scope": f"category:{category_id or record_key}",
                "measure": "expense_amount",
                "metric_id": "expense_category_total",
                "aggregation": "sum",
                "metadata": _clean_metadata(
                    {
                        "metric_type": "expense_category",
                        "period": period,
                        "period_start_date": period_start_date,
                        "period_end_date": period_end_date,
                        "category": cat_name,
                        "category_id": category_id,
                        "root_category_id": item.get("root_category_id"),
                        "category_path": category_path,
                        "category_view": item.get("category_view"),
                        "categories": category_context,
                        "source_record_key": record_key,
                        "raw_fields_binding": "source_record",
                    }
                ),
            }
        )

        if total_expense is not None and total_expense > 0:
            share = ((amt / total_expense) * 100).quantize(Decimal("0.1"))
            rows.append(
                {
                    "source": "calc",
                    "kind": "derived",
                    "label": f"Expense Share: {cat_name}"
                    if cat_name
                    else "Expense Share",
                    "numeric_value": share,
                    "display_value": _display_percent(share),
                    "unit": "percent",
                    "scope": "derived",
                    "locator": f"{category_locator}.share_pct",
                    "calculation_method": (
                        f"{cat_name} / total expense"
                        + (f" ({period})" if period else "")
                    ),
                    "group": "expense_share",
                    "metadata": _clean_metadata(
                        {
                            "metric_type": "expense_share",
                            "period": period,
                            "period_start_date": period_start_date,
                            "period_end_date": period_end_date,
                            "category": cat_name,
                            "category_id": category_id,
                            "root_category_id": item.get("root_category_id"),
                            "category_path": category_path,
                            "category_view": item.get("category_view"),
                            "categories": category_context,
                        }
                    ),
                    "derivation": {
                        "expression": "round(x0 / x1 * 100, 1)",
                        "evaluator_version": "decimal-expression-v1",
                        "inputs": (
                            {"locator": f"{category_locator}.amount"},
                            {"locator": "expense_breakdown.total_expense"},
                        ),
                    },
                }
            )

    trend = breakdown.get("trend") or []
    if not isinstance(trend, list):
        return

    for i, item in enumerate(trend[:_MAX_TOP_EXPENSE_EVIDENCE]):
        if not isinstance(item, dict):
            continue
        trend_period = str(item.get("period") or "").strip()
        amt = _coerce_decimal(item.get("amount"))
        if not trend_period or amt is None:
            continue
        label = f"Monthly Expense: {trend_period}"
        raw_fields = [trend_period]
        if category_context:
            label = f"{label} ({category_context})"
            raw_fields = [category_context, trend_period]
        rows.append(
            {
                "source": "quant",
                "kind": "metric",
                "label": label,
                "numeric_value": amt,
                "display_value": _display_currency_amount(amt, currency),
                "unit": "currency",
                "currency": currency,
                "scope": "user_financial",
                "locator": f"expense_breakdown.trend.{i}.amount",
                "raw_fields": raw_fields,
                "api_endpoint": "ledger_sql/get_expenses_by_period",
                "group": "expense_trend",
                "temporal_scope": trend_period,
                "measure": "expense_amount",
                "metric_id": "monthly_expense",
                "metadata": _clean_metadata(
                    {
                        "metric_type": "monthly_expense",
                        "period": trend_period,
                        "category": category_context,
                        "categories": category_context,
                        "group_by": str(group_by or ""),
                    }
                ),
            }
        )


def _append_budget_diagnostic_evidence(
    rows: list[dict[str, Any]],
    diagnostics: dict[str, Any],
    *,
    base_currency_hint: str,
) -> None:
    currency = str(diagnostics.get("currency") or base_currency_hint)
    period = str(diagnostics.get("period") or "").strip()
    period_metadata = _clean_metadata({"period": period})
    categories = diagnostics.get("categories") or []
    if not isinstance(categories, list):
        return

    summary = diagnostics.get("cash_flow_summary")
    if isinstance(summary, dict):
        for key, label in (
            ("average_income", "Budget Avg Income"),
            ("average_expense", "Budget Avg Expense"),
            ("average_net", "Budget Avg Net Flow"),
        ):
            value = _coerce_decimal(summary.get(key))
            if value is None:
                continue
            rows.append(
                {
                    "source": "quant",
                    "kind": "metric",
                    "label": label,
                    "numeric_value": value,
                    "display_value": _display_currency_amount(value, currency),
                    "unit": "currency",
                    "currency": currency,
                    "scope": "user_financial",
                    "locator": f"budget_diagnostics.cash_flow_summary.{key}",
                    "api_endpoint": "ledger_sql/get_budget_category_diagnostics",
                    "group": "budget_cashflow",
                    "metadata": {
                        "metric_type": f"budget_{key}",
                        **period_metadata,
                    },
                    "temporal_scope": period or None,
                    "entity_scope": "budget_diagnostics",
                    "measure": f"budget_{key}",
                }
            )

    for i, item in enumerate(categories[:_MAX_TOP_EXPENSE_EVIDENCE]):
        if not isinstance(item, dict):
            continue
        cat_name = str(item.get("category") or item.get("name") or "").strip()
        category_id = str(item.get("category_id") or "").strip()
        entity_scope = f"category:{category_id}" if category_id else f"diagnostic:{i}"
        source_record_key = category_id or None
        category_locator = f"budget_diagnostics.categories.{category_id or i}"
        avg = _coerce_decimal(item.get("average"))
        category_type = str(item.get("category_type") or "").strip()
        active_months = _coerce_int(item.get("active_months"))
        zero_months = _coerce_int(item.get("zero_months"))
        context_parts = []
        if period:
            context_parts.append(f"period={period}")
        if category_type:
            context_parts.append(f"category_type={category_type}")
        if active_months is not None:
            context_parts.append(f"active_months={active_months}")
        if zero_months is not None:
            context_parts.append(f"zero_months={zero_months}")
        if category_type:
            rows.append(
                {
                    "source": "quant",
                    "kind": "context",
                    "label": f"Budget type: {cat_name}" if cat_name else "Budget type",
                    "display_value": category_type,
                    "scope": "user_financial",
                    "locator": f"{category_locator}.category_type",
                    "api_endpoint": "ledger_sql/get_budget_category_diagnostics",
                    "calculation_method": "; ".join(context_parts),
                    "group": "budget_category_classification",
                    "metadata": {
                        "metric_type": "budget_category_classification",
                        "category": cat_name,
                        "category_id": category_id or None,
                        "source_record_key": source_record_key,
                        "entity_scope": entity_scope,
                        "classification_basis": item.get("classification_basis"),
                        **period_metadata,
                    },
                    "temporal_scope": period or None,
                    "entity_scope": entity_scope,
                    "measure": "budget_category_classification",
                }
            )
        if avg is not None:
            rows.append(
                {
                    "source": "quant",
                    "kind": "metric",
                    "label": f"Budget Avg: {cat_name}" if cat_name else "Budget Avg",
                    "numeric_value": avg,
                    "display_value": _display_currency_amount(avg, currency),
                    "unit": "currency",
                    "currency": currency,
                    "scope": "user_financial",
                    "locator": f"{category_locator}.average",
                    "raw_fields": [cat_name] if cat_name else [],
                    "api_endpoint": "ledger_sql/get_budget_category_diagnostics",
                    "calculation_method": "; ".join(context_parts),
                    "group": "budget_category",
                    "metadata": {
                        "metric_type": "budget_category_average",
                        "category": cat_name,
                        "category_id": category_id or None,
                        "source_record_key": source_record_key,
                        **period_metadata,
                    },
                    "temporal_scope": period or None,
                    "entity_scope": entity_scope,
                    "measure": "budget_category_average",
                }
            )
        for key, label in (
            ("p75", "Budget P75"),
            ("p90", "Budget P90"),
            ("p95", "Budget P95"),
            ("reserve_hint", "Budget Reserve Hint"),
        ):
            value = _coerce_decimal(item.get(key))
            if value is None:
                continue
            rows.append(
                {
                    "source": "quant",
                    "kind": "metric",
                    "label": f"{label}: {cat_name}" if cat_name else label,
                    "numeric_value": value,
                    "display_value": _display_currency_amount(value, currency),
                    "unit": "currency",
                    "currency": currency,
                    "scope": "user_financial",
                    "locator": f"{category_locator}.{key}",
                    "raw_fields": [cat_name] if cat_name else [],
                    "api_endpoint": "ledger_sql/get_budget_category_diagnostics",
                    "calculation_method": "; ".join(context_parts),
                    "group": "budget_category_distribution",
                    "metadata": {
                        "metric_type": f"budget_category_{key}",
                        "category": cat_name,
                        "category_id": category_id or None,
                        "source_record_key": source_record_key,
                        **period_metadata,
                    },
                    "temporal_scope": period or None,
                    "entity_scope": entity_scope,
                    "measure": f"budget_category_{key}",
                }
            )

        monthly_amounts = item.get("monthly_amounts")
        if not isinstance(monthly_amounts, dict):
            continue
        for month, amount in list(monthly_amounts.items())[:6]:
            value = _coerce_decimal(amount)
            month_label = str(month).strip()
            if value is None or not month_label:
                continue
            rows.append(
                {
                    "source": "quant",
                    "kind": "metric",
                    "label": (
                        f"Budget Monthly: {cat_name} {month_label}"
                        if cat_name
                        else f"Budget Monthly: {month_label}"
                    ),
                    "numeric_value": value,
                    "display_value": _display_currency_amount(value, currency),
                    "unit": "currency",
                    "currency": currency,
                    "scope": "user_financial",
                    "locator": f"{category_locator}.monthly_amounts.{month_label}",
                    "raw_fields": [cat_name, month_label]
                    if cat_name
                    else [month_label],
                    "api_endpoint": "ledger_sql/get_budget_category_diagnostics",
                    "group": "budget_category_monthly",
                    "metadata": {
                        "metric_type": "budget_category_monthly",
                        "category": cat_name,
                        "category_id": category_id or None,
                        # The leaf lives in a month-keyed value map, not a source
                        # record. Category identity remains stable in the locator
                        # and entity scope instead of claiming the map is a row.
                        "period": month_label,
                    },
                    "temporal_scope": month_label,
                    "entity_scope": entity_scope,
                    "measure": "budget_category_monthly",
                }
            )


def extract_quant_evidence(payload: dict[str, Any]) -> list[EvidenceObservation]:
    """
    Map quant-shaped payloads to structured attribution value candidates.

    Covers: burn rate, runway, savings rate, expense/income breakdowns, simulation,
    and risk assessment evidence.

    Balance evidence (net worth, total assets/liabilities) are handled by
    ``extract_balance_evidence`` (engine_evidence.py) via ``quant_get_balance``.
    Market data evidence are handled by ``extract_market_evidence`` (engine_evidence.py)
    via ``market_snapshot``.
    """
    rows: list[dict[str, Any]] = []
    health = payload.get("health")
    health_status = (
        str(health.get("status") or "").strip().lower()
        if isinstance(health, dict)
        else ""
    )
    if health_status in {"empty", "unavailable"}:
        return []
    metrics, metrics_locator = _metrics_payload(payload)
    meta = _meta_payload(payload)
    query_type = str(meta.get("query_type") or "").strip().lower()
    cash_flow_window_months = _coerce_int(
        meta.get("cash_flow_months")
        or meta.get("months")
        or meta.get("time_window_months")
    )
    income_breakdown = payload.get("income_breakdown")
    expense_breakdown = payload.get("expense_breakdown")
    budget_diagnostics = payload.get("budget_diagnostics")
    has_narrow_breakdown = (
        query_type in {"income_breakdown", "expense_breakdown"}
        or isinstance(income_breakdown, dict)
        or isinstance(expense_breakdown, dict)
    )
    is_cashflow_query = query_type == "cashflow"
    is_balance_query = query_type == "balance"
    skip_runway_metric = has_narrow_breakdown or is_cashflow_query or is_balance_query
    skip_burn_and_average_metrics = has_narrow_breakdown or is_balance_query
    query_scope = payload.get("query_scope")
    query_scope_currency = (
        query_scope.get("reporting_currency")
        if isinstance(query_scope, dict)
        else None
    )
    simulation, simulation_locator = _section_payload_with_locator(
        payload, "simulation"
    )
    simulation_currency = (
        simulation.get("reporting_currency")
        if isinstance(simulation, dict)
        else None
    )
    base_currency_hint = (
        str(
            payload.get("reporting_currency")
            or payload.get("currency")
            or query_scope_currency
            or simulation_currency
            or ""
        )
        .strip()
        .upper()
    )

    if isinstance(metrics, dict) and not has_narrow_breakdown:
        window = (
            cash_flow_window_months
            if cash_flow_window_months
            else _DEFAULT_DEEP_SCAN_WINDOW_MONTHS
        )
        cashflow_period = f"last_{window}_months"
        nw = metrics.get("net_worth")
        if isinstance(nw, dict):
            base = (
                str(nw.get("reporting_currency") or base_currency_hint).strip().upper()
            )
            base_currency_hint = base
            # Balance evidence (Net Worth, Total Assets, Total Liabilities, Liquidity
            # Coverage, Debt Quality Score) are now emitted exclusively by
            # extract_balance_evidence in engine_evidence.py via the
            # quant_get_balance tool.
            # deep_scan no longer duplicates them.
            fs = nw.get("financial_structure")
            if isinstance(fs, dict) and not skip_runway_metric:
                coverage = fs.get("liquidity_coverage")
                emergency_months = (
                    _coerce_decimal(coverage.get("months"))
                    if isinstance(coverage, dict)
                    and coverage.get("state") == "available"
                    else None
                )
                if emergency_months is not None:
                    rows.append(
                        {
                            "source": "calc",
                            "kind": "ratio",
                            "label": f"Zero-Income Emergency Coverage ({window}-mo)",
                            "numeric_value": emergency_months,
                            "display_value": _display_months_cn(emergency_months),
                            "unit": "months",
                            "scope": "derived",
                            "locator": (
                                f"{metrics_locator}.net_worth.financial_structure."
                                "liquidity_coverage.months"
                            ),
                            "calculation_method": (
                                "Liquid assets / avg monthly expenses; assumes "
                                "income stops."
                            ),
                        }
                    )

        sr = metrics.get("survival_runway")
        if isinstance(sr, dict) and not skip_runway_metric:
            months = _coerce_decimal(sr.get("months"))
            if months is not None:
                runway_label = f"Net-Burn Runway ({window}-mo)"
                runway_calc_method = (
                    f"Liquid assets / avg monthly net burn ({window}-mo cash flow)"
                )
                rows.append(
                    {
                        "source": "calc",
                        "kind": "ratio",
                        "label": runway_label,
                        "numeric_value": months,
                        "display_value": _display_runway_months_cn(months),
                        "unit": "months",
                        "scope": "derived",
                        "locator": f"{metrics_locator}.survival_runway.months",
                        "calculation_method": runway_calc_method,
                    }
                )

        br = metrics.get("burn_rate")
        if isinstance(br, dict) and not skip_burn_and_average_metrics:
            mean = _coerce_decimal(br.get("mean"))
            if mean is not None:
                rows.append(
                    {
                        "source": "quant",
                        "kind": "metric",
                        "label": "Burn Rate",
                        "numeric_value": mean,
                        "display_value": _display_currency_per_month_cn(
                            base_currency_hint, mean
                        ),
                        "unit": "currency",
                        "currency": base_currency_hint or None,
                        "scope": "user_financial",
                        "locator": f"{metrics_locator}.burn_rate.mean",
                        "raw_fields": ["avg_monthly_expense"],
                        "api_endpoint": "ledger_sql/get_monthly_cashflow",
                    }
                )

        ami = _coerce_decimal(metrics.get("avg_monthly_income"))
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
                    "scope": "user_financial",
                    "locator": f"{metrics_locator}.avg_monthly_income",
                    "api_endpoint": "ledger_sql/get_monthly_cashflow",
                    "group": "cashflow",
                    "metadata": {
                        "metric_type": "avg_monthly_income",
                        "period": cashflow_period,
                    },
                    "temporal_scope": cashflow_period,
                }
            )
        ame = _coerce_decimal(metrics.get("avg_monthly_expense"))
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
                    "scope": "user_financial",
                    "locator": f"{metrics_locator}.avg_monthly_expense",
                    "api_endpoint": "ledger_sql/get_monthly_cashflow",
                    "group": "cashflow",
                    "metadata": {
                        "metric_type": "avg_monthly_expense",
                        "period": cashflow_period,
                    },
                    "temporal_scope": cashflow_period,
                }
            )
        amnf = _coerce_decimal(metrics.get("avg_monthly_net_flow"))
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
                    "scope": "user_financial",
                    "locator": f"{metrics_locator}.avg_monthly_net_flow",
                    "api_endpoint": "ledger_sql/get_monthly_cashflow",
                    "group": "cashflow",
                    "metadata": {
                        "metric_type": "avg_monthly_net_flow",
                        "period": cashflow_period,
                    },
                    "temporal_scope": cashflow_period,
                }
            )
        sav = _coerce_decimal(metrics.get("savings_rate_percent"))
        if sav is not None:
            rows.append(
                {
                    "source": "calc",
                    "kind": "ratio",
                    "label": f"Savings Rate ({window}-mo)",
                    "numeric_value": sav,
                    "display_value": f"{sav:.1f}%",
                    "unit": "percent",
                    "scope": "derived",
                    "locator": f"{metrics_locator}.savings_rate_percent",
                    "calculation_method": (
                        f"avg net flow / avg income ({window}-mo ledger cash flow)"
                    ),
                    "group": "cashflow",
                    "metadata": {
                        "metric_type": "savings_rate",
                        "period": cashflow_period,
                    },
                    "temporal_scope": cashflow_period,
                }
            )

        top_exp = metrics.get("top_expenses") or []
        if isinstance(top_exp, list):
            for i, item in enumerate(top_exp[:_MAX_TOP_EXPENSE_EVIDENCE]):
                if not isinstance(item, dict):
                    continue
                cat_name = str(item.get("name") or "Category").strip()
                amt = _coerce_decimal(item.get("amount"))
                if amt is None:
                    continue
                currency = str(item.get("currency") or base_currency_hint).upper()
                rows.append(
                    {
                        "source": "quant",
                        "kind": "metric",
                        "label": f"Expense: {cat_name}"
                        if cat_name
                        else "Expense category",
                        "numeric_value": amt,
                        "display_value": f"{currency} {amt:,.2f}",
                        "unit": "currency",
                        "currency": currency,
                        "scope": "user_financial",
                        "locator": f"{metrics_locator}.top_expenses.{i}.amount",
                        "raw_fields": [cat_name] if cat_name else [],
                        "api_endpoint": "ledger_sql/get_expenses_by_period",
                        "group": "expense_category",
                        "metadata": _clean_metadata(
                            {
                                "metric_type": "expense_category",
                                "period_label": (
                                    "Last month"
                                    if window == 1
                                    else f"Last {window} months"
                                ),
                                "category": cat_name,
                                "category_id": item.get("category_id"),
                                "root_category_id": item.get("root_category_id"),
                                "category_view": item.get("category_view"),
                            }
                        ),
                    }
                )

        inc_sum = metrics.get("income_summary") or []
        if isinstance(inc_sum, list):
            for i, item in enumerate(inc_sum[:_MAX_INCOME_SOURCE_EVIDENCE]):
                if not isinstance(item, dict):
                    continue
                src_name = str(item.get("name") or "Source").strip()
                amt = _coerce_decimal(item.get("amount"))
                if amt is None:
                    continue
                currency = str(item.get("currency") or base_currency_hint).upper()
                rows.append(
                    {
                        "source": "quant",
                        "kind": "metric",
                        "label": f"Income: {src_name}" if src_name else "Income source",
                        "numeric_value": amt,
                        "display_value": f"{currency} {amt:,.2f}",
                        "unit": "currency",
                        "currency": currency,
                        "scope": "user_financial",
                        "locator": f"{metrics_locator}.income_summary.{i}.amount",
                        "raw_fields": [src_name] if src_name else [],
                        "api_endpoint": "ledger_sql/get_income_by_period",
                        "group": "income_source",
                    }
                )

        anomalies = metrics.get("anomalies")
        if isinstance(anomalies, dict):
            duplicate_groups = anomalies.get("duplicate_review_groups")
            if isinstance(duplicate_groups, list):
                for index, item in enumerate(duplicate_groups):
                    if (
                        not isinstance(item, dict)
                        or item.get("confidence_tier") != "high"
                    ):
                        continue
                    confidence = _coerce_decimal(item.get("confidence"))
                    if confidence is None:
                        continue
                    rows.append(
                        {
                            "source": "quant",
                            "kind": "metric",
                            "label": "High-confidence duplicate review group",
                            "numeric_value": confidence,
                            "display_value": f"{confidence * 100:.1f}% confidence",
                            "unit": "ratio",
                            "scope": "user_financial",
                            "locator": (
                                f"{metrics_locator}.anomalies.duplicate_review_groups."
                                f"{index}.confidence"
                            ),
                            "api_endpoint": "ledger_sql/duplicate_review_groups",
                            "group": "duplicate_review_group",
                            "metadata": _clean_metadata(
                                {
                                    "group_id": item.get("group_id"),
                                    "transaction_id": item.get(
                                        "canonical_transaction_id"
                                    ),
                                    "confidence_tier": item.get("confidence_tier"),
                                    "disposition": item.get("disposition"),
                                }
                            ),
                        }
                    )

    duplicate_scan = meta.get("duplicate_scan")
    if isinstance(duplicate_scan, dict):
        high_confidence_count = _coerce_decimal(
            duplicate_scan.get("high_confidence_group_count")
        )
        if high_confidence_count is not None:
            rows.append(
                {
                    "source": "quant",
                    "kind": "metric",
                    "label": "High-confidence duplicate group count",
                    "numeric_value": high_confidence_count,
                    "display_value": str(int(high_confidence_count)),
                    "unit": "count",
                    "scope": "user_financial",
                    "locator": "meta.duplicate_scan.high_confidence_group_count",
                    "api_endpoint": "ledger_sql/duplicate_review_groups",
                    "group": "duplicate_review_scan",
                }
            )

    _append_cash_flow_evidence(
        rows,
        payload,
        base_currency_hint=base_currency_hint,
    )

    if isinstance(income_breakdown, dict):
        _append_income_breakdown_evidence(
            rows,
            income_breakdown,
            base_currency_hint=base_currency_hint,
        )

    if isinstance(expense_breakdown, dict):
        _append_expense_breakdown_evidence(
            rows,
            expense_breakdown,
            base_currency_hint=base_currency_hint,
        )

    if isinstance(budget_diagnostics, dict):
        _append_budget_diagnostic_evidence(
            rows,
            budget_diagnostics,
            base_currency_hint=base_currency_hint,
        )

    sim = simulation
    if isinstance(sim, dict):
        simulation_currency = (
            str(sim.get("reporting_currency") or base_currency_hint).strip().upper()
        )
        lap = _coerce_decimal(sim.get("liquid_assets_pre"))
        if lap is not None:
            rows.append(
                {
                    "source": "quant",
                    "kind": "metric",
                    "label": "Liquid Assets (pre-spend)",
                    "numeric_value": lap,
                    "display_value": f"{simulation_currency} {lap:,.2f}".strip(),
                    "unit": "currency",
                    "currency": simulation_currency or None,
                    "scope": "user_financial",
                    "locator": f"{simulation_locator}.liquid_assets_pre",
                    "raw_fields": ["liquid_assets_pre"],
                    "api_endpoint": "quant_simulate_spending",
                }
            )
        lap_post = _coerce_decimal(sim.get("liquid_assets_post"))
        if lap_post is not None:
            rows.append(
                {
                    "source": "quant",
                    "kind": "metric",
                    "label": "Liquid Assets (post-spend)",
                    "numeric_value": lap_post,
                    "display_value": (f"{simulation_currency} {lap_post:,.2f}".strip()),
                    "unit": "currency",
                    "currency": simulation_currency or None,
                    "scope": "user_financial",
                    "locator": f"{simulation_locator}.liquid_assets_post",
                    "raw_fields": ["liquid_assets_post"],
                    "api_endpoint": "quant_simulate_spending",
                }
            )
        rp = sim.get("emergency_coverage_pre_months")
        if rp is not None and rp != "":
            months = _coerce_decimal(rp)
            if months is not None and not any(
                r.get("label") == "Emergency Coverage (Pre-Spend)" for r in rows
            ):
                rows.append(
                    {
                        "source": "calc",
                        "kind": "simulation",
                        "label": "Emergency Coverage (Pre-Spend)",
                        "numeric_value": months,
                        "display_value": _display_months_cn(months),
                        "unit": "months",
                        "scope": "derived",
                        "locator": (
                            f"{simulation_locator}.emergency_coverage_pre_months"
                        ),
                        "calculation_method": (
                            "Liquid assets / avg monthly expenses; assumes no income."
                        ),
                    }
                )

        proposed_amount = _coerce_decimal(sim.get("expense_reporting_amount"))
        reporting_currency = sim.get("reporting_currency") or base_currency_hint
        if isinstance(reporting_currency, str):
            reporting_currency = reporting_currency.strip().upper()
        else:
            reporting_currency = ""
        candidate_tag: str | None = None
        if proposed_amount is not None and proposed_amount > 0:
            candidate_tag = f"{reporting_currency} {proposed_amount:,.0f}"
            rows.append(
                {
                    "source": "calc",
                    "kind": "simulation",
                    "label": f"Proposed Spend ({candidate_tag})",
                    "numeric_value": proposed_amount,
                    "display_value": f"{reporting_currency} {proposed_amount:,.2f}",
                    "unit": "currency",
                    "currency": reporting_currency,
                    "scope": "derived",
                    "locator": f"{simulation_locator}.expense_reporting_amount",
                    "raw_fields": ["expense_reporting_amount"],
                    "api_endpoint": "quant_simulate_spending",
                    "calculation_method": (
                        "Candidate spend amount evaluated by quant_simulate_spending; "
                        "use this id to cite the recommended budget figure."
                    ),
                }
            )

        stable_pre = _coerce_months(sim.get("net_burn_runway_pre_months"))
        if stable_pre is not None and not any(
            r.get("label") == "Net-Burn Runway (Pre-Spend)" for r in rows
        ):
            rows.append(
                {
                    "source": "calc",
                    "kind": "simulation",
                    "label": "Net-Burn Runway (Pre-Spend)",
                    "numeric_value": stable_pre,
                    "display_value": _display_runway_months_cn(stable_pre),
                    "unit": "months",
                    "scope": "derived",
                    "locator": (
                        f"{simulation_locator}.net_burn_runway_pre_months"
                    ),
                    "calculation_method": (
                        "Liquid assets / avg monthly net burn; assumes income "
                        "continues."
                    ),
                }
            )

        rpost = sim.get("emergency_coverage_post_months")
        if rpost is not None and rpost != "":
            months_post = _coerce_decimal(rpost)
            if months_post is not None and not any(
                str(r.get("label", "")).startswith("Emergency Coverage (Post-Spend")
                for r in rows
            ):
                if candidate_tag:
                    runway_post_label = (
                        f"Emergency Coverage (Post-Spend @ {candidate_tag})"
                    )
                else:
                    runway_post_label = "Emergency Coverage (Post-Spend)"
                rows.append(
                    {
                        "source": "calc",
                        "kind": "simulation",
                        "label": runway_post_label,
                        "numeric_value": months_post,
                        "display_value": _display_months_cn(months_post),
                        "unit": "months",
                        "scope": "derived",
                        "locator": (
                            f"{simulation_locator}.emergency_coverage_post_months"
                        ),
                        "calculation_method": (
                            "Liquid assets after candidate spend / avg monthly "
                            "expenses; assumes no income."
                        ),
                    }
                )

        stable_post = _coerce_months(sim.get("net_burn_runway_post_months"))
        if stable_post is not None and not any(
            str(r.get("label", "")).startswith("Net-Burn Runway (Post-Spend")
            for r in rows
        ):
            if candidate_tag:
                stable_post_label = f"Net-Burn Runway (Post-Spend @ {candidate_tag})"
            else:
                stable_post_label = "Net-Burn Runway (Post-Spend)"
            rows.append(
                {
                    "source": "calc",
                    "kind": "simulation",
                    "label": stable_post_label,
                    "numeric_value": stable_post,
                    "display_value": _display_runway_months_cn(stable_post),
                    "unit": "months",
                    "scope": "derived",
                    "locator": (
                        f"{simulation_locator}.net_burn_runway_post_months"
                    ),
                    "calculation_method": (
                        "Liquid assets after candidate spend / avg monthly net burn; "
                        "assumes income continues."
                    ),
                }
            )

        recovery_months = _coerce_decimal(sim.get("recovery_months_to_restore_spend"))
        if recovery_months is not None and not any(
            r.get("label") == "Recovery Months To Restore Spend" for r in rows
        ):
            rows.append(
                {
                    "source": "calc",
                    "kind": "simulation",
                    "label": "Recovery Months To Restore Spend",
                    "numeric_value": recovery_months,
                    "display_value": _display_months_cn(recovery_months),
                    "unit": "months",
                    "scope": "derived",
                    "locator": (
                        f"{simulation_locator}.recovery_months_to_restore_spend"
                    ),
                    "calculation_method": (
                        "Candidate spend / avg monthly net flow; only available "
                        "when net flow is positive."
                    ),
                }
            )

    risk, risk_locator = _section_payload_with_locator(payload, "risk_assessment")
    if isinstance(risk, dict):
        oc = _coerce_decimal(risk.get("opportunity_cost_10yr"))
        if oc is not None:
            rows.append(
                {
                    "source": "calc",
                    "kind": "derived",
                    "label": "Opportunity Cost",
                    "numeric_value": oc,
                    "display_value": f"{base_currency_hint} {oc:,.2f}".strip(),
                    "unit": "currency",
                    "currency": base_currency_hint or None,
                    "scope": "derived",
                    "locator": f"{risk_locator}.opportunity_cost_10yr",
                    "calculation_method": (
                        "10-year compound growth at 7% annual return"
                    ),
                }
            )
        cr = _coerce_decimal(risk.get("concentration_ratio"))
        if cr is not None:
            # Percent evidence carries the displayed percentage number as its
            # identity (15.3, not the 0.153 ratio) so display and Decimal agree.
            cr_pct = cr * 100
            rows.append(
                {
                    "source": "calc",
                    "kind": "ratio",
                    "label": "Concentration Ratio",
                    "numeric_value": cr_pct,
                    "display_value": _display_percent(cr_pct),
                    "unit": "percent",
                    "scope": "derived",
                    "locator": f"{risk_locator}.concentration_ratio",
                    "calculation_method": "Single expense / liquid assets",
                }
            )

    analysis_scope = payload.get("query_scope")
    if not isinstance(analysis_scope, dict):
        analysis_scope = meta.get("analysis_scope")
    if isinstance(analysis_scope, dict):
        scope_fingerprint = analysis_scope.get("scope_fingerprint")
        scope_payload = canonical_scope_payload(analysis_scope)
        window = analysis_scope.get("window")
        if isinstance(window, dict):
            start_date = str(window.get("start_date") or "").strip()
            end_date = str(window.get("end_date") or "").strip()
            temporal_scope = (
                f"{start_date}/{end_date}" if start_date and end_date else None
            )
        else:
            start_date = str(analysis_scope.get("start_date") or "").strip()
            end_date = str(analysis_scope.get("end_date") or "").strip()
            temporal_scope = (
                f"{start_date}/{end_date}" if start_date and end_date else None
            )
        for row in rows:
            metadata = row.get("metadata")
            row["metadata"] = {
                **(metadata if isinstance(metadata, dict) else {}),
                "scope_kind": "financial_query",
                "scope_payload": scope_payload,
                "scope_fingerprint": scope_fingerprint,
                "category_view": analysis_scope.get("category_view"),
                "ledger_id": analysis_scope.get("ledger_id"),
            }
            if temporal_scope and not row.get("temporal_scope"):
                row["temporal_scope"] = temporal_scope

    # Market data evidence (stock prices) are now emitted exclusively by
    # extract_market_evidence in engine_evidence.py via the market_snapshot tool
    # with source="scout".

    return _materialize_observations(rows)


def extract_goal_evidence(payload: dict[str, Any]) -> list[EvidenceObservation]:
    """Bind goal targets and savings progress to stable goal identities."""

    rows: list[dict[str, Any]] = []
    goals = payload.get("goals")
    if not isinstance(goals, list):
        return []
    for index, goal in enumerate(goals):
        if not isinstance(goal, dict):
            continue
        goal_id = str(goal.get("id") or "").strip()
        goal_locator = goal_id or str(index)
        title = str(goal.get("title") or "Goal").strip()
        detail = goal.get("primary_metric_detail")
        if isinstance(detail, dict):
            target = _coerce_decimal(detail.get("target_value"))
            unit_name = str(detail.get("unit") or "scalar").strip()
            currency = unit_name.upper() if len(unit_name) == 3 else None
            if target is not None:
                rows.append(
                    {
                        "source": "ledger",
                        "kind": "metric",
                        "label": f"{title} target",
                        "numeric_value": target,
                        "display_value": (
                            _display_currency_amount(target, currency)
                            if currency
                            else f"{target} {unit_name}".strip()
                        ),
                        "unit": "currency" if currency else unit_name or "scalar",
                        "currency": currency,
                        "locator": (
                            f"goals.{goal_locator}.primary_metric_detail.target_value"
                        ),
                        "scope": "user_financial",
                        "entity_scope": f"goal:{goal_id}" if goal_id else title,
                        "temporal_scope": goal.get("target_date"),
                        "metadata": {
                            "goal_id": goal_id,
                            "source_record_key": goal_id or None,
                            "metric_id": detail.get("metric_id"),
                            "operator": detail.get("operator"),
                        },
                    }
                )
        savings = goal.get("savings")
        if not isinstance(savings, dict):
            continue
        account = savings.get("funding_account")
        currency = (
            str(account.get("currency_code") or "").strip().upper()
            if isinstance(account, dict)
            else ""
        )
        if len(currency) != 3:
            continue
        for field, label in (
            ("target_amount", "target"),
            ("current_amount", "saved"),
        ):
            value = _coerce_decimal(savings.get(field))
            if value is None:
                continue
            rows.append(
                {
                    "source": "ledger",
                    "kind": "metric",
                    "label": f"{title} {label}",
                    "numeric_value": value,
                    "display_value": _display_currency_amount(value, currency),
                    "unit": "currency",
                    "currency": currency,
                    "locator": f"goals.{goal_locator}.savings.{field}",
                    "scope": "user_financial",
                    "entity_scope": f"goal:{goal_id}" if goal_id else title,
                    "temporal_scope": goal.get("target_date"),
                    "metadata": {
                        "goal_id": goal_id,
                        "source_record_key": goal_id or None,
                    },
                }
            )
        percentage = _coerce_decimal(savings.get("percentage"))
        if percentage is not None:
            rows.append(
                {
                    "source": "calc",
                    "kind": "ratio",
                    "label": f"{title} funded",
                    "numeric_value": percentage,
                    "display_value": _display_percent(percentage),
                    "unit": "percent",
                    "locator": f"goals.{goal_locator}.savings.percentage",
                    "scope": "user_financial",
                    "entity_scope": f"goal:{goal_id}" if goal_id else title,
                    "temporal_scope": goal.get("target_date"),
                    "metadata": {
                        "goal_id": goal_id,
                        "source_record_key": goal_id or None,
                    },
                }
            )
    return _materialize_observations(rows)
