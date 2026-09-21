"""Quant tool implementations used by the Responses-native registry."""

from __future__ import annotations

import dataclasses
import math
from datetime import date
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from pydantic_core import to_jsonable_python

from vestry.agents.quant.analytics import cash_flow_has_activity
from vestry.agents.quant.models import (
    DEFAULT_DEEP_SCAN_WINDOW,
    DeepScanWindow,
    QuantReport,
    validate_deep_scan_window,
)
from vestry.agents.quant.reports import build_report
from vestry.domain.financial_metrics import RunwayMetric, calculate_burn_statistics
from vestry.domain.health import DataHealthReport
from vestry.ledger.business_date import ledger_business_date
from vestry.ledger.cashflow_windows import (
    CalendarMonthComparisonWindow,
    CashFlowWindow,
    CashFlowWindowMode,
)
from vestry.ledger.currencies import quantize_currency_amount
from vestry.ledger.repositories.account import LedgerAccountRepository
from vestry.ledger.tenancy import get_ledger_owner_user_id
from vestry.orchestrator.runtime_context import get_runtime_user_id

if TYPE_CHECKING:
    from vestry.agents.quant import QuantAgent


import structlog

logger = structlog.get_logger(__name__)


def _required_currency(value: object, *, context: str) -> str:
    currency = str(value or "").strip().upper()
    if len(currency) != 3 or not currency.isalpha():
        raise RuntimeError(f"{context} currency must be a three-letter code")
    return currency


def _required_financial_float(
    payload: dict[str, Any],
    key: str,
    *,
    context: str,
) -> float:
    value = payload.get(key)
    if value is None or isinstance(value, bool):
        raise RuntimeError(f"{context} {key} is missing")
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise RuntimeError(f"{context} {key} is not numeric") from exc
    if not math.isfinite(number):
        raise RuntimeError(f"{context} {key} is not finite")
    return number


def _health_to_dict(health: DataHealthReport) -> dict[str, Any]:
    return dataclasses.asdict(health)


def _flow_breakdown_has_source_activity(result: dict[str, Any]) -> bool:
    return int(result["source_transaction_count"]) > 0


# Fixed, number-free base phrases per tool kind. These become the model-visible
# summary once these tools are projected to evidence-only, so they must contain
# no visible quantities under the attribution parser.
_SUMMARY_TEXT_BASE: dict[str, str] = {
    "deep_scan": "Full financial health scan completed from ledger data.",
    "balance": "Net worth and balance sheet retrieved from the ledger.",
    "expenses": "Expense breakdown by category retrieved from the ledger.",
    "income": "Income breakdown by source retrieved from the ledger.",
    "cashflow": "Monthly cash flow series retrieved from the ledger.",
}


def _build_light_report(
    *,
    reporting_currency: str,
    expenses: list[dict[str, Any]] | None = None,
    incomes: list[dict[str, Any]] | None = None,
    cash_flow: list[dict[str, Any]] | None = None,
    net_worth: dict[str, Any] | None = None,
    tx_count: int = 0,
    meta: dict[str, Any] | None = None,
) -> QuantReport:
    rows = cash_flow or []
    report = build_report(
        expenses=expenses or [],
        incomes=incomes or [],
        cash_flow=rows,
        burn_stats=calculate_burn_statistics(
            [
                max(
                    -_required_financial_float(row, "net", context="cash-flow row"),
                    0.0,
                )
                for row in rows
            ]
        ),
        runway=RunwayMetric.unavailable(),
        tx_count=tx_count,
        reporting_currency=reporting_currency,
        net_worth=net_worth,
    )
    if meta:
        report.meta.update(meta)
    return report


def _annotate_deep_scan_report_dict(
    report_dict: dict[str, Any],
    *,
    cash_flow_months: int,
) -> dict[str, Any]:
    """Attach canonical context used to disambiguate runway evidence."""
    meta = report_dict.get("meta")
    if not isinstance(meta, dict):
        meta = {}
        report_dict["meta"] = meta
    meta["query_type"] = "deep_scan"
    meta["cash_flow_months"] = cash_flow_months
    return report_dict


def _extract_deep_scan_metric_summary(report_dict: dict[str, Any]) -> dict[str, Any]:
    """Extract lightweight metrics from a QuantReport for activity metadata.

    Keeping these values separate from the full ``report`` lets the activity
    timeline render the useful metrics without traversing the complete scan.
    """
    metric_summary: dict[str, Any] = {}
    metrics = report_dict.get("metrics") or {}

    nw = metrics.get("net_worth") or {}
    if nw:
        for k in ("net_worth", "total_assets", "total_liabilities"):
            if k in nw:
                metric_summary[k] = nw[k]
        fs = nw.get("financial_structure") or {}
        coverage = fs.get("liquidity_coverage") if isinstance(fs, dict) else None
        if isinstance(coverage, dict) and coverage.get("state") == "available":
            metric_summary["zero_income_emergency_coverage_months"] = coverage.get(
                "months"
            )

    br = metrics.get("burn_rate") or {}
    if br and "mean" in br:
        metric_summary["avg_burn"] = br["mean"]

    sr = metrics.get("survival_runway") or {}
    if sr:
        if "months" in sr:
            metric_summary["net_burn_runway_months"] = sr["months"]
        if "state" in sr:
            metric_summary["net_burn_runway_state"] = sr["state"]
        if "monthly_net_burn" in sr:
            metric_summary["monthly_net_burn"] = sr["monthly_net_burn"]

    savings_rate_percent = metrics.get("savings_rate_percent")
    if savings_rate_percent is not None:
        metric_summary["savings_rate_percent"] = savings_rate_percent

    return metric_summary


async def quant_deep_scan_impl(
    agent: QuantAgent,
    cash_flow_months: DeepScanWindow = DEFAULT_DEEP_SCAN_WINDOW,
    as_of: str | date | None = None,
) -> dict[str, Any]:
    cash_flow_months = validate_deep_scan_window(cash_flow_months)

    report = await agent.perform_deep_scan(
        cash_flow_months=cash_flow_months,
        as_of=as_of,
    )
    report_dict = _annotate_deep_scan_report_dict(
        report.model_dump(mode="json"),
        cash_flow_months=cash_flow_months,
    )
    metric_summary = _extract_deep_scan_metric_summary(report_dict)
    source_issues = report.meta.get("source_issues")
    if isinstance(source_issues, list) and source_issues:
        health = DataHealthReport.partial(
            available=["ledger_sql"],
            failed=[str(source) for source in source_issues],
            missing_types=["resilience_floor"],
        )
    else:
        health = DataHealthReport.healthy(sources=["ledger_sql"])
    return {
        "report": report_dict,
        "metric_summary": metric_summary,
        "summary_text": _SUMMARY_TEXT_BASE["deep_scan"],
        "health": _health_to_dict(health),
    }


async def quant_get_balance_impl(
    agent: QuantAgent,
    include_breakdown: bool = False,
    as_of: str | date | None = None,
) -> dict[str, Any]:
    analysis_date = date.fromisoformat(as_of) if isinstance(as_of, str) else as_of
    net_worth = await (
        agent.sql_repo.get_net_worth(as_of=analysis_date)
        if analysis_date is not None
        else agent.sql_repo.get_net_worth()
    )
    raw_financial_structure = net_worth.get("financial_structure")
    financial_structure = (
        raw_financial_structure if isinstance(raw_financial_structure, dict) else {}
    )
    required_balance_fields = ("total_assets", "total_liabilities", "net_worth")
    missing_fields = [
        field for field in required_balance_fields if net_worth.get(field) is None
    ]
    if financial_structure.get("liquid_assets") is None:
        missing_fields.append("liquid_assets")
    if not isinstance(raw_financial_structure, dict):
        missing_fields.append("financial_structure")
    balance_summary: dict[str, Any] = {
        "total_assets": net_worth.get("total_assets"),
        "total_liabilities": net_worth.get("total_liabilities"),
        "net_worth": net_worth.get("net_worth"),
        "liquid_assets": financial_structure.get("liquid_assets"),
        "currency": _required_currency(
            net_worth.get("reporting_currency"), context="ledger reporting"
        ),
    }
    if isinstance(raw_financial_structure, dict):
        balance_summary["financial_structure"] = financial_structure
    if include_breakdown:
        balance_summary["assets_breakdown"] = net_worth.get("assets_breakdown", [])

    report = _build_light_report(
        reporting_currency=balance_summary["currency"],
        net_worth=net_worth if not missing_fields else None,
        tx_count=0,
        meta={"query_type": "balance"},
    )
    return {
        "report": report.model_dump(mode="json"),
        "health": _health_to_dict(
            DataHealthReport.partial(
                available=["ledger_sql"],
                failed=[],
                missing_types=missing_fields,
            )
            if missing_fields
            else DataHealthReport.healthy()
        ),
        "balance": balance_summary,
        "summary_text": _SUMMARY_TEXT_BASE["balance"],
    }


async def quant_get_expenses_impl(
    agent: QuantAgent,
    as_of: str | date,
    period: str = "last_month",
    start_date: str | None = None,
    end_date: str | None = None,
    compare_to: str | None = None,
    trailing_months: int | None = None,
    categories: list[str] | None = None,
    exclude_categories: list[str] | None = None,
    min_amount: float | None = None,
    max_amount: float | None = None,
    group_by: str = "category",
    sort_by: str = "amount",
    include_transactions: bool = False,
    top_n: int = 10,
    category_match: str = "exact",
    category_view: str | None = None,
) -> dict[str, Any]:
    analysis_date = date.fromisoformat(as_of) if isinstance(as_of, str) else as_of
    compare_categories = bool(
        compare_to and (group_by or "category").strip().lower() == "category"
    )
    result = await agent.sql_repo.get_expenses_by_period(
        period=period,
        as_of=analysis_date,
        start_date=start_date,
        end_date=end_date,
        compare_to=compare_to,
        categories=categories,
        exclude_categories=exclude_categories,
        min_amount=min_amount,
        max_amount=max_amount,
        group_by=group_by,
        sort_by=sort_by,
        include_transactions=include_transactions,
        top_n=0 if compare_categories else top_n,
        category_match=category_match,
        category_view=category_view,
    )
    currency = _required_currency(result.get("currency"), context="expense breakdown")

    calendar_window: CalendarMonthComparisonWindow | None = None
    if compare_categories and (compare_to or "").strip().lower() == "calendar_month":
        current_start = str(result.get("start_date") or "").strip()
        current_end = str(result.get("end_date") or "").strip()
        if not current_start or not current_end:
            raise ValueError("calendar-month comparison requires bounded current dates")
        calendar_window = CalendarMonthComparisonWindow.resolve(
            current_start_date=date.fromisoformat(current_start),
            current_end_date=date.fromisoformat(current_end),
            trailing_months=trailing_months or 3,
        )
        comparison = result.get("comparison")
        if not isinstance(comparison, dict):
            comparison = {}
            result["comparison"] = comparison
        previous_start, previous_end = calendar_window.trailing_periods[0]
        comparison.update(
            {
                "compare_to": "calendar_month",
                "current_start_date": current_start,
                "current_end_date": current_end,
                "previous_start_date": previous_start.isoformat(),
                "previous_end_date": previous_end.isoformat(),
            }
        )

    if compare_categories and isinstance(result.get("comparison"), dict):
        comparison = result["comparison"]
        previous_start = str(comparison.get("previous_start_date") or "").strip()
        previous_end = str(comparison.get("previous_end_date") or "").strip()
        if previous_start and previous_end:
            comparison_windows = [(previous_start, previous_end)]
            if calendar_window is not None:
                comparison_windows = [
                    (window_start.isoformat(), window_end.isoformat())
                    for window_start, window_end in calendar_window.trailing_periods
                ]

            trailing_results = []
            for window_start, window_end in comparison_windows:
                trailing_results.append(
                    await agent.sql_repo.get_expenses_by_period(
                        period="custom",
                        as_of=analysis_date,
                        start_date=window_start,
                        end_date=window_end,
                        compare_to=None,
                        categories=categories,
                        exclude_categories=exclude_categories,
                        min_amount=min_amount,
                        max_amount=max_amount,
                        group_by=group_by,
                        sort_by=sort_by,
                        include_transactions=False,
                        top_n=0,
                        category_match=category_match,
                        category_view=category_view,
                    )
                )
            previous = trailing_results[0]
            category_comparison = _category_period_comparison(
                current=result.get("categories"),
                previous=previous.get("categories"),
                trailing=trailing_results if calendar_window is not None else None,
                limit=top_n,
                currency=currency,
            )
            comparison["categories"] = category_comparison
            if calendar_window is not None:
                trailing_totals = [
                    Decimal(str(item.get("total_expense") or 0))
                    for item in trailing_results
                ]
                trailing_average = quantize_currency_amount(
                    sum(trailing_totals, Decimal("0")) / Decimal(len(trailing_totals)),
                    currency,
                )
                current_total = Decimal(str(result.get("total_expense") or 0))
                previous_total = trailing_totals[0]
                change_from_previous = quantize_currency_amount(
                    current_total - previous_total,
                    currency,
                )
                change_from_average = quantize_currency_amount(
                    current_total - trailing_average,
                    currency,
                )
                comparison.update(
                    {
                        "prev_total": float(previous_total),
                        "change_amount": float(change_from_previous),
                        "change_pct": (
                            float(
                                (
                                    change_from_previous
                                    / previous_total
                                    * Decimal("100")
                                ).quantize(Decimal("0.01"))
                            )
                            if previous_total > 0
                            else None
                        ),
                        "percentage_state": (
                            "available" if previous_total > 0 else "unavailable"
                        ),
                        "percentage_unavailable_reason": (
                            None if previous_total > 0 else "zero_baseline"
                        ),
                        "alignment": calendar_window.alignment,
                        "trailing_months": len(trailing_results),
                        "trailing_average": float(trailing_average),
                        "change_from_trailing_average": float(change_from_average),
                        "change_from_trailing_average_pct": (
                            float(
                                (
                                    change_from_average
                                    / trailing_average
                                    * Decimal("100")
                                ).quantize(Decimal("0.01"))
                            )
                            if trailing_average > 0
                            else None
                        ),
                        "current_period_state": calendar_window.period_state.value,
                        "trailing_periods": [
                            {
                                "start_date": window_start,
                                "end_date": window_end,
                                "amount": float(total),
                            }
                            for (window_start, window_end), total in zip(
                                comparison_windows,
                                trailing_totals,
                                strict=True,
                            )
                        ],
                    }
                )
            current_rows = (
                result.get("categories")
                if isinstance(result.get("categories"), list)
                else []
            )
            current_by_id = {
                str(
                    item.get("category_id")
                    or item.get("path")
                    or item.get("name")
                    or ""
                ).strip(): item
                for item in current_rows
                if isinstance(item, dict)
            }
            result["categories"] = [
                current_by_id.get(
                    str(
                        item.get("category_id")
                        or item.get("path")
                        or item.get("name")
                        or ""
                    ).strip(),
                    {
                        "category_id": item.get("category_id"),
                        "root_category_id": item.get("root_category_id"),
                        "name": item.get("name"),
                        "path": item.get("path"),
                        "category_view": item.get("category_view"),
                        "amount": item.get("current_amount", 0),
                        "percentage": item.get("current_percentage", 0),
                    },
                )
                for item in category_comparison
            ]

    expenses = [
        {
            "category_id": item.get("category_id"),
            "root_category_id": item.get("root_category_id"),
            "name": str(item["name"]),
            "path": str(item.get("path") or item["name"]),
            "amount": _required_financial_float(
                item, "amount", context="expense category"
            ),
            "currency": currency,
            "category_view": str(item.get("category_view") or "full_path"),
        }
        for item in result.get("categories", [])
    ]

    meta: dict[str, Any] = {
        "query_type": "expense_breakdown",
        "period": result.get("period", period),
        "total_expense": _required_financial_float(
            result, "total_expense", context="expense breakdown"
        ),
        "group_by": group_by,
    }
    if result.get("comparison"):
        meta["comparison"] = result["comparison"]
    if result.get("trend"):
        meta["has_trend"] = True

    report = _build_light_report(
        reporting_currency=currency,
        expenses=expenses,
        tx_count=int(result["matched_transaction_count"]),
        meta=meta,
    )
    return {
        "report": report.model_dump(mode="json"),
        "health": _health_to_dict(
            DataHealthReport.healthy()
            if _flow_breakdown_has_source_activity(result)
            else DataHealthReport.empty()
        ),
        "expense_breakdown": result,
        "summary_text": _SUMMARY_TEXT_BASE["expenses"],
    }


def _category_period_comparison(
    *,
    current: Any,
    previous: Any,
    trailing: list[dict[str, Any]] | None = None,
    limit: int,
    currency: str = "HKD",
) -> list[dict[str, Any]]:
    """Join two producer category snapshots and calculate exact deltas."""

    def _rows_by_identity(raw: Any) -> dict[str, dict[str, Any]]:
        if not isinstance(raw, list):
            return {}
        rows: dict[str, dict[str, Any]] = {}
        for item in raw:
            if not isinstance(item, dict):
                continue
            identity = str(
                item.get("category_id") or item.get("path") or item.get("name") or ""
            ).strip()
            if identity:
                rows[identity] = item
        return rows

    current_by_id = _rows_by_identity(current)
    previous_by_id = _rows_by_identity(previous)
    trailing_rows = [
        _rows_by_identity(item.get("categories")) for item in trailing or []
    ]
    comparisons: list[dict[str, Any]] = []
    identities = current_by_id.keys() | previous_by_id.keys()
    for rows in trailing_rows:
        identities |= rows.keys()
    for identity in identities:
        current_row = current_by_id.get(identity, {})
        previous_row = previous_by_id.get(identity, {})
        descriptor = current_row or previous_row
        current_amount = Decimal(str(current_row.get("amount") or 0))
        previous_amount = Decimal(str(previous_row.get("amount") or 0))
        current_percentage = Decimal(str(current_row.get("percentage") or 0))
        previous_percentage = Decimal(str(previous_row.get("percentage") or 0))
        change_amount = current_amount - previous_amount
        change_percentage = (
            ((change_amount / previous_amount) * Decimal("100")).quantize(
                Decimal("0.01")
            )
            if previous_amount > 0
            else None
        )
        comparison = {
            "category_id": descriptor.get("category_id"),
            "root_category_id": descriptor.get("root_category_id"),
            "name": str(descriptor.get("name") or identity),
            "path": str(descriptor.get("path") or descriptor.get("name") or identity),
            "category_view": str(descriptor.get("category_view") or "full_path"),
            "current_amount": float(current_amount),
            "previous_amount": float(previous_amount),
            "change_amount": float(change_amount),
            "change_pct": (
                float(change_percentage) if change_percentage is not None else None
            ),
            "current_percentage": float(current_percentage),
            "previous_percentage": float(previous_percentage),
            "share_change_points": float(current_percentage - previous_percentage),
        }
        if trailing_rows:
            period_amounts = [
                Decimal(str(rows.get(identity, {}).get("amount") or 0))
                for rows in trailing_rows
            ]
            trailing_average = quantize_currency_amount(
                sum(period_amounts, Decimal("0")) / Decimal(len(period_amounts)),
                currency,
            )
            change_from_average = quantize_currency_amount(
                current_amount - trailing_average,
                currency,
            )
            comparison.update(
                {
                    "trailing_average": float(trailing_average),
                    "change_from_trailing_average": float(change_from_average),
                    "change_from_trailing_average_pct": (
                        float(
                            (
                                change_from_average / trailing_average * Decimal("100")
                            ).quantize(Decimal("0.01"))
                        )
                        if trailing_average > 0
                        else None
                    ),
                    "trailing_periods": [
                        {
                            "start_date": str(item.get("start_date") or ""),
                            "end_date": str(item.get("end_date") or ""),
                            "amount": float(amount),
                        }
                        for item, amount in zip(
                            trailing or [],
                            period_amounts,
                            strict=True,
                        )
                    ],
                }
            )
        comparisons.append(comparison)
    comparisons.sort(
        key=lambda item: (
            abs(Decimal(str(item["change_amount"]))),
            str(item["path"]),
        ),
        reverse=True,
    )
    return comparisons if limit <= 0 else comparisons[:limit]


async def quant_get_income_impl(
    agent: QuantAgent,
    as_of: str | date,
    period: str = "last_month",
    start_date: str | None = None,
    end_date: str | None = None,
    compare_to: str | None = None,
    categories: list[str] | None = None,
    exclude_categories: list[str] | None = None,
    min_amount: float | None = None,
    max_amount: float | None = None,
    group_by: str = "category",
    sort_by: str = "amount",
    include_transactions: bool = False,
    top_n: int = 10,
    category_match: str = "exact",
    category_view: str | None = None,
) -> dict[str, Any]:
    analysis_date = date.fromisoformat(as_of) if isinstance(as_of, str) else as_of
    result = await agent.sql_repo.get_income_by_period(
        period=period,
        as_of=analysis_date,
        start_date=start_date,
        end_date=end_date,
        compare_to=compare_to,
        categories=categories,
        exclude_categories=exclude_categories,
        min_amount=min_amount,
        max_amount=max_amount,
        group_by=group_by,
        sort_by=sort_by,
        include_transactions=include_transactions,
        top_n=top_n,
        category_match=category_match,
        category_view=category_view,
    )
    currency = _required_currency(result.get("currency"), context="income breakdown")
    incomes = [
        {
            "category_id": item.get("category_id"),
            "root_category_id": item.get("root_category_id"),
            "name": str(item["name"]),
            "path": str(item.get("path") or item["name"]),
            "amount": _required_financial_float(
                item, "amount", context="income source"
            ),
            "currency": currency,
            "category_view": str(item.get("category_view") or "full_path"),
        }
        for item in result.get("sources", [])
    ]
    report = _build_light_report(
        reporting_currency=currency,
        incomes=incomes,
        tx_count=int(result["matched_transaction_count"]),
        meta={
            "query_type": "income_breakdown",
            "period": result.get("period", period),
            "total_income": _required_financial_float(
                result, "total_income", context="income breakdown"
            ),
        },
    )
    return {
        "report": report.model_dump(mode="json"),
        "health": _health_to_dict(
            DataHealthReport.healthy()
            if _flow_breakdown_has_source_activity(result)
            else DataHealthReport.empty()
        ),
        "income_breakdown": result,
        "summary_text": _SUMMARY_TEXT_BASE["income"],
    }


async def quant_get_cashflow_impl(
    agent: QuantAgent,
    months: int = 6,
    as_of: str | date | None = None,
) -> dict[str, Any]:
    analysis_date = (
        date.fromisoformat(as_of) if isinstance(as_of, str) else as_of
    ) or ledger_business_date()
    window = CashFlowWindow.resolve(
        mode=CashFlowWindowMode.TRAILING_MONTHS,
        months=months,
        as_of=analysis_date,
    )
    cash_flow = await agent.sql_repo.get_monthly_cashflow(window=window)
    reporting_currency = _required_currency(
        await agent.sql_repo.get_reporting_currency(),
        context="ledger reporting",
    )
    report = _build_light_report(
        reporting_currency=reporting_currency,
        cash_flow=cash_flow,
        tx_count=sum(int(item["transaction_count"]) for item in cash_flow),
        meta={
            "query_type": "cashflow",
            "months": months,
            "cash_flow_window": window.metadata(),
        },
    )
    income_total = sum(
        Decimal(str(item.get("income") or 0))
        for item in cash_flow
        if isinstance(item, dict)
    )
    expense_total = sum(
        Decimal(str(item.get("expense") or 0))
        for item in cash_flow
        if isinstance(item, dict)
    )
    return {
        "report": report.model_dump(mode="json"),
        "health": _health_to_dict(
            DataHealthReport.healthy()
            if cash_flow_has_activity(cash_flow)
            else DataHealthReport.empty()
        ),
        "cash_flow": cash_flow,
        "cash_flow_summary": {
            "income_total": float(income_total),
            "expense_total": float(expense_total),
            "net_total": float(income_total - expense_total),
            "month_count": len(cash_flow),
        },
        "cash_flow_window": window.metadata(),
        "reporting_currency": reporting_currency,
        "summary_text": _SUMMARY_TEXT_BASE["cashflow"],
    }


async def quant_account_snapshot_impl(
    agent: QuantAgent,
    account_id: str | None = None,
) -> dict[str, Any]:
    if not account_id or not str(account_id).strip():
        return {
            "account": None,
            "health": _health_to_dict(
                DataHealthReport.empty(action_required="select_account")
            ),
            "summary_text": "No account was selected.",
        }

    normalized_account_id = str(account_id).strip()
    ledger_id, owner_user_id = await _agent_ledger_scope(agent)
    preview = await LedgerAccountRepository(
        ledger_id=ledger_id,
        market_data_provider=agent.market_data_provider,
        owner_user_id=owner_user_id,
    ).get_account_preview(normalized_account_id)
    if preview is None:
        return {
            "account": None,
            "health": _health_to_dict(
                DataHealthReport.empty(action_required="select_account")
            ),
            "summary_text": "The selected account was not found.",
        }

    account = preview["account"]
    currency = _required_currency(account.get("currency_code"), context="account")
    balance = _required_financial_float(account, "current_balance", context="account")
    name = str(account.get("name") or normalized_account_id)
    account_snapshot = {
        "id": account.get("id"),
        "name": name,
        "type": account.get("type"),
        "currency_code": currency,
        "current_balance": balance,
        "account_role": account.get("account_role"),
        "include_net_worth": bool(account.get("include_net_worth")),
        "card_network": str(account.get("card_network") or "generic"),
        "last_activity_date": account.get("last_activity_date"),
    }
    return to_jsonable_python(
        {
            "account": account_snapshot,
            "health": _health_to_dict(DataHealthReport.healthy()),
            "summary_text": "The selected account snapshot was retrieved.",
        },
        temporal_mode="iso8601",
        timedelta_mode="iso8601",
    )


async def _agent_ledger_scope(agent: QuantAgent) -> tuple[str, str | None]:
    sql_repo = agent.sql_repo
    ledger_id = str(await sql_repo.resolved_ledger_id()).strip()
    if not ledger_id:
        raise RuntimeError("Quant ledger-backed reads require a ledger identity")
    owner_user_id = (
        sql_repo.owner_user_id or get_runtime_user_id() or get_ledger_owner_user_id()
    )
    return ledger_id, owner_user_id
