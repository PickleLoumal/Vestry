"""
Reporting helpers for QuantAgent.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from vestry.agents.quant.models import (
    AccountActivityDayPoint,
    AccountActivitySeries,
    AssetBreakdownItem,
    BurnRate,
    CashFlowItem,
    CategorySummary,
    ExpenseChartAverages,
    ExpenseMtdMonthComparison,
    ExpenseOverviewDayCategory,
    ExpenseOverviewDayPoint,
    ExpenseOverviewOneMonth,
    FinancialStructure,
    IncomeMtdMonthComparison,
    IncomeOverviewDayPoint,
    IncomeOverviewOneMonth,
    NetWorth,
    QuantMetrics,
    QuantReport,
    ResilienceFloor,
)
from vestry.domain.financial_metrics import RunwayMetric, SavingsRate
from vestry.ledger.currencies import quantize_currency_amount


def _money(value: Decimal | int | float | str, currency: str) -> float:
    return float(quantize_currency_amount(Decimal(str(value)), currency))


def _expense_chart_averages(
    sorted_cash_flow: list[CashFlowItem],
    one_month_daily_avg: float,
    reporting_currency: str,
) -> ExpenseChartAverages:
    exps = [Decimal(str(c.expense)) for c in sorted_cash_flow]
    n = len(exps)

    def tail_mean(k: int) -> float:
        if n == 0 or k <= 0:
            return 0.0
        take = min(k, n)
        slice_ = exps[-take:]
        return _money(sum(slice_) / len(slice_), reporting_currency)

    return ExpenseChartAverages(
        one_month_daily=_money(one_month_daily_avg, reporting_currency),
        three_month=tail_mean(3),
        six_month=tail_mean(6),
        one_year=tail_mean(12),
        all_months=tail_mean(n),
    )


def build_report(
    expenses: list[dict[str, Any]],
    incomes: list[dict[str, Any]],
    cash_flow: list[dict[str, Any]],
    burn_stats: dict[str, Any],
    runway: RunwayMetric,
    tx_count: int,
    reporting_currency: str,
    net_worth: dict[str, Any] | None = None,
    account_activity: AccountActivitySeries | None = None,
    expense_overview_1m: dict[str, Any] | None = None,
    expense_mtd_month: dict[str, Any] | None = None,
    income_overview_1m: dict[str, Any] | None = None,
    income_mtd_month: dict[str, Any] | None = None,
    resilience_floor: dict[str, Any] | None = None,
    analysis_scope: dict[str, Any] | None = None,
) -> QuantReport:
    """Assemble the canonical ledger-backed Quant report."""

    # Convert dicts to Pydantic models

    burn_rate_model = BurnRate(
        mean=_money(burn_stats["mean"], reporting_currency),
        median=_money(burn_stats["median"], reporting_currency),
        std=_money(burn_stats["std"], reporting_currency),
        mad=_money(burn_stats["mad"], reporting_currency),
    )

    cash_flow_models = [
        CashFlowItem(
            period=str(item["period"]),
            income=_money(item["income"], reporting_currency),
            expense=_money(item["expense"], reporting_currency),
            net=_money(item["net"], reporting_currency),
            is_partial=bool(item["is_partial"]),
            transaction_count=int(item["transaction_count"]),
        )
        for item in cash_flow
    ]
    sorted_cash_flow_models = sorted(cash_flow_models, key=lambda x: x.period)
    net_worth_model = None
    if net_worth:
        net_worth_currency = str(net_worth["reporting_currency"])
        if net_worth_currency != reporting_currency:
            raise RuntimeError("net worth reporting currency changed")
        items = [
            AssetBreakdownItem(
                name=str(item["name"]),
                value=_money(item["value"], reporting_currency),
                allocation=float(item["allocation"]),
            )
            for item in net_worth.get("assets_breakdown", [])
        ]

        # Build financial_structure if present
        financial_structure = None
        if "financial_structure" in net_worth:
            structure = net_worth["financial_structure"]
            coverage = structure["liquidity_coverage"]
            financial_structure = FinancialStructure(
                liquidity_coverage={
                    "state": coverage["state"],
                    "months": coverage["months"],
                    "liquid_assets": (
                        _money(coverage["liquid_assets"], reporting_currency)
                        if coverage["liquid_assets"] is not None
                        else None
                    ),
                    "average_monthly_expense": (
                        _money(coverage["average_monthly_expense"], reporting_currency)
                        if coverage["average_monthly_expense"] is not None
                        else None
                    ),
                    "reason": coverage.get("reason"),
                },
                mortgage_debt=(
                    _money(structure["mortgage_debt"], reporting_currency)
                    if structure["mortgage_debt"] is not None
                    else None
                ),
                other_debt=(
                    _money(structure["other_debt"], reporting_currency)
                    if structure["other_debt"] is not None
                    else None
                ),
                installment_commitments=_money(
                    structure["installment_commitments"], reporting_currency
                ),
                liquid_assets=(
                    _money(structure["liquid_assets"], reporting_currency)
                    if structure["liquid_assets"] is not None
                    else None
                ),
            )

        net_worth_model = NetWorth(
            total_assets=_money(net_worth["total_assets"], reporting_currency),
            total_liabilities=_money(
                net_worth["total_liabilities"], reporting_currency
            ),
            net_worth=_money(net_worth["net_worth"], reporting_currency),
            reporting_currency=reporting_currency,
            assets_breakdown=items,
            financial_structure=financial_structure,
        )

    # Calculate averages
    avg_inc = (
        _money(
            sum(Decimal(str(c.income)) for c in cash_flow_models)
            / len(cash_flow_models),
            reporting_currency,
        )
        if cash_flow_models
        else 0.0
    )
    avg_exp = (
        _money(
            sum(Decimal(str(c.expense)) for c in cash_flow_models)
            / len(cash_flow_models),
            reporting_currency,
        )
        if cash_flow_models
        else 0.0
    )
    avg_net = (
        _money(
            sum(Decimal(str(c.net)) for c in cash_flow_models) / len(cash_flow_models),
            reporting_currency,
        )
        if cash_flow_models
        else 0.0
    )
    savings_rate = SavingsRate.from_flows(net=avg_net, income=avg_inc)

    expense_overview_model: ExpenseOverviewOneMonth | None = None
    daily_avg_1m = 0.0
    if expense_overview_1m and expense_overview_1m.get("days"):
        expense_overview_model = ExpenseOverviewOneMonth(
            days=[
                ExpenseOverviewDayPoint(
                    date=d["date"],
                    expense=_money(d["expense"], reporting_currency),
                    prior_period_expense=_money(
                        d["prior_period_expense"], reporting_currency
                    ),
                    by_category=[
                        ExpenseOverviewDayCategory(
                            **{
                                **c,
                                "amount": _money(c["amount"], reporting_currency),
                            }
                        )
                        for c in d["by_category"]
                    ],
                    prior_by_category=[
                        ExpenseOverviewDayCategory(
                            **{
                                **c,
                                "amount": _money(c["amount"], reporting_currency),
                            }
                        )
                        for c in d["prior_by_category"]
                    ],
                )
                for d in expense_overview_1m["days"]
            ],
            daily_average_expense=_money(
                expense_overview_1m["daily_average_expense"], reporting_currency
            ),
            current_window_total_expense=_money(
                expense_overview_1m["current_window_total_expense"],
                reporting_currency,
            ),
            prior_window_total_expense=_money(
                expense_overview_1m["prior_window_total_expense"],
                reporting_currency,
            ),
        )
        daily_avg_1m = expense_overview_model.daily_average_expense

    expense_chart_avgs = _expense_chart_averages(
        sorted_cash_flow_models,
        daily_avg_1m,
        reporting_currency,
    )

    expense_mtd_model: ExpenseMtdMonthComparison | None = None
    if expense_mtd_month is not None:
        expense_mtd_model = ExpenseMtdMonthComparison(
            current_mtd_expense=_money(
                expense_mtd_month["current_mtd_expense"], reporting_currency
            ),
            prior_mtd_expense=_money(
                expense_mtd_month["prior_mtd_expense"], reporting_currency
            ),
        )

    income_overview_model: IncomeOverviewOneMonth | None = None
    if income_overview_1m and income_overview_1m.get("days"):
        income_overview_model = IncomeOverviewOneMonth(
            days=[
                IncomeOverviewDayPoint(
                    date=d["date"],
                    income=_money(d["income"], reporting_currency),
                    prior_period_income=_money(
                        d["prior_period_income"], reporting_currency
                    ),
                    by_category=[
                        ExpenseOverviewDayCategory(
                            **{
                                **c,
                                "amount": _money(c["amount"], reporting_currency),
                            }
                        )
                        for c in d["by_category"]
                    ],
                    prior_by_category=[
                        ExpenseOverviewDayCategory(
                            **{
                                **c,
                                "amount": _money(c["amount"], reporting_currency),
                            }
                        )
                        for c in d["prior_by_category"]
                    ],
                )
                for d in income_overview_1m["days"]
            ],
            daily_average_income=_money(
                income_overview_1m["daily_average_income"], reporting_currency
            ),
            current_window_total_income=_money(
                income_overview_1m["current_window_total_income"],
                reporting_currency,
            ),
            prior_window_total_income=_money(
                income_overview_1m["prior_window_total_income"],
                reporting_currency,
            ),
        )

    income_mtd_model: IncomeMtdMonthComparison | None = None
    if income_mtd_month is not None:
        income_mtd_model = IncomeMtdMonthComparison(
            current_mtd_income=_money(
                income_mtd_month["current_mtd_income"], reporting_currency
            ),
            prior_mtd_income=_money(
                income_mtd_month["prior_mtd_income"], reporting_currency
            ),
        )

    resilience_floor_model = None
    if resilience_floor is not None:
        if str(resilience_floor["currency"]) != reporting_currency:
            raise RuntimeError("resilience floor reporting currency changed")
        resilience_floor_model = ResilienceFloor(
            value=_money(resilience_floor["value"], reporting_currency),
            currency=reporting_currency,
            necessary_monthly_expense=_money(
                resilience_floor["necessary_monthly_expense"], reporting_currency
            ),
            target_months=float(resilience_floor["target_months"]),
            upcoming_deterministic_payments_30d=_money(
                resilience_floor["upcoming_deterministic_payments_30d"],
                reporting_currency,
            ),
            minimum_debt_service_30d=_money(
                resilience_floor["minimum_debt_service_30d"], reporting_currency
            ),
            horizon_days=int(resilience_floor["horizon_days"]),
            as_of=str(resilience_floor["as_of"]),
            method=str(resilience_floor["method"]),
        )

    published_account_activity = None
    if account_activity is not None:
        if account_activity.reporting_currency != reporting_currency:
            raise RuntimeError("account activity reporting currency changed")
        published_account_activity = AccountActivitySeries(
            reporting_currency=reporting_currency,
            account_id=account_activity.account_id,
            days=[
                AccountActivityDayPoint(
                    date=point.date,
                    gross_flow_base=_money(point.gross_flow_base, reporting_currency),
                    transaction_count=point.transaction_count,
                )
                for point in account_activity.days
            ],
            period_total_gross=_money(
                account_activity.period_total_gross, reporting_currency
            ),
            today_vs_yesterday_delta=_money(
                account_activity.today_vs_yesterday_delta, reporting_currency
            ),
            half_over_half_trend_pct=account_activity.half_over_half_trend_pct,
        )

    summaries: list[CategorySummary] = []
    for item in (*expenses[:10], *incomes[:10]):
        if str(item["currency"]) != reporting_currency:
            raise RuntimeError("category summary reporting currency changed")
        summaries.append(
            CategorySummary(
                category_id=item.get("category_id"),
                root_category_id=item.get("root_category_id"),
                name=str(item["name"]),
                path=str(item["path"]),
                amount=_money(item["amount"], reporting_currency),
                currency=reporting_currency,
                category_view=item["category_view"],
            )
        )
    top_expenses = summaries[: len(expenses[:10])]
    income_summary = summaries[len(expenses[:10]) :]
    published_runway = RunwayMetric(
        months=runway.months,
        state=runway.state,
        monthly_net_burn=(
            quantize_currency_amount(runway.monthly_net_burn, reporting_currency)
            if runway.monthly_net_burn is not None
            else None
        ),
    )

    metrics = QuantMetrics(
        burn_rate=burn_rate_model,
        survival_runway=published_runway,
        cash_flow=cash_flow_models,
        top_expenses=top_expenses,
        income_summary=income_summary,
        net_worth=net_worth_model,
        avg_monthly_income=avg_inc,
        avg_monthly_expense=avg_exp,
        avg_monthly_net_flow=avg_net,
        resilience_floor=resilience_floor_model,
        savings_rate_ratio=savings_rate.ratio,
        savings_rate_percent=savings_rate.percent,
        account_activity=published_account_activity,
        expense_overview_1m=expense_overview_model,
        income_overview_1m=income_overview_model,
        expense_chart_averages=expense_chart_avgs,
        expense_mtd_month=expense_mtd_model,
        income_mtd_month=income_mtd_model,
    )

    meta: dict[str, Any] = {"transactions_analyzed": tx_count}
    if analysis_scope is not None:
        meta["analysis_scope"] = dict(analysis_scope)
    return QuantReport(metrics=metrics, meta=meta)
