"""Canonical financial analysis operations shared by domain query execution."""

from __future__ import annotations

import dataclasses
from datetime import date
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from vestry.agents.quant.models import FinancialStructure
from vestry.domain.health import DataHealthReport
from vestry.ledger.analysis_scope import FinancialAnalysisScope
from vestry.ledger.cashflow_windows import (
    CalendarMonthComparisonWindow,
    CashFlowWindow,
)

if TYPE_CHECKING:
    from vestry.agents.quant import QuantAgent


import structlog

logger = structlog.get_logger(__name__)


def _required_currency(value: object, *, context: str) -> str:
    currency = str(value or "").strip().upper()
    if len(currency) != 3 or not currency.isalpha():
        raise RuntimeError(f"{context} currency must be a three-letter code")
    return currency


def _health_to_dict(health: DataHealthReport) -> dict[str, Any]:
    return dataclasses.asdict(health)


# Fixed, number-free base phrases per tool kind. These become the model-visible
# summary once these tools are projected to evidence-only, so they must contain
# no visible quantities under the attribution parser.
_SUMMARY_TEXT_BASE: dict[str, str] = {
    "balance": "Net worth and balance sheet retrieved from the ledger.",
    "expenses": "Expense breakdown by category retrieved from the ledger.",
    "income": "Income breakdown by source retrieved from the ledger.",
    "cashflow": "Monthly cash flow series retrieved from the ledger.",
}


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


async def health(
    agent: QuantAgent,
    window: CashFlowWindow,
) -> dict[str, Any]:
    report = await agent.perform_health(window=window)
    report_dict = _annotate_deep_scan_report_dict(
        report.model_dump(mode="json"),
        cash_flow_months=window.months,
    )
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
        "health": _health_to_dict(health),
    }


async def balance(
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
    currency = _required_currency(
        net_worth.get("reporting_currency"), context="ledger reporting"
    )
    financial_structure = (
        FinancialStructure.model_validate(raw_financial_structure)
        .in_reporting_currency(currency)
        .model_dump(mode="json", exclude_unset=True)
        if isinstance(raw_financial_structure, dict)
        else {}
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
        "currency": currency,
        "coverage": net_worth.get("coverage"),
    }
    if isinstance(raw_financial_structure, dict):
        balance_summary["financial_structure"] = financial_structure
    if include_breakdown:
        balance_summary["assets_breakdown"] = net_worth.get("assets_breakdown", [])
        balance_summary["positions"] = net_worth.get("positions", [])

    return {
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


async def expenses(
    agent: QuantAgent,
    as_of: str | date,
    period: str = "last_month",
    start_date: str | None = None,
    end_date: str | None = None,
    compare_to: str | None = None,
    comparison_months: int = 3,
    categories: list[str] | None = None,
    exclude_categories: list[str] | None = None,
    min_amount: float | None = None,
    max_amount: float | None = None,
    group_by: str | None = None,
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
    calendar_window: CalendarMonthComparisonWindow | None = None
    if compare_categories and (compare_to or "").strip().lower() == "calendar_month":
        current_start = str(result.get("start_date") or "").strip()
        current_end = str(result.get("end_date") or "").strip()
        if not current_start or not current_end:
            raise ValueError("calendar-month comparison requires bounded current dates")
        calendar_window = CalendarMonthComparisonWindow.resolve(
            current_start_date=date.fromisoformat(current_start),
            current_end_date=date.fromisoformat(current_end),
            trailing_months=comparison_months,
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
            )
            comparison["categories"] = category_comparison
            if calendar_window is not None:
                trailing_totals = [
                    Decimal(str(item.get("total_expense") or 0))
                    for item in trailing_results
                ]
                trailing_average = sum(trailing_totals, Decimal("0")) / Decimal(
                    len(trailing_totals)
                )
                current_total = Decimal(str(result.get("total_expense") or 0))
                previous_total = trailing_totals[0]
                change_from_previous = current_total - previous_total
                change_from_average = current_total - trailing_average
                comparison.update(
                    {
                        "prev_total": previous_total,
                        "change_amount": change_from_previous,
                        "change_pct": (
                            change_from_previous / previous_total * Decimal("100")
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
                        "trailing_average": trailing_average,
                        "change_from_trailing_average": change_from_average,
                        "change_from_trailing_average_pct": (
                            change_from_average / trailing_average * Decimal("100")
                            if trailing_average > 0
                            else None
                        ),
                        "current_period_state": calendar_window.period_state.value,
                        "trailing_periods": [
                            {
                                "start_date": window_start,
                                "end_date": window_end,
                                "amount": total,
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

    return {
        # A successful aggregate query is available even when its count is zero.
        "health": _health_to_dict(DataHealthReport.healthy()),
        "expense_breakdown": result,
        "summary_text": _SUMMARY_TEXT_BASE["expenses"],
    }


def _category_period_comparison(
    *,
    current: Any,
    previous: Any,
    trailing: list[dict[str, Any]] | None = None,
    limit: int,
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
            change_amount / previous_amount * Decimal("100")
            if previous_amount > 0
            else None
        )
        comparison = {
            "category_id": descriptor.get("category_id"),
            "root_category_id": descriptor.get("root_category_id"),
            "name": str(descriptor.get("name") or identity),
            "path": str(descriptor.get("path") or descriptor.get("name") or identity),
            "category_view": str(descriptor.get("category_view") or "full_path"),
            "current_amount": current_amount,
            "previous_amount": previous_amount,
            "change_amount": change_amount,
            "change_pct": change_percentage,
            "current_percentage": current_percentage,
            "previous_percentage": previous_percentage,
            "share_change_points": current_percentage - previous_percentage,
        }
        if trailing_rows:
            period_amounts = [
                Decimal(str(rows.get(identity, {}).get("amount") or 0))
                for rows in trailing_rows
            ]
            trailing_average = sum(period_amounts, Decimal("0")) / Decimal(
                len(period_amounts)
            )
            change_from_average = current_amount - trailing_average
            comparison.update(
                {
                    "trailing_average": trailing_average,
                    "change_from_trailing_average": change_from_average,
                    "change_from_trailing_average_pct": (
                        change_from_average / trailing_average * Decimal("100")
                        if trailing_average > 0
                        else None
                    ),
                    "trailing_periods": [
                        {
                            "start_date": str(item.get("start_date") or ""),
                            "end_date": str(item.get("end_date") or ""),
                            "amount": amount,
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


async def income(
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
    group_by: str | None = None,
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
    _required_currency(result.get("currency"), context="income breakdown")
    return {
        "health": _health_to_dict(DataHealthReport.healthy()),
        "income_breakdown": result,
        "summary_text": _SUMMARY_TEXT_BASE["income"],
    }


async def cashflow(
    agent: QuantAgent,
    *,
    window: CashFlowWindow,
) -> dict[str, Any]:
    scope = FinancialAnalysisScope.create(
        ledger_id=await agent.sql_repo.resolved_ledger_id(),
        window=window,
        reporting_currency=await agent.sql_repo.get_reporting_currency(),
    )
    cash_flow = await agent.sql_repo.get_monthly_cashflow(scope=scope)
    reporting_currency = scope.reporting_currency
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
        "health": _health_to_dict(
            DataHealthReport.healthy() if cash_flow else DataHealthReport.empty()
        ),
        "cash_flow": cash_flow,
        "cash_flow_summary": {
            "income_total": income_total,
            "expense_total": expense_total,
            "net_total": income_total - expense_total,
            "month_count": len(cash_flow),
            "monthly_average": {
                metric: format(total / len(cash_flow), "f")
                for metric, total in (
                    ("income", income_total),
                    ("expense", expense_total),
                    ("net", income_total - expense_total),
                )
            },
        }
        if cash_flow
        else None,
        "cash_flow_window": window.metadata(),
        "analysis_scope": {
            **scope.metadata(include_fingerprint=False),
            "as_of": window.as_of.isoformat(),
        },
        "reporting_currency": reporting_currency,
        "summary_text": _SUMMARY_TEXT_BASE["cashflow"],
    }
