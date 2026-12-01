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
    CashFlowWindow,
    PeriodComparisonWindow,
    amount_change,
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
    category_mode = (
        compare_to if (group_by or "category").strip().lower() == "category" else None
    )
    filters = {
        "as_of": analysis_date,
        "categories": categories,
        "exclude_categories": exclude_categories,
        "min_amount": min_amount,
        "max_amount": max_amount,
        "group_by": "category" if category_mode else group_by,
        "sort_by": sort_by,
        "top_n": 0 if category_mode else top_n,
        "category_match": category_match,
        "category_view": category_view,
    }
    result = await agent.sql_repo.get_expenses_by_period(
        period=period,
        start_date=start_date,
        end_date=end_date,
        compare_to=None if category_mode else compare_to,
        include_transactions=include_transactions,
        **filters,
    )
    if category_mode:
        window = PeriodComparisonWindow.resolve(
            compare_to=category_mode,
            current_start_date=date.fromisoformat(result["start_date"])
            if result["start_date"]
            else None,
            current_end_date=date.fromisoformat(result["end_date"])
            if result["end_date"]
            else None,
            trailing_months=comparison_months,
        )
        historical = [
            await agent.sql_repo.get_expenses_by_period(
                period="custom",
                start_date=start.isoformat(),
                end_date=end.isoformat(),
                compare_to=None,
                include_transactions=False,
                **filters,
            )
            for start, end in window.trailing_periods
        ]
        current_total = Decimal(str(result["total_expense"]))
        previous_totals = [Decimal(str(row["total_expense"])) for row in historical]
        comparison = window.comparison(current_total, previous_totals[0])
        if window.period_state is not None:
            comparison.update(
                _trailing_comparison(current_total, previous_totals, historical),
                alignment=window.alignment,
                trailing_months=len(historical),
                current_period_state=window.period_state.value,
            )
        current_categories = _categories_by_identity(result["categories"])
        historical_categories = [
            _categories_by_identity(row["categories"]) for row in historical
        ]
        category_comparison = _category_period_comparison(
            current_categories,
            historical_categories,
            historical if window.period_state is not None else [],
            top_n,
        )
        result["comparison"] = {**comparison, "categories": category_comparison}
        result["categories"] = [
            current_categories.get(
                _category_identity(item),
                {
                    **{
                        key: item[key]
                        for key in (
                            "category_id",
                            "root_category_id",
                            "name",
                            "path",
                            "category_view",
                        )
                    },
                    "amount": item["current_amount"],
                    "percentage": item["current_percentage"],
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


def _category_identity(row: dict[str, Any]) -> str:
    return str(
        row.get("category_id") or row.get("path") or row.get("name") or ""
    ).strip()


def _categories_by_identity(rows: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {identity: row for row in rows if (identity := _category_identity(row))}


def _trailing_comparison(
    current: Decimal, amounts: list[Decimal], periods: list[dict[str, Any]]
) -> dict[str, Any]:
    average = sum(amounts, Decimal(0)) / len(amounts)
    delta, percentage = amount_change(current, average)
    return {
        "trailing_average": average,
        "change_from_trailing_average": delta,
        "change_from_trailing_average_pct": percentage,
        "trailing_periods": [
            {
                "start_date": period["start_date"],
                "end_date": period["end_date"],
                "amount": amount,
            }
            for period, amount in zip(periods, amounts, strict=True)
        ],
    }


def _category_period_comparison(
    current_by_id: dict[str, dict[str, Any]],
    historical: list[dict[str, dict[str, Any]]],
    trailing_periods: list[dict[str, Any]],
    limit: int,
) -> list[dict[str, Any]]:
    """Rank all observed categories by absolute change from the prior period."""
    previous_by_id = historical[0]
    comparisons: list[dict[str, Any]] = []
    descriptors = {
        key: row for rows in reversed(historical) for key, row in rows.items()
    }
    descriptors.update(current_by_id)
    for identity, descriptor in descriptors.items():
        current_row = current_by_id.get(identity, {})
        previous_row = previous_by_id.get(identity, {})
        current_amount = Decimal(str(current_row.get("amount") or 0))
        previous_amount = Decimal(str(previous_row.get("amount") or 0))
        current_percentage = Decimal(str(current_row.get("percentage") or 0))
        previous_percentage = Decimal(str(previous_row.get("percentage") or 0))
        change_amount, change_percentage = amount_change(
            current_amount, previous_amount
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
        if trailing_periods:
            amounts = [
                Decimal(str(rows.get(identity, {}).get("amount") or 0))
                for rows in historical
            ]
            comparison.update(
                _trailing_comparison(current_amount, amounts, trailing_periods)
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
