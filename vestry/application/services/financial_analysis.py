"""Canonical financial analysis operations shared by domain query execution."""

from __future__ import annotations

import dataclasses
from datetime import date
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from vestry.domain.financial_metrics import (
    MonthlyCashFlow,
    RunwayMetric,
    calculate_burn_statistics,
)
from vestry.domain.health import DataHealthReport
from vestry.financial.models import FinancialStructure
from vestry.ledger.analysis_scope import FinancialAnalysisScope
from vestry.ledger.cashflow_windows import (
    CashFlowWindow,
    PeriodComparisonWindow,
    amount_change,
)
from vestry.ledger.currencies import quantize_currency_amount

if TYPE_CHECKING:
    from vestry.ledger.repositories.analytics import LedgerAnalyticsRepository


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


async def health(
    repo: LedgerAnalyticsRepository,
    window: CashFlowWindow,
) -> dict[str, Any]:
    from vestry.financial.reports import health_metrics

    inputs = await health_inputs(repo=repo, window=window)
    metrics = health_metrics(
        cash_flow=inputs["cash_flow"],
        reporting_currency=inputs["reporting_currency"],
        net_worth=inputs["net_worth"],
        resilience_floor=inputs["resilience_floor"],
        burn_stats=inputs["burn_stats"],
        runway=inputs["runway"],
    )
    report_dict = {
        "metrics": metrics.model_dump(mode="json"),
        "meta": {
            "query_type": "health",
            "cash_flow_months": window.months,
            "analysis_scope": inputs["analysis_scope"],
            "transactions_analyzed": inputs["tx_count"],
        },
    }
    source_issues = inputs["source_issues"]
    if isinstance(source_issues, list) and source_issues:
        report_dict["meta"]["source_issues"] = source_issues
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
    repo: LedgerAnalyticsRepository,
    include_breakdown: bool = False,
    as_of: str | date | None = None,
) -> dict[str, Any]:
    analysis_date = date.fromisoformat(as_of) if isinstance(as_of, str) else as_of
    net_worth = await (
        repo.get_net_worth(as_of=analysis_date)
        if analysis_date is not None
        else repo.get_net_worth()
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
    repo: LedgerAnalyticsRepository,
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
    result = await repo.get_expenses_by_period(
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
            await repo.get_expenses_by_period(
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
                    "transaction_count": 0,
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
    repo: LedgerAnalyticsRepository,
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
    result = await repo.get_income_by_period(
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


async def month_to_date(repo: LedgerAnalyticsRepository, as_of: str) -> dict[str, Any]:
    from vestry.financial.reports import month_to_date_amounts

    currency = await repo.get_reporting_currency()
    periods = await repo.get_mtd_comparisons(as_of=date.fromisoformat(as_of))
    expense, income = month_to_date_amounts(
        reporting_currency=currency,
        expense_mtd_month=periods["expense"],
        income_mtd_month=periods["income"],
    )
    return {
        "metrics": {"expense_mtd_month": expense, "income_mtd_month": income},
        "health": _health_to_dict(DataHealthReport.healthy()),
        "reporting_currency": currency,
    }


async def cashflow(
    repo: LedgerAnalyticsRepository,
    *,
    window: CashFlowWindow,
) -> dict[str, Any]:
    scope = FinancialAnalysisScope.create(
        ledger_id=await repo.resolved_ledger_id(),
        window=window,
        reporting_currency=await repo.get_reporting_currency(),
    )
    cash_flow = await repo.get_monthly_cashflow(scope=scope)
    return cashflow_result(cash_flow, scope.metadata(include_fingerprint=False))


def cashflow_result(cash_flow, scope):
    reporting_currency = scope["reporting_currency"]
    window = scope["window"]
    monthly = MonthlyCashFlow.from_rows(cash_flow)
    return {
        "health": _health_to_dict(
            DataHealthReport.healthy() if cash_flow else DataHealthReport.empty()
        ),
        "cash_flow": cash_flow,
        "cash_flow_summary": {
            "income_total": monthly.total.income,
            "expense_total": monthly.total.expense,
            "net_total": monthly.total.net,
            "month_count": len(monthly.rows),
            "monthly_average": {
                "income": format(monthly.average.income, "f"),
                "expense": format(monthly.average.expense, "f"),
                "net": format(monthly.average.net, "f"),
            },
        }
        if cash_flow
        else None,
        "cash_flow_window": window,
        "analysis_scope": {
            **scope,
            "as_of": window["as_of"],
        },
        "reporting_currency": reporting_currency,
        "summary_text": _SUMMARY_TEXT_BASE["cashflow"],
    }


async def health_inputs(
    *,
    repo: LedgerAnalyticsRepository,
    window: CashFlowWindow,
    tag: str | None = None,
    include_categories: bool = False,
) -> dict[str, Any]:
    """The shared window calculation used by VQL and the financial dashboard."""
    analysis_date = window.as_of
    analysis_scope = FinancialAnalysisScope.create(
        ledger_id=await repo.resolved_ledger_id(),
        window=window,
        reporting_currency=await repo.get_reporting_currency(),
    )

    cashflow_breakdowns = await repo.get_cashflow_breakdowns(
        scope=analysis_scope, tag=tag, include_categories=include_categories
    )
    try:
        resilience_floor_inputs = await repo.get_resilience_floor_inputs(
            as_of=analysis_date, horizon_days=30
        )
        source_issues = []
    except Exception as exc:
        logger.warning("resilience_floor_unavailable", error=str(exc))
        resilience_floor_inputs = {}
        source_issues = ["resilience_floor_inputs"]
    cash_flow, expenses, incomes, fixed_cash_flow, daily_cash_flow = cashflow_breakdowns

    monthly = MonthlyCashFlow.from_rows(cash_flow)
    net_worth = await repo.get_net_worth(
        avg_monthly_expense=monthly.average.expense,
        as_of=analysis_date,
        exact=True,
    )
    reporting_currency = str(net_worth.get("reporting_currency") or "").strip().upper()
    if not reporting_currency:
        raise RuntimeError("canonical ledger reporting currency is missing")
    if reporting_currency != analysis_scope.reporting_currency:
        raise RuntimeError("analysis scope reporting currency changed")

    necessary_by_period: dict[str, Decimal] = {}
    for row in (*fixed_cash_flow, *daily_cash_flow):
        period = str(row["period"])
        necessary_by_period[period] = necessary_by_period.get(
            period, Decimal(0)
        ) + Decimal(str(row["expense"]))
    cash_flow_periods = [str(row["period"]) for row in cash_flow]
    necessary_monthly_expense = (
        sum(necessary_by_period.get(period, Decimal(0)) for period in cash_flow_periods)
        / len(cash_flow_periods)
        if cash_flow_periods
        else Decimal(0)
    )

    resilience_floor = resilience_floor_amount(
        inputs=resilience_floor_inputs,
        necessary_monthly_expense=necessary_monthly_expense,
        reporting_currency=reporting_currency,
    )
    posted_count = sum(int(row["transaction_count"]) for row in cash_flow)
    financial_structure = net_worth.get("financial_structure")
    liquid_assets = (
        financial_structure.get("liquid_assets")
        if financial_structure is not None
        else None
    )
    runway = (
        RunwayMetric.from_net_flow(
            liquid_assets=liquid_assets, average_net=monthly.average.net
        )
        if posted_count and liquid_assets is not None
        else RunwayMetric.unavailable()
    )
    return {
        "expenses": expenses[:10],
        "incomes": incomes[:10],
        "cash_flow": monthly,
        "burn_stats": calculate_burn_statistics(
            [max(-float(row["net"]), 0.0) for row in cash_flow]
        ),
        "runway": runway,
        "tx_count": posted_count,
        "reporting_currency": reporting_currency,
        "net_worth": net_worth,
        "resilience_floor": resilience_floor,
        "analysis_scope": analysis_scope.metadata(),
        "source_issues": source_issues,
    }


def resilience_floor_amount(
    *,
    inputs: dict[str, Any],
    necessary_monthly_expense: Decimal,
    reporting_currency: str,
) -> dict[str, Any] | None:
    target_months = inputs.get("target_months")
    if target_months is None:
        return None
    input_currency = str(inputs["currency"])
    if input_currency != reporting_currency:
        raise RuntimeError("resilience floor reporting currency changed")
    target = Decimal(str(target_months))
    necessary = Decimal(str(necessary_monthly_expense))
    upcoming_30d = Decimal(str(inputs["upcoming_deterministic_payments_30d"]))
    debt_service_30d = Decimal(str(inputs["minimum_debt_service_30d"]))

    def money(value: Decimal) -> float:
        return float(quantize_currency_amount(value, reporting_currency))

    return {
        "value": money(necessary * target + upcoming_30d + debt_service_30d),
        "currency": reporting_currency,
        "necessary_monthly_expense": money(necessary),
        "target_months": float(target),
        "upcoming_deterministic_payments_30d": money(upcoming_30d),
        "minimum_debt_service_30d": money(debt_service_30d),
        "horizon_days": int(inputs["horizon_days"]),
        "as_of": str(inputs["as_of"]),
        "method": (
            "necessary_monthly_expense * target_months "
            "+ upcoming_deterministic_payments_30d "
            "+ minimum_debt_service_30d"
        ),
    }
