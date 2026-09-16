"""Quant-family evidence observations from normalized tool/report locators."""

from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation
from typing import Any, Literal

from vestry.agents.quant.evidence_contract import (
    materialize_quant_observations as _materialize_observations,
)
from vestry.attribution.contracts import CanonicalLiteral, LiteralSemanticKey
from vestry.attribution.scope import canonical_scope_payload, scope_fingerprint
from vestry.attribution.source_locator import source_record_identifier
from vestry.attribution.tool_evidence import (
    EvidenceObservation,
)
from vestry.domain.goals import GOAL_FACTOR_CATALOG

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


def _meta_payload_with_locator(
    payload: dict[str, Any],
) -> tuple[dict[str, Any], str]:
    meta = payload.get("meta")
    if isinstance(meta, dict):
        return meta, "meta"
    report = _nested_report(payload)
    nested_meta = report.get("meta") if isinstance(report, dict) else None
    if isinstance(nested_meta, dict):
        return nested_meta, "report.meta"
    return {}, "meta"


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
    _append_trailing_average_evidence(
        rows,
        current_locator=total_locator,
        trailing_periods=comparison.get("trailing_periods"),
        trailing_average=comparison.get("trailing_average"),
        change_from_average=comparison.get("change_from_trailing_average"),
        change_from_average_pct=comparison.get(
            "change_from_trailing_average_pct"
        ),
        base_locator=comparison_locator,
        label=f"Total {metric_label}",
        currency=currency,
        measure=quantity_measure,
        metric_id=metric_id,
        entity_scope=None,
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
                "measure": "cash_flow_amount",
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
        quantity_measure="cash_flow_amount",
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
                "measure": "cash_flow_amount",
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
                "measure": "cash_flow_amount",
                "metric_id": "monthly_income",
                "metadata": {
                    "metric_type": "monthly_income",
                    "period": trend_period,
                    "group_by": "month",
                },
            }
        )


def _append_trailing_average_evidence(
    rows: list[dict[str, Any]],
    *,
    current_locator: str,
    trailing_periods: Any,
    trailing_average: Any,
    change_from_average: Any,
    change_from_average_pct: Any,
    base_locator: str,
    label: str,
    currency: str,
    measure: str,
    metric_id: str,
    entity_scope: str | None,
) -> None:
    if not isinstance(trailing_periods, list) or not trailing_periods:
        return
    average = _coerce_decimal(trailing_average)
    change = _coerce_decimal(change_from_average)
    if average is None or change is None:
        return

    period_values: list[Decimal] = []
    period_locators: list[str] = []
    period_ids: list[str] = []
    for index, period in enumerate(trailing_periods):
        if not isinstance(period, dict):
            return
        start_date = str(period.get("start_date") or "").strip()
        end_date = str(period.get("end_date") or "").strip()
        amount = _coerce_decimal(period.get("amount"))
        if not start_date or not end_date or amount is None:
            return
        period_id = f"{start_date}/{end_date}"
        locator = f"{base_locator}.trailing_periods.{index}.amount"
        period_values.append(amount)
        period_locators.append(locator)
        period_ids.append(period_id)
        rows.append(
            {
                "source": "quant",
                "kind": "metric",
                "label": f"{label} trailing period {index + 1}",
                "numeric_value": amount,
                "display_value": _display_currency_amount(amount, currency),
                "unit": "currency",
                "currency": currency,
                "scope": "user_financial",
                "locator": locator,
                "api_endpoint": "ledger_sql/get_expenses_by_period",
                "group": f"{metric_id}_trailing_average",
                "temporal_scope": period_id,
                "period_id": period_id,
                "entity_scope": entity_scope,
                "measure": measure,
                "metric_id": f"{metric_id}_period_total",
                "aggregation": "sum",
            }
        )

    divisor = Decimal(len(period_values))
    computed_average = sum(period_values, Decimal("0")) / divisor
    if computed_average.quantize(Decimal("0.01")) != average.quantize(
        Decimal("0.01")
    ):
        return
    comparison_period = "::vs::".join(period_ids)
    average_locator = f"{base_locator}.trailing_average"
    comparison_metadata = {
        "scope_relation": "comparison",
        "trailing_months": len(period_values),
        "trailing_periods": period_ids,
    }
    average_expression = (
        "(" + " + ".join(f"x{index}" for index in range(len(period_values))) + ")"
        f" / {len(period_values)}"
    )
    rows.append(
        {
            "source": "calc",
            "kind": "derived",
            "label": f"{label} trailing average",
            "numeric_value": average,
            "display_value": _display_currency_amount(average, currency),
            "unit": "currency",
            "currency": currency,
            "scope": "derived",
            "locator": average_locator,
            "api_endpoint": "ledger_sql/get_expenses_by_period",
            "group": f"{metric_id}_trailing_average",
            "period_id": comparison_period,
            "entity_scope": entity_scope,
            "measure": measure,
            "metric_id": f"{metric_id}_trailing_average",
            "aggregation": "average",
            "metadata": comparison_metadata,
            "derivation": {
                "expression": average_expression,
                "evaluator_version": "decimal-expression-v1",
                "inputs": tuple({"locator": item} for item in period_locators),
            },
        }
    )
    change_locator = f"{base_locator}.change_from_trailing_average"
    rows.append(
        {
            "source": "calc",
            "kind": "derived",
            "label": f"{label} change from trailing average",
            "numeric_value": change,
            "display_value": _display_currency_amount(change, currency),
            "unit": "currency",
            "currency": currency,
            "scope": "derived",
            "locator": change_locator,
            "api_endpoint": "ledger_sql/get_expenses_by_period",
            "group": f"{metric_id}_trailing_average",
            "period_id": comparison_period,
            "entity_scope": entity_scope,
            "measure": measure,
            "metric_id": f"{metric_id}_change_from_trailing_average",
            "aggregation": "comparison",
            "metadata": comparison_metadata,
            "derivation": {
                "expression": "x0 - x1",
                "evaluator_version": "decimal-expression-v1",
                "inputs": (
                    {"locator": current_locator},
                    {"locator": average_locator},
                ),
            },
        }
    )
    change_pct = _coerce_decimal(change_from_average_pct)
    if average <= 0 or change_pct is None:
        return
    rows.append(
        {
            "source": "calc",
            "kind": "derived",
            "label": f"{label} change rate from trailing average",
            "numeric_value": change_pct,
            "display_value": _display_percent(change_pct, decimal_places=2),
            "unit": "percent",
            "scope": "derived",
            "locator": f"{base_locator}.change_from_trailing_average_pct",
            "api_endpoint": "ledger_sql/get_expenses_by_period",
            "group": f"{metric_id}_trailing_average",
            "period_id": comparison_period,
            "entity_scope": entity_scope,
            "measure": f"{metric_id}_change_rate",
            "metric_id": f"{metric_id}_change_from_trailing_average_pct",
            "aggregation": "comparison",
            "metadata": comparison_metadata,
            "derivation": {
                "expression": "round((x0 - x1) / x1 * 100, 2)",
                "evaluator_version": "decimal-expression-v1",
                "inputs": (
                    {"locator": current_locator},
                    {"locator": average_locator},
                ),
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
        _append_trailing_average_evidence(
            rows,
            current_locator=current_locator,
            trailing_periods=item.get("trailing_periods"),
            trailing_average=item.get("trailing_average"),
            change_from_average=item.get("change_from_trailing_average"),
            change_from_average_pct=item.get("change_from_trailing_average_pct"),
            base_locator=base_locator,
            label=f"Category Expense: {category_name}",
            currency=currency,
            measure="cash_flow_amount",
            metric_id="expense_category",
            entity_scope=entity_scope,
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
                    "measure": "cash_flow_amount",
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
                    "measure": "cash_flow_amount",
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
            "measure": "cash_flow_amount",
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
        quantity_measure="cash_flow_amount",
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
                "measure": "cash_flow_amount",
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
                "measure": "cash_flow_amount",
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
    meta, meta_locator = _meta_payload_with_locator(payload)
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
                        "per_unit": "month",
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
                    "per_unit": "month",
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
                    "per_unit": "month",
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
                    "per_unit": "month",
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
                    "display_value": f"{sav:.2f}%",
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
                    "locator": (
                        f"{meta_locator}.duplicate_scan."
                        "high_confidence_group_count"
                    ),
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
    """Bind Goal facts to producer identities and executable health formulas."""

    rows: list[dict[str, Any]] = []

    def display(value: Decimal, unit_name: str, currency: str | None) -> str:
        if currency:
            return _display_currency_amount(value, currency)
        if unit_name.lower() in {"percent", "percentage"}:
            return f"{value:.2f}%"
        if unit_name.lower() in {"month", "months"}:
            return f"{value:.1f} months"
        return f"{value:.2f} {unit_name}".strip()

    def append_state_literal(
        *,
        label: str,
        lexical_value: Any,
        datatype: Literal[
            "string", "date", "boolean", "identifier"
        ] = "string",
        field_id: str,
        locator: str,
        source_revision: str | None,
        entity_id: str,
        period_id: str | None,
        metadata: dict[str, Any],
        captured_at: Any = None,
        query_timestamp: Any = None,
    ) -> None:
        if datatype == "boolean":
            if not isinstance(lexical_value, bool):
                return
            value = "true" if lexical_value else "false"
        else:
            value = str(lexical_value or "").strip()
        if not value:
            return
        rows.append(
            {
                "source": "ledger",
                "source_revision": source_revision,
                "kind": "context",
                "label": label,
                "display_value": value,
                "literal": CanonicalLiteral(
                    lexical_value=value,
                    datatype=datatype,
                    semantic_key=LiteralSemanticKey(
                        field_id=field_id,
                        entity_id=entity_id,
                        period_id=period_id,
                    ),
                ),
                "locator": locator,
                "scope": "user_financial",
                "entity_scope": entity_id,
                "temporal_scope": period_id,
                "measure": field_id,
                "metric_id": field_id,
                "entity_id": entity_id,
                "period_id": period_id,
                "captured_at": captured_at,
                "query_timestamp": query_timestamp,
                "metadata": metadata,
            }
        )

    def observation_metadata(
        *,
        goal_id: str,
        definition_revision_id: str,
        factor: dict[str, Any],
        assessment: dict[str, Any],
        observation: dict[str, Any],
    ) -> dict[str, Any]:
        factor_rule_id = assessment.get("factor_rule_id") or factor.get("id")
        period_end = observation.get("window_end")
        evaluation_record_key = (
            f"goal:{goal_id}:factor:{factor_rule_id}:period:{period_end}"
        )
        return {
            "goal_id": goal_id,
            "definition_revision_id": definition_revision_id,
            "factor_rule_id": factor_rule_id,
            "metric_id": factor.get("metric_key"),
            "enabled": factor.get("enabled", True),
            "direction": factor.get("direction"),
            "health": assessment.get("health"),
            "availability": observation.get("availability"),
            "unavailable_reason": observation.get("unavailable_reason"),
            "unavailable_details": observation.get("unavailable_details"),
            "source_kind": observation.get("source_kind"),
            "source_record_key": source_record_identifier(observation),
            "evaluation_record_key": evaluation_record_key,
            "producer_source_record_key": observation.get("source_record_key"),
            "producer_locator": observation.get("source_locator"),
            "scope_payload": observation.get("scope_payload"),
            "scope_fingerprint": observation.get("scope_fingerprint"),
            "evaluator_version": observation.get("evaluator_version"),
            "period_state": observation.get("period_state"),
            "value_kind": observation.get("value_kind"),
            "special_state": observation.get("special_state"),
            "measure": observation.get("measure"),
            "aggregation": observation.get("aggregation"),
            "producer_operation": (
                (observation.get("derivation") or {}).get("operation")
                if isinstance(observation.get("derivation"), dict)
                else None
            ),
            "calculated_at": observation.get("calculated_at"),
            "captured_at": observation.get("captured_at"),
        }

    def append_factor_rows(
        *,
        goal_id: str,
        title: str,
        definition_revision_id: str,
        factor: dict[str, Any],
        factor_locator: str,
        assessment: dict[str, Any] | None,
        assessment_locator: str | None,
        temporal_scope: Any,
        captured_at: Any = None,
        query_timestamp: Any = None,
        source_scope_payload: dict[str, Any] | None = None,
        source_scope_fingerprint: str | None = None,
    ) -> None:
        unit_name = str(factor.get("unit") or "scalar")
        currency = unit_name.upper() if len(unit_name) == 3 else None
        catalog = GOAL_FACTOR_CATALOG.get(str(factor.get("metric_key") or ""))
        per_unit = (
            "month"
            if catalog is not None
            and catalog.aggregation.startswith("average_monthly_")
            else None
        )
        entity_scope = f"goal:{goal_id}"
        observation = (
            assessment.get("observation") if isinstance(assessment, dict) else None
        )
        observation = observation if isinstance(observation, dict) else None
        metadata = (
            observation_metadata(
                goal_id=goal_id,
                definition_revision_id=definition_revision_id,
                factor=factor,
                assessment=assessment or {},
                observation=observation,
            )
            if observation is not None
            else {
                "goal_id": goal_id,
                "definition_revision_id": definition_revision_id,
                "factor_rule_id": factor.get("id"),
                "metric_id": factor.get("metric_key"),
                "enabled": factor.get("enabled", True),
                "direction": factor.get("direction"),
            }
        )
        definition_metadata = {
            "goal_id": goal_id,
            "definition_revision_id": definition_revision_id,
            "factor_rule_id": factor.get("id"),
            "metric_id": factor.get("metric_key"),
            "enabled": factor.get("enabled", True),
            "direction": factor.get("direction"),
            "source_record_key": factor.get("id"),
            **(
                {"scope_payload": source_scope_payload}
                if source_scope_payload is not None
                else {}
            ),
            **(
                {"scope_fingerprint": source_scope_fingerprint}
                if source_scope_fingerprint
                else {}
            ),
        }
        boundary_source_revision = definition_revision_id
        for field, label in (
            ("healthy_boundary", "healthy boundary"),
            ("critical_boundary", "critical boundary"),
        ):
            value = _coerce_decimal(factor.get(field))
            if value is None:
                continue
            rows.append(
                {
                    "source": "ledger",
                    "source_revision": boundary_source_revision,
                    "kind": "metric",
                    "semantic_role": "goal_threshold",
                    "label": f"{title} {factor.get('label')} {label}",
                    "numeric_value": value,
                    "display_value": display(value, unit_name, currency),
                    "unit": "currency" if currency else unit_name,
                    "currency": currency,
                    "per_unit": per_unit,
                    "locator": f"{factor_locator}.{field}",
                    "scope": "user_financial",
                    "entity_scope": entity_scope,
                    "temporal_scope": temporal_scope,
                    "measure": str(
                        (observation or {}).get("measure")
                        or factor.get("metric_key")
                        or ""
                    )
                    or None,
                    "metric_id": f"{factor.get('metric_key')}_{field}",
                    "entity_id": goal_id,
                    "metadata": {
                        **definition_metadata,
                        "boundary_kind": field,
                    },
                }
            )

        if observation is None or assessment_locator is None:
            return
        period_id = f"{observation.get('window_start')}/{observation.get('window_end')}"
        literal_entity_id = f"goal:{goal_id}:factor:{metadata.get('factor_rule_id')}"
        actual_locator = f"{assessment_locator}.observation.canonical_value"
        healthy_locator = f"{factor_locator}.healthy_boundary"
        critical_locator = f"{factor_locator}.critical_boundary"
        evaluator_version = str(observation.get("evaluator_version") or "").strip()
        evaluation_source_revision = "goal-factor-evaluation@1:" + scope_fingerprint(
            {
                "producer_source_revision": observation.get("source_revision"),
                "definition_revision_id": definition_revision_id,
                "factor_rule_id": metadata.get("factor_rule_id"),
                "evaluator_version": evaluator_version,
            }
        )
        append_state_literal(
            label=f"{title} {factor.get('label')} health",
            lexical_value=(assessment or {}).get("health"),
            field_id="goal_factor_health",
            locator=f"{assessment_locator}.health",
            source_revision=evaluation_source_revision,
            entity_id=literal_entity_id,
            period_id=period_id,
            captured_at=observation.get("captured_at") or captured_at,
            query_timestamp=query_timestamp,
            metadata={
                **metadata,
                "source_record_key": source_record_identifier(assessment or {}),
                "state_evaluator_version": evaluator_version,
                "state_input_locators": [
                    actual_locator,
                    healthy_locator,
                    critical_locator,
                    f"{assessment_locator}.observation.availability",
                    f"{assessment_locator}.observation.special_state",
                ],
            },
        )
        availability = str(observation.get("availability") or "")
        if availability in {"available", "partial", "unavailable"}:
            rows.append(
                {
                    "source": "ledger",
                    "source_revision": observation.get("source_revision"),
                    "kind": "context",
                    "label": f"{title} {factor.get('label')} availability",
                    "display_value": availability,
                    "literal": CanonicalLiteral(
                        lexical_value=availability,
                        datatype="string",
                        semantic_key=LiteralSemanticKey(
                            field_id="goal_factor_availability",
                            entity_id=literal_entity_id,
                            period_id=period_id,
                        ),
                    ),
                    "locator": f"{assessment_locator}.observation.availability",
                    "scope": "user_financial",
                    "entity_scope": entity_scope,
                    "temporal_scope": observation.get("window_end") or temporal_scope,
                    "measure": str(observation.get("measure") or "") or None,
                    "metric_id": f"{factor.get('metric_key')}_availability",
                    "entity_id": goal_id,
                    "period_id": period_id,
                    "aggregation": str(observation.get("aggregation") or "") or None,
                    "captured_at": observation.get("captured_at") or captured_at,
                    "query_timestamp": query_timestamp,
                    "metadata": metadata,
                }
            )
        unavailable_reason = str(observation.get("unavailable_reason") or "").strip()
        if unavailable_reason:
            rows.append(
                {
                    "source": "ledger",
                    "source_revision": observation.get("source_revision"),
                    "kind": "context",
                    "label": f"{title} {factor.get('label')} unavailable reason",
                    "display_value": unavailable_reason,
                    "literal": CanonicalLiteral(
                        lexical_value=unavailable_reason,
                        datatype="string",
                        semantic_key=LiteralSemanticKey(
                            field_id="goal_factor_unavailable_reason",
                            entity_id=literal_entity_id,
                            period_id=period_id,
                        ),
                    ),
                    "locator": (f"{assessment_locator}.observation.unavailable_reason"),
                    "scope": "user_financial",
                    "entity_scope": entity_scope,
                    "temporal_scope": observation.get("window_end") or temporal_scope,
                    "measure": str(observation.get("measure") or "") or None,
                    "metric_id": f"{factor.get('metric_key')}_unavailable_reason",
                    "entity_id": goal_id,
                    "period_id": period_id,
                    "aggregation": str(observation.get("aggregation") or "") or None,
                    "captured_at": observation.get("captured_at") or captured_at,
                    "query_timestamp": query_timestamp,
                    "metadata": metadata,
                }
            )
        actual = _coerce_decimal(observation.get("canonical_value"))
        if actual is None and observation.get("special_state") == "not_depleting":
            rows.append(
                {
                    "source": "ledger",
                    "source_revision": observation.get("source_revision"),
                    "kind": "context",
                    "label": f"{title} {factor.get('label')} special state",
                    "display_value": "not_depleting",
                    "literal": CanonicalLiteral(
                        lexical_value="not_depleting",
                        datatype="string",
                        semantic_key=LiteralSemanticKey(
                            field_id="goal_factor_special_state",
                            entity_id=f"goal:{goal_id}:factor:{factor.get('id')}",
                            period_id=period_id,
                        ),
                    ),
                    "locator": f"{assessment_locator}.observation.special_state",
                    "scope": "user_financial",
                    "entity_scope": entity_scope,
                    "temporal_scope": observation.get("window_end") or temporal_scope,
                    "measure": str(observation.get("measure") or "") or None,
                    "metric_id": f"{factor.get('metric_key')}_special_state",
                    "entity_id": goal_id,
                    "period_id": period_id,
                    "aggregation": str(observation.get("aggregation") or "") or None,
                    "captured_at": observation.get("captured_at") or captured_at,
                    "query_timestamp": query_timestamp,
                    "metadata": metadata,
                }
            )
            return
        if actual is None:
            return
        value_kind = str(observation.get("value_kind") or "")
        actual_label = {
            "current_period_run_rate": "Current-period run-rate",
            "closed_period_actual": "Closed-period actual",
            "as_of_position": "As-of position",
        }[value_kind]
        producer_derivation = observation.get("derivation")
        executable_derivation: dict[str, Any] | None = None
        if isinstance(producer_derivation, dict):
            raw_inputs = producer_derivation.get("inputs")
            expression = str(producer_derivation.get("expression") or "").strip()
            used_input_names = set(
                re.findall(r"\b[A-Za-z_][A-Za-z0-9_]*\b", expression)
            )
            input_items = (
                [
                    (str(name), value)
                    for name, value in raw_inputs.items()
                    if str(name) in used_input_names
                    and _coerce_decimal(value) is not None
                ]
                if isinstance(raw_inputs, dict)
                else []
            )
            if expression and input_items:
                positional_expression = expression
                for input_index, (input_name, raw_input) in sorted(
                    enumerate(input_items),
                    key=lambda item: len(item[1][0]),
                    reverse=True,
                ):
                    positional_expression = re.sub(
                        rf"\b{re.escape(input_name)}\b",
                        f"x{input_index}",
                        positional_expression,
                    )
                    input_value = _coerce_decimal(raw_input)
                    if input_value is None:
                        continue
                    input_locator = (
                        f"{assessment_locator}.observation.derivation.inputs."
                        f"{input_name}"
                    )
                    input_currency = str(
                        (payload.get("query_scope") or {}).get("reporting_currency")
                        or ""
                    ).upper()
                    is_month_count = input_name == "month_count"
                    rows.append(
                        {
                            "source": "ledger",
                            "source_revision": observation.get("source_revision"),
                            "kind": "observation",
                            "label": (
                                f"{title} {factor.get('label')} "
                                f"derivation input: {input_name}"
                            ),
                            "numeric_value": input_value,
                            "display_value": (
                                f"{input_value} months"
                                if is_month_count
                                else str(input_value)
                                if len(input_currency) != 3
                                else _display_currency_amount(
                                    input_value,
                                    input_currency,
                                )
                            ),
                            "unit": (
                                "month"
                                if is_month_count
                                else "scalar"
                                if len(input_currency) != 3
                                else "currency"
                            ),
                            "currency": (
                                None
                                if is_month_count or len(input_currency) != 3
                                else input_currency
                            ),
                            "locator": input_locator,
                            "scope": "user_financial",
                            "entity_scope": entity_scope,
                            "temporal_scope": (
                                observation.get("window_end") or temporal_scope
                            ),
                            "measure": (
                                None
                                if is_month_count
                                else GOAL_FACTOR_CATALOG["liquid_assets"].measure
                                if input_name == "liquid_assets"
                                else GOAL_FACTOR_CATALOG["monthly_income"].measure
                            ),
                            "metric_id": f"{factor.get('metric_key')}_{input_name}",
                            "entity_id": goal_id,
                            "period_id": (
                                f"{observation.get('window_start')}/"
                                f"{observation.get('window_end')}"
                            ),
                            "aggregation": "producer_input",
                            "captured_at": (
                                observation.get("captured_at") or captured_at
                            ),
                            "query_timestamp": query_timestamp,
                            "metadata": {
                                **metadata,
                                "derivation_input_name": input_name,
                            },
                        }
                    )
                unresolved_names = {
                    name
                    for name in re.findall(
                        r"\b[A-Za-z_][A-Za-z0-9_]*\b",
                        positional_expression,
                    )
                    if not re.fullmatch(r"x\d+", name)
                }
                if not unresolved_names:
                    executable_derivation = {
                        "expression": positional_expression,
                        "evaluator_version": "decimal-expression-v1",
                        "inputs": tuple(
                            {
                                "locator": (
                                    f"{assessment_locator}.observation.derivation."
                                    f"inputs.{input_name}"
                                )
                            }
                            for input_name, _value in input_items
                        ),
                    }

        rows.append(
            {
                "source": "calc" if executable_derivation else "ledger",
                "source_revision": observation.get("source_revision"),
                "kind": "derived" if executable_derivation else "observation",
                "label": f"{title} {factor.get('label')} {actual_label}",
                "numeric_value": actual,
                "display_value": display(actual, unit_name, currency),
                "unit": "currency" if currency else unit_name,
                "currency": currency,
                "per_unit": per_unit,
                "locator": actual_locator,
                "scope": "user_financial",
                "entity_scope": entity_scope,
                "temporal_scope": observation.get("window_end") or temporal_scope,
                "measure": str(observation.get("measure") or "") or None,
                "metric_id": str(factor.get("metric_key") or "") or None,
                "entity_id": goal_id,
                "period_id": (
                    f"{observation.get('window_start')}/{observation.get('window_end')}"
                ),
                "aggregation": str(observation.get("aggregation") or "") or None,
                "captured_at": observation.get("captured_at") or captured_at,
                "query_timestamp": query_timestamp,
                "metadata": metadata,
                "derivation": executable_derivation,
            }
        )

        direction = str(factor.get("direction") or "")
        gap = _coerce_decimal(assessment.get("signed_gap"))
        if gap is not None and evaluator_version:
            gap_expression = "x0 - x1" if direction == "at_least" else "x1 - x0"
            gap_locator = f"{assessment_locator}.signed_gap"
            rows.append(
                {
                    "source": "calc",
                    "source_revision": evaluation_source_revision,
                    "kind": "derived",
                    "label": f"{title} {factor.get('label')} signed healthy gap",
                    "numeric_value": gap,
                    "display_value": display(gap, unit_name, currency),
                    "unit": "currency" if currency else unit_name,
                    "currency": currency,
                    "per_unit": per_unit,
                    "locator": gap_locator,
                    "scope": "derived",
                    "entity_scope": entity_scope,
                    "temporal_scope": observation.get("window_end") or temporal_scope,
                    "measure": str(observation.get("measure") or "") or None,
                    "metric_id": f"{factor.get('metric_key')}_signed_gap",
                    "entity_id": goal_id,
                    "metadata": {
                        **metadata,
                        "source_record_key": source_record_identifier(assessment or {}),
                        "producer_source_revision": observation.get("source_revision"),
                        "scope_relation": "comparison",
                    },
                    "derivation": {
                        "expression": gap_expression,
                        "evaluator_version": "decimal-expression-v1",
                        "inputs": (
                            {"locator": actual_locator},
                            {"locator": healthy_locator},
                        ),
                    },
                }
            )

        normalized_margin = _coerce_decimal(assessment.get("normalized_margin"))
        if normalized_margin is not None and evaluator_version:
            margin_expression = (
                "(x0 - x1) / (x1 - x2)"
                if direction == "at_least"
                else "(x1 - x0) / (x2 - x1)"
            )
            rows.append(
                {
                    "source": "calc",
                    "source_revision": evaluation_source_revision,
                    "kind": "derived",
                    "label": f"{title} {factor.get('label')} normalized margin",
                    "numeric_value": normalized_margin,
                    "display_value": f"{normalized_margin} ratio",
                    "unit": "ratio",
                    "locator": f"{assessment_locator}.normalized_margin",
                    "scope": "derived",
                    "entity_scope": entity_scope,
                    "temporal_scope": observation.get("window_end") or temporal_scope,
                    "measure": f"{factor.get('metric_key')}_normalized_margin",
                    "metric_id": f"{factor.get('metric_key')}_normalized_margin",
                    "entity_id": goal_id,
                    "metadata": {
                        **metadata,
                        "source_record_key": source_record_identifier(assessment or {}),
                        "producer_source_revision": observation.get("source_revision"),
                        "scope_relation": "comparison",
                    },
                    "derivation": {
                        "expression": margin_expression,
                        "evaluator_version": "decimal-expression-v1",
                        "inputs": (
                            {"locator": actual_locator},
                            {"locator": healthy_locator},
                            {"locator": critical_locator},
                        ),
                    },
                }
            )

    def append_assessment_state_rows(
        *,
        goal_id: str,
        title: str,
        definition_revision_id: str,
        assessment: dict[str, Any],
        assessment_locator: str,
        temporal_scope: Any,
        source_revision: str | None = None,
        captured_at: Any = None,
        query_timestamp: Any = None,
    ) -> str:
        raw_health_inputs = assessment.get("health_inputs")
        if not isinstance(raw_health_inputs, list):
            raise ValueError("Goal assessment evidence requires health_inputs")
        health_inputs = [
            item for item in raw_health_inputs if isinstance(item, dict)
        ]
        period_id = str(temporal_scope or "").strip() or None
        entity_id = f"goal:{goal_id}:assessment"
        state_input_locators: list[str] = []
        ordered_input_identity: list[dict[str, Any]] = []
        input_fields: tuple[
            tuple[
                str,
                str,
                str,
                Literal["string", "date", "boolean", "identifier"],
            ],
            ...,
        ] = (
            (
                "factor_rule_id",
                "goal_health_input_factor_rule",
                "factor rule",
                "identifier",
            ),
            (
                "metric_key",
                "goal_health_input_metric",
                "metric",
                "identifier",
            ),
            ("health", "goal_health_input_health", "health", "string"),
            (
                "health_effect",
                "goal_health_input_effect",
                "health effect",
                "string",
            ),
            (
                "availability",
                "goal_health_input_availability",
                "availability",
                "string",
            ),
            (
                "is_partial",
                "goal_health_input_is_partial",
                "partial-period flag",
                "boolean",
            ),
            (
                "source_record_key",
                "goal_health_input_source_record",
                "source record",
                "identifier",
            ),
            (
                "source_revision",
                "goal_health_input_source_revision",
                "source revision",
                "identifier",
            ),
        )
        for input_index, health_input in enumerate(health_inputs):
            factor_rule_id = str(health_input.get("factor_rule_id") or "").strip()
            input_entity_id = (
                f"goal:{goal_id}:assessment-input:{factor_rule_id}"
            )
            input_revision = (
                "goal-health-input@1:"
                + scope_fingerprint(
                    {
                        "goal_id": goal_id,
                        "definition_revision_id": definition_revision_id,
                        "assessment_scope_fingerprint": assessment.get(
                            "scope_fingerprint"
                        ),
                        "input_index": input_index,
                        "health_input": health_input,
                    }
                )
            )
            input_metadata = {
                "goal_id": goal_id,
                "definition_revision_id": definition_revision_id,
                "factor_rule_id": factor_rule_id,
                "metric_key": health_input.get("metric_key"),
                "health_input_index": input_index,
                "source_record_key": source_record_identifier(health_input),
                "assessment_input_record_key": (
                    f"goal:{goal_id}:factor:{factor_rule_id}:period:{period_id}"
                ),
                "producer_source_record_key": health_input.get(
                    "source_record_key"
                ),
                "producer_source_revision": health_input.get("source_revision"),
                "scope_payload": assessment.get("scope_payload"),
                "scope_fingerprint": assessment.get("scope_fingerprint"),
                "evaluator_version": assessment.get("evaluator_version"),
            }
            input_locators: list[str] = []
            for field, field_id, field_label, datatype in input_fields:
                locator = (
                    f"{assessment_locator}.health_inputs.{input_index}.{field}"
                )
                input_locators.append(locator)
                append_state_literal(
                    label=f"{title} aggregate input {field_label}",
                    lexical_value=health_input.get(field),
                    datatype=datatype,
                    field_id=field_id,
                    locator=locator,
                    source_revision=input_revision,
                    entity_id=input_entity_id,
                    period_id=period_id,
                    metadata=input_metadata,
                    captured_at=captured_at,
                    query_timestamp=query_timestamp,
                )
            state_input_locators.extend(input_locators)
            ordered_input_identity.append(
                {
                    "input_index": input_index,
                    **health_input,
                    "input_locators": input_locators,
                }
            )
        state_revision = (
            "goal-assessment-state@2:"
            + scope_fingerprint(
                {
                    "goal_id": goal_id,
                    "definition_revision_id": definition_revision_id,
                    "producer_source_revision": source_revision,
                    "evaluator_version": assessment.get("evaluator_version"),
                    "scope_fingerprint": assessment.get("scope_fingerprint"),
                    "health_inputs": health_inputs,
                    "health": assessment.get("health"),
                    "completeness": assessment.get("completeness"),
                    "availability": assessment.get("availability"),
                    "weakest_factor_rule_id": assessment.get(
                        "weakest_factor_rule_id"
                    ),
                }
            )
        )
        metadata = {
            "goal_id": goal_id,
            "definition_revision_id": definition_revision_id,
            "source_record_key": (
                source_record_identifier(assessment) or goal_id
            ),
            "assessment_record_key": (
                f"goal:{goal_id}:assessment:period:{period_id}"
            ),
            "producer_source_revision": source_revision,
            "scope_payload": assessment.get("scope_payload"),
            "scope_fingerprint": assessment.get("scope_fingerprint"),
            "evaluator_version": assessment.get("evaluator_version"),
            "state_input_locators": state_input_locators,
            "ordered_health_inputs": ordered_input_identity,
        }
        for field, field_id, label in (
            ("health", "goal_health", "health"),
            ("completeness", "goal_assessment_completeness", "completeness"),
            ("availability", "goal_assessment_availability", "availability"),
            (
                "weakest_factor_rule_id",
                "goal_weakest_factor_rule",
                "weakest factor rule",
            ),
        ):
            append_state_literal(
                label=f"{title} {label}",
                lexical_value=assessment.get(field),
                field_id=field_id,
                locator=f"{assessment_locator}.{field}",
                source_revision=state_revision,
                entity_id=entity_id,
                period_id=period_id,
                metadata=metadata,
                captured_at=captured_at,
                query_timestamp=query_timestamp,
            )
        return state_revision

    raw_query_scope = payload.get("query_scope")
    query_scope = raw_query_scope if isinstance(raw_query_scope, dict) else {}
    query_scope_metadata = {
        "scope_kind": "goal_query",
        "scope_payload": canonical_scope_payload(query_scope),
        "scope_fingerprint": query_scope.get("scope_fingerprint"),
    }

    raw_goals = payload.get("goals")
    total = _coerce_decimal(payload.get("total"))
    if isinstance(raw_goals, list) and total is not None:
        rows.append(
            {
                "source": "ledger",
                "kind": "metric",
                "label": "Goal portfolio count",
                "numeric_value": total,
                "display_value": f"{total} Goals",
                "unit": "count",
                "locator": "total",
                "scope": "user_financial",
                "entity_scope": query_scope.get("entity_scope"),
                "temporal_scope": query_scope.get("as_of"),
                "measure": "goal_portfolio_count",
                "metric_id": "goal_portfolio_count",
                "metadata": {
                    **query_scope_metadata,
                    "count_source_locator": "goals",
                    "count_source_identity": "id",
                },
            }
        )

        health_goal_total = _coerce_decimal(payload.get("health_goal_total"))
        if health_goal_total is not None:
            rows.append(
                {
                    "source": "ledger",
                    "kind": "metric",
                    "label": "Goal portfolio assessed count",
                    "numeric_value": health_goal_total,
                    "display_value": f"{health_goal_total} assessed Goals",
                    "unit": "count",
                    "locator": "health_goal_total",
                    "scope": "user_financial",
                    "entity_scope": query_scope.get("entity_scope"),
                    "temporal_scope": query_scope.get("as_of"),
                    "measure": "goal_portfolio_assessed_count",
                    "metric_id": "goal_portfolio_assessed_count",
                    "metadata": {
                        **query_scope_metadata,
                        "count_source_locator": "goals",
                        "count_source_identity": "assessment",
                    },
                }
            )
        health_counts = payload.get("health_counts")
        if isinstance(health_counts, dict):
            for state in ("healthy", "at_risk", "critical", "unknown"):
                count = _coerce_decimal(health_counts.get(state))
                if count is None:
                    continue
                rows.append(
                    {
                        "source": "ledger",
                        "kind": "metric",
                        "label": f"Goal portfolio {state} count",
                        "numeric_value": count,
                        "display_value": f"{count} {state} Goals",
                        "unit": "count",
                        "locator": f"health_counts.{state}",
                        "scope": "user_financial",
                        "entity_scope": query_scope.get("entity_scope"),
                        "temporal_scope": query_scope.get("as_of"),
                        "measure": f"goal_portfolio_{state}_count",
                        "metric_id": f"goal_portfolio_{state}_count",
                        "metadata": {
                            **query_scope_metadata,
                            "count_source_locator": "goals",
                            "count_source_identity": f"assessment.health:{state}",
                        },
                    }
                )

    if payload.get("found") is False and payload.get("goal") is None:
        goal_id = str(query_scope.get("goal_id") or "missing").strip()
        append_state_literal(
            label="Goal definition found",
            lexical_value=False,
            datatype="boolean",
            field_id="goal_definition_found",
            locator="found",
            source_revision=None,
            entity_id=f"goal:{goal_id}",
            period_id=str(query_scope.get("as_of") or "").strip() or None,
            metadata=query_scope_metadata,
        )

    series = payload.get("series")
    if isinstance(series, list):
        for series_index, series_item in enumerate(series):
            if not isinstance(series_item, dict):
                continue
            goal_id = str(series_item.get("goal_id") or "").strip()
            title = str(series_item.get("title") or "Goal").strip()
            point_count = _coerce_decimal(series_item.get("point_count"))
            if point_count is not None:
                rows.append(
                    {
                        "source": "ledger",
                        "kind": "metric",
                        "label": f"{title} health-history point count",
                        "numeric_value": point_count,
                        "display_value": f"{point_count} periods",
                        "unit": "count",
                        "locator": f"series.{series_index}.point_count",
                        "scope": "user_financial",
                        "entity_scope": f"goal:{goal_id}",
                        "temporal_scope": (
                            f"{query_scope.get('start_date')}/"
                            f"{query_scope.get('end_date')}"
                        ),
                        "measure": "goal_health_history_point_count",
                        "metric_id": "goal_health_history_point_count",
                        "metadata": {
                            **query_scope_metadata,
                            "goal_id": goal_id,
                            "source_record_key": (
                                source_record_identifier(series_item) or goal_id
                            ),
                            "count_source_locator": (
                                f"series.{series_index}.points"
                            ),
                            "count_source_identity": "period_end",
                        },
                    }
                )
            last_point: dict[str, Any] | None = None
            last_state_revision: str | None = None
            for point_index, point in enumerate(series_item.get("points") or []):
                if not isinstance(point, dict):
                    continue
                point_locator = f"series.{series_index}.points.{point_index}"
                assessments = {
                    str(item.get("factor_rule_id")): (assessment_index, item)
                    for assessment_index, item in enumerate(point.get("factors") or [])
                    if isinstance(item, dict)
                }
                revision_id = str(point.get("definition_revision_id") or "")
                append_state_literal(
                    label=f"{title} definition effective date",
                    lexical_value=point.get("definition_effective_from"),
                    datatype="date",
                    field_id="goal_definition_effective_from",
                    locator=f"{point_locator}.definition_effective_from",
                    source_revision=revision_id,
                    entity_id=f"goal:{goal_id}:definition:{revision_id}",
                    period_id=str(point.get("period_end") or "") or None,
                    metadata={
                        "goal_id": goal_id,
                        "definition_revision_id": revision_id,
                        "source_record_key": (
                            source_record_identifier(point) or revision_id
                        ),
                        "scope_payload": point.get("scope_payload"),
                        "scope_fingerprint": point.get("scope_fingerprint"),
                    },
                    captured_at=point.get("captured_at"),
                )
                for factor_index, factor in enumerate(
                    point.get("factor_rules") or []
                ):
                    if not isinstance(factor, dict):
                        continue
                    assessment_match = assessments.get(str(factor.get("id") or ""))
                    append_factor_rows(
                        goal_id=goal_id,
                        title=title,
                        definition_revision_id=revision_id,
                        factor=factor,
                        factor_locator=(
                            f"series.{series_index}.points.{point_index}."
                            f"factor_rules.{factor_index}"
                        ),
                        assessment=(
                            assessment_match[1] if assessment_match else None
                        ),
                        assessment_locator=(
                            f"series.{series_index}.points.{point_index}."
                            f"factors.{assessment_match[0]}"
                            if assessment_match
                            else None
                        ),
                        temporal_scope=point.get("period_end"),
                        captured_at=point.get("captured_at"),
                        source_scope_payload=(
                            point.get("scope_payload")
                            if isinstance(point.get("scope_payload"), dict)
                            else None
                        ),
                        source_scope_fingerprint=(
                            str(point.get("scope_fingerprint") or "").strip()
                            or None
                        ),
                    )
                last_state_revision = append_assessment_state_rows(
                    goal_id=goal_id,
                    title=title,
                    definition_revision_id=revision_id,
                    assessment=point,
                    assessment_locator=point_locator,
                    temporal_scope=point.get("period_end"),
                    source_revision=str(point.get("source_revision") or "") or None,
                    captured_at=point.get("captured_at"),
                )
                last_point = point
            if last_point is not None and last_state_revision is not None:
                summary_metadata = {
                    "goal_id": goal_id,
                    "definition_revision_id": last_point.get(
                        "definition_revision_id"
                    ),
                    "producer_source_revision": last_point.get(
                        "source_revision"
                    ),
                    "source_record_key": (
                        source_record_identifier(series_item) or goal_id
                    ),
                    "assessment_summary_record_key": (
                        f"goal:{goal_id}:assessment-current:period:"
                        f"{last_point.get('period_end')}"
                    ),
                    "state_input_locators": [
                        f"series.{series_index}.points."
                        f"{len(series_item.get('points') or []) - 1}.health",
                        f"series.{series_index}.points."
                        f"{len(series_item.get('points') or []) - 1}."
                        "weakest_factor_rule_id",
                    ],
                }
                for field, field_id, label in (
                    (
                        "current_or_last_health",
                        "goal_current_or_last_health",
                        "current or last health",
                    ),
                    (
                        "weakest_factor_rule_id",
                        "goal_current_weakest_factor_rule",
                        "current weakest factor rule",
                    ),
                ):
                    append_state_literal(
                        label=f"{title} {label}",
                        lexical_value=series_item.get(field),
                        field_id=field_id,
                        locator=f"series.{series_index}.{field}",
                        source_revision=last_state_revision,
                        entity_id=f"goal:{goal_id}:assessment-current",
                        period_id=str(last_point.get("period_end") or "") or None,
                        metadata=summary_metadata,
                        captured_at=last_point.get("captured_at"),
                    )
        return _materialize_observations(rows)

    if isinstance(raw_goals, list):
        goals = [(goal, f"goals.{index}") for index, goal in enumerate(raw_goals)]
    else:
        goal = payload.get("goal")
        goals = [(goal, "goal")] if isinstance(goal, dict) else []
    for raw_goal, goal_locator in goals:
        if not isinstance(raw_goal, dict):
            continue
        goal_id = str(raw_goal.get("id") or "").strip()
        definition = raw_goal.get("definition")
        if not isinstance(definition, dict):
            continue
        title = str(definition.get("title") or "Goal").strip()
        revision_id = str(definition.get("id") or "")
        assessment = raw_goal.get("assessment")
        assessment_rows = (
            assessment.get("factors")
            if isinstance(assessment, dict)
            and isinstance(assessment.get("factors"), list)
            else []
        )
        assessed = {
            str(item.get("factor_rule_id")): (index, item)
            for index, item in enumerate(assessment_rows)
            if isinstance(item, dict)
        }
        for factor_index, factor in enumerate(definition.get("factors") or []):
            if not isinstance(factor, dict):
                continue
            assessment_match = assessed.get(str(factor.get("id") or ""))
            append_factor_rows(
                goal_id=goal_id,
                title=title,
                definition_revision_id=revision_id,
                factor=factor,
                factor_locator=(
                    f"{goal_locator}.definition.factors.{factor_index}"
                ),
                assessment=(assessment_match[1] if assessment_match else None),
                assessment_locator=(
                    f"{goal_locator}.assessment.factors.{assessment_match[0]}"
                    if assessment_match
                    else None
                ),
                temporal_scope=definition.get("effective_from"),
                query_timestamp=(
                    assessment.get("assessed_at")
                    if isinstance(assessment, dict)
                    else None
                ),
            )

        if isinstance(assessment, dict):
            append_assessment_state_rows(
                goal_id=goal_id,
                title=title,
                definition_revision_id=revision_id,
                assessment=assessment,
                assessment_locator=f"{goal_locator}.assessment",
                temporal_scope=assessment.get("data_as_of"),
                captured_at=assessment.get("assessed_at"),
                query_timestamp=assessment.get("assessed_at"),
            )

        funding_plan = definition.get("funding_plan")
        if isinstance(funding_plan, dict):
            target = _coerce_decimal(funding_plan.get("target_amount"))
            plan_currency = str(funding_plan.get("currency") or "").strip().upper()
            if target is not None and len(plan_currency) == 3:
                rows.append(
                    {
                        "source": "ledger",
                        "source_revision": revision_id,
                        "kind": "metric",
                        "label": f"{title} funding target",
                        "numeric_value": target,
                        "display_value": _display_currency_amount(
                            target,
                            plan_currency,
                        ),
                        "unit": "currency",
                        "currency": plan_currency,
                        "locator": (
                            f"{goal_locator}.definition.funding_plan.target_amount"
                        ),
                        "scope": "user_financial",
                        "entity_scope": f"goal:{goal_id}",
                        "temporal_scope": definition.get("effective_from"),
                        "measure": "goal_funding_target_amount",
                        "metric_id": "goal_funding_target_amount",
                        "entity_id": goal_id,
                        "metadata": {
                            "goal_id": goal_id,
                            "definition_revision_id": revision_id,
                            "source_record_key": revision_id,
                        },
                    }
                )

        funding = raw_goal.get("funding")
        if not isinstance(funding, dict):
            continue
        account = funding.get("funding_account")
        currency = (
            str(account.get("currency_code") or "").strip().upper()
            if isinstance(account, dict)
            else ""
        )
        if len(currency) != 3:
            continue
        funding_source_revision = str(funding.get("source_revision") or "").strip()
        funding_record_key = str(funding.get("source_record_key") or "").strip()
        funding_as_of = str(funding.get("as_of") or "").strip()
        funding_evaluator = str(funding.get("evaluator_version") or "").strip()
        funding_scope = funding.get("scope_payload")
        funding_scope = funding_scope if isinstance(funding_scope, dict) else None
        funding_scope_fingerprint = str(
            funding.get("scope_fingerprint") or ""
        ).strip()
        funding_metadata = {
            "goal_id": goal_id,
            "definition_revision_id": revision_id,
            "binding_revision": funding.get("binding_revision"),
            "source_record_key": funding_record_key,
            "scope_payload": funding_scope,
            "scope_fingerprint": funding_scope_fingerprint,
            "evaluator_version": funding_evaluator,
            "availability": funding.get("availability"),
        }
        current = _coerce_decimal(funding.get("current_amount"))
        if current is not None:
            rows.append(
                {
                    "source": "ledger",
                    "source_revision": funding_source_revision or None,
                    "kind": "metric",
                    "label": f"{title} saved",
                    "numeric_value": current,
                    "display_value": _display_currency_amount(current, currency),
                    "unit": "currency",
                    "currency": currency,
                    "locator": f"{goal_locator}.funding.current_amount",
                    "scope": "user_financial",
                    "entity_scope": f"goal:{goal_id}",
                    "temporal_scope": funding_as_of or None,
                    "measure": "goal_funding_current_amount",
                    "metric_id": "goal_funding_current_amount",
                    "entity_id": goal_id,
                    "period_id": funding_as_of or None,
                    "captured_at": funding.get("captured_at"),
                    "metadata": funding_metadata,
                }
            )

        literal_entity_id = f"goal:{goal_id}:funding"
        for field, field_id, label in (
            ("funding_mode", "goal_funding_mode", "funding mode"),
            ("status", "goal_funding_status", "funding status"),
            ("availability", "goal_funding_availability", "funding availability"),
        ):
            lexical_value = str(funding.get(field) or "").strip()
            if not lexical_value:
                continue
            rows.append(
                {
                    "source": "ledger",
                    "source_revision": funding_source_revision or None,
                    "kind": "context",
                    "label": f"{title} {label}",
                    "display_value": lexical_value,
                    "literal": CanonicalLiteral(
                        lexical_value=lexical_value,
                        datatype="string",
                        semantic_key=LiteralSemanticKey(
                            field_id=field_id,
                            entity_id=literal_entity_id,
                            period_id=funding_as_of or None,
                        ),
                    ),
                    "locator": f"{goal_locator}.funding.{field}",
                    "scope": "user_financial",
                    "entity_scope": f"goal:{goal_id}",
                    "temporal_scope": funding_as_of or None,
                    "measure": field_id,
                    "metric_id": field_id,
                    "entity_id": goal_id,
                    "period_id": funding_as_of or None,
                    "captured_at": funding.get("captured_at"),
                    "metadata": funding_metadata,
                }
            )
        if isinstance(account, dict):
            account_record_key = str(account.get("id") or "").strip()
            account_metadata = {
                **funding_metadata,
                "source_record_key": account_record_key or None,
            }
            for field, datatype, field_id, label in (
                ("id", "identifier", "goal_funding_account_id", "funding account ID"),
                ("name", "string", "goal_funding_account_name", "funding account name"),
                (
                    "currency_code",
                    "identifier",
                    "goal_funding_account_currency",
                    "funding account currency",
                ),
                (
                    "is_virtual",
                    "boolean",
                    "goal_funding_account_is_virtual",
                    "funding account virtual state",
                ),
            ):
                append_state_literal(
                    label=f"{title} {label}",
                    lexical_value=account.get(field),
                    datatype=datatype,
                    field_id=field_id,
                    locator=f"{goal_locator}.funding.funding_account.{field}",
                    source_revision=funding_source_revision or None,
                    entity_id=literal_entity_id,
                    period_id=funding_as_of or None,
                    metadata=account_metadata,
                    captured_at=funding.get("captured_at"),
                )
    return _materialize_observations(rows)
