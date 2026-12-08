"""Financial metric relations, using the canonical calculation owners."""

from pydantic_core import to_jsonable_python

from vestry.application.services import financial_analysis as analysis
from vestry.application.services.financial_analysis_contract import (
    FinancialBalance,
    FinancialCashFlowSummary,
    FinancialCashFlowWindow,
    FinancialExpenseBreakdown,
    FinancialIncomeBreakdown,
    FinancialMonthlyEstimate,
)
from vestry.attribution.financial_evidence import extract_availability_evidence
from vestry.attribution.scope import scope_payload_with_fingerprint
from vestry.financial.balance_evidence import extract_balance_evidence
from vestry.financial.evidence import extract_financial_evidence
from vestry.financial.models import (
    CashFlowItem,
    ExpenseMtdMonthComparison,
    FinancialHealthMetrics,
    IncomeMtdMonthComparison,
)
from vestry.ledger.business_date import get_actor_timezone, ledger_business_date
from vestry.ledger.repositories.analytics import LedgerAnalyticsRepository
from vestry.orchestrator.runtime_context import get_runtime_user_id
from vestry.vql import parameters as p
from vestry.vql.catalog import ParentColumn, Relation
from vestry.vql.native_plan import NativeSource


def cashflow_from_health(data, parameters):
    scope = dict(data["report"]["meta"]["analysis_scope"])
    scope.pop("scope_fingerprint", None)
    cashflow = analysis.cashflow_result(data["report"]["metrics"]["cash_flow"], scope)
    return _publish(
        to_jsonable_python(cashflow),
        parameters,
        cashflow["analysis_scope"],
        scope["reporting_currency"],
    )


def _publish(data, parameters, scope, currency):
    window = (
        data.get("cash_flow_window")
        or data.get("expense_breakdown")
        or data.get("income_breakdown")
        or {}
    )
    data["query_scope"] = scope_payload_with_fingerprint(
        {
            **scope,
            "parameters": parameters,
            **{k: window[k] for k in ("start_date", "end_date") if k in window},
            **(
                {
                    "transaction_types": [window["filters"]["transaction_type"]],
                    "respect_ei_exclusion": window["filters"]["respect_ei_exclusion"],
                }
                if window.get("filters")
                else {}
            ),
        }
    )
    data["reporting_currency"] = currency
    status = data["health"]["status"]
    data["availability"] = "available" if status == "healthy" else status
    return data


def financial_relations(provider, columns):
    def repository_for_actor():
        return LedgerAnalyticsRepository(
            market_data_provider=provider, owner_user_id=get_runtime_user_id()
        )

    definitions = []

    def operation(function):
        async def execute(args):
            parameters = args.model_dump(mode="json")
            repository = repository_for_actor()
            if isinstance(args, (p.Health, p.Cashflow)):
                window = await repository.resolve_cashflow_window(**args.model_dump())
                data = to_jsonable_python(
                    await function(repo=repository, window=window)
                )
            else:
                data = to_jsonable_python(await function(repo=repository, **parameters))
            analysis_scope = data.get("analysis_scope") or (
                data.get("report", {}).get("meta", {}).get("analysis_scope")
            )
            if analysis_scope:
                scope = analysis_scope
                currency = scope["reporting_currency"]
            else:
                currency = (
                    data.get("reporting_currency")
                    or data.get("balance", {}).get("currency")
                    or data.get("expense_breakdown", {}).get("currency")
                    or data.get("income_breakdown", {}).get("currency")
                ) or await repository.get_reporting_currency()
                scope = {
                    "ledger_id": str(await repository.resolved_ledger_id()),
                    "as_of": parameters.get(
                        "as_of", ledger_business_date().isoformat()
                    ),
                    "reporting_currency": currency,
                    "timezone": get_actor_timezone(),
                }
            return _publish(data, parameters, scope, currency)

        return execute

    for producer, function, params, extractor, views in (
        (
            "health",
            analysis.health,
            p.Health,
            extract_financial_evidence,
            (
                (
                    "financial",
                    "health",
                    FinancialHealthMetrics,
                    "",
                    "report.metrics",
                    (),
                    "avg_monthly_income avg_monthly_expense avg_monthly_net_flow "
                    "savings_rate_percent net_burn_runway_months "
                    "zero_income_coverage_months",
                ),
                (
                    "financial",
                    "health_cashflow",
                    CashFlowItem,
                    "",
                    "report.metrics.cash_flow",
                    ("period",),
                    "period income expense net",
                ),
            ),
        ),
        (
            "balance",
            analysis.balance,
            p.Balance,
            extract_balance_evidence,
            (
                (
                    "financial",
                    "balance",
                    FinancialBalance,
                    "",
                    "balance",
                    (),
                    "net_worth total_assets total_liabilities liquid_assets "
                    "installment_commitments currency",
                ),
                (
                    "financial",
                    "positions",
                    FinancialBalance,
                    "positions",
                    "balance.positions",
                    ("position_id",),
                    "name position_kind account_type asset_amount liability_amount "
                    "net_worth_contribution currency is_liquid "
                    "included_in_liquid_assets",
                ),
            ),
        ),
        (
            "expenses",
            analysis.expenses,
            p.FlowTotal,
            extract_financial_evidence,
            (
                (
                    "financial",
                    "expenses",
                    FinancialExpenseBreakdown,
                    "",
                    "expense_breakdown",
                    (),
                    "period total_expense source_transaction_count currency",
                ),
                (
                    "financial",
                    "expense_categories",
                    FinancialExpenseBreakdown,
                    "categories",
                    "expense_breakdown.categories",
                    ("path",),
                    "path amount percentage transaction_count currency",
                ),
                (
                    "financial",
                    "expense_trend",
                    FinancialExpenseBreakdown,
                    "trend",
                    "expense_breakdown.trend",
                    ("period",),
                    "period amount",
                ),
                (
                    "financial",
                    "expense_comparison",
                    FinancialExpenseBreakdown,
                    "comparison",
                    "expense_breakdown.comparison",
                    (),
                    "change_amount change_pct",
                ),
            ),
        ),
        (
            "income",
            analysis.income,
            p.FlowTotal,
            extract_financial_evidence,
            (
                (
                    "financial",
                    "income",
                    FinancialIncomeBreakdown,
                    "",
                    "income_breakdown",
                    (),
                    "period total_income source_transaction_count currency",
                ),
                (
                    "financial",
                    "income_categories",
                    FinancialIncomeBreakdown,
                    "sources",
                    "income_breakdown.sources",
                    ("path",),
                    "path amount percentage currency",
                ),
                (
                    "financial",
                    "income_trend",
                    FinancialIncomeBreakdown,
                    "trend",
                    "income_breakdown.trend",
                    ("period",),
                    "period amount",
                ),
            ),
        ),
        (
            "month_to_date",
            analysis.month_to_date,
            p.Observation,
            extract_financial_evidence,
            (
                (
                    "financial",
                    "expense_mtd",
                    ExpenseMtdMonthComparison,
                    "",
                    "metrics.expense_mtd_month",
                    (),
                    "current_mtd_expense prior_mtd_expense",
                ),
                (
                    "financial",
                    "income_mtd",
                    IncomeMtdMonthComparison,
                    "",
                    "metrics.income_mtd_month",
                    (),
                    "current_mtd_income prior_mtd_income",
                ),
            ),
        ),
        (
            "cashflow",
            analysis.cashflow,
            p.Cashflow,
            extract_financial_evidence,
            (
                (
                    "financial",
                    "cashflow",
                    CashFlowItem,
                    "",
                    "cash_flow",
                    ("period",),
                    "period income expense net is_partial",
                ),
                (
                    "financial",
                    "cashflow_summary",
                    FinancialCashFlowSummary,
                    "",
                    "cash_flow_summary",
                    (),
                    "income_total expense_total net_total month_count "
                    "monthly_average.income monthly_average.expense "
                    "monthly_average.net",
                ),
            ),
        ),
    ):
        execute = operation(function)
        for domain, view, model, model_path, path, keys, defaults in views:
            source_columns = columns(model, model_path)
            if view in {"income", "expenses"}:
                source_columns = {
                    field: source_columns[field]
                    for field in (
                        "period",
                        "start_date",
                        "end_date",
                        "total_income" if view == "income" else "total_expense",
                        "source_transaction_count",
                        "matched_transaction_count",
                        "currency",
                    )
                }
            field_paths = {name: name for name in source_columns}
            if view == "health":
                field_paths = {
                    name.replace("survival_runway.", "net_burn_runway_").replace(
                        "net_worth.financial_structure.liquidity_coverage.",
                        "zero_income_coverage_",
                    ): name
                    for name in source_columns
                    if name.split(".")[0]
                    in {
                        "burn_rate",
                        "survival_runway",
                        "avg_monthly_income",
                        "avg_monthly_expense",
                        "avg_monthly_net_flow",
                        "savings_rate_ratio",
                        "savings_rate_percent",
                        "resilience_floor",
                    }
                    or name.startswith(
                        "net_worth.financial_structure.liquidity_coverage."
                    )
                }
            elif view == "balance":
                field_paths = {
                    name.removeprefix("financial_structure."): name
                    for name in source_columns
                    if name != "financial_structure.liquid_assets"
                    and not name.startswith("financial_structure.liquidity_coverage")
                }
            coordinates = ()
            if producer in {"health", "cashflow"}:
                window_columns = columns(FinancialCashFlowWindow, "")
                coordinates = tuple(
                    ParentColumn(
                        name=name,
                        rows="",
                        field=(
                            f"report.meta.analysis_scope.window.{field}"
                            if producer == "health"
                            else f"cash_flow_window.{field}"
                        ),
                        schema=window_columns[field],
                        key=False,
                    )
                    for name, field in (
                        ("window_start_date", "start_date"),
                        ("window_end_date", "end_date"),
                    )
                )
                if producer == "health":
                    coordinates += (
                        ParentColumn(
                            name="month_count",
                            rows="",
                            field="report.meta.cash_flow_months",
                            schema=columns(FinancialCashFlowSummary, "")["month_count"],
                            key=False,
                        ),
                    )
            elif producer in {"expenses", "income"} and model_path:
                container = (
                    "expense_breakdown"
                    if producer == "expenses"
                    else "income_breakdown"
                )
                parent_columns = columns(model, "")
                coordinates = tuple(
                    ParentColumn(
                        name=name,
                        rows=container,
                        field=field,
                        schema=parent_columns[field],
                        key=False,
                    )
                    for name, field in (
                        ("window", "period"),
                        ("window_start_date", "start_date"),
                        ("window_end_date", "end_date"),
                    )
                )
            projected_columns = {
                name: source_columns[path] for name, path in field_paths.items()
            }
            if "currency" not in projected_columns and any(
                column.get("currency_field") == "currency"
                for column in projected_columns.values()
            ):
                coordinates = (
                    *coordinates,
                    ParentColumn(
                        name="currency",
                        rows="",
                        field="reporting_currency",
                        schema={"type": "string"},
                        key=False,
                    ),
                )
            projected_columns.update({c.name: c.schema for c in coordinates})
            definitions.append(
                Relation(
                    domain=domain,
                    view=view,
                    producer="financial." + producer,
                    parameters={
                        "income": p.FlowTotal,
                        "expenses": p.FlowTotal,
                        "income_trend": p.FlowTrend,
                        "expense_trend": p.FlowTrend,
                        "income_categories": p.FlowCategories,
                        "expense_categories": p.FlowCategories,
                        "expense_comparison": p.ExpenseComparison,
                        "positions": p.Positions,
                    }.get(view, params),
                    execute=execute,
                    projection_from=("financial.health", cashflow_from_health)
                    if producer == "cashflow"
                    else None,
                    extractors=(extractor, extract_availability_evidence),
                    rows=path,
                    keys=keys,
                    columns=projected_columns,
                    column_paths={
                        name: path for name, path in field_paths.items() if name != path
                    },
                    parents=coordinates,
                    default_columns=(*[c.name for c in coordinates], *defaults.split()),
                    meaning=(
                        {
                            "health": (
                                "Cash-flow health over the selected calendar window. "
                                "Net-burn runway divides liquid assets by net "
                                "outflow; zero-income coverage divides them by "
                                "expenses. Point-in-time positions belong to balance."
                            ),
                            "month_to_date": (
                                "Recorded month-to-date flows and the calendar-aligned "
                                "previous period, in reporting currency."
                            ),
                            "balance": (
                                "Included balance-sheet positions as of the "
                                "observation "
                                "date, converted at that date's ledger FX rates. "
                                "Account "
                                "balances and remaining installment commitments are "
                                "separate positions. The liquidity flag does not "
                                "establish withdrawal access or account activity."
                            ),
                            "expenses": (
                                "Recorded expenses in the selected calendar window, "
                                "excluding EI-excluded entries, converted at each "
                                "transaction date's ledger FX rate."
                            ),
                            "income": (
                                "Recorded income in the selected calendar window, "
                                "excluding EI-excluded entries, converted at each "
                                "transaction date's ledger FX rate."
                            ),
                            "cashflow": (
                                "Dated recorded income and expense flows, excluding "
                                "EI-excluded entries, converted at each transaction "
                                "date's ledger FX rate. Zero-flow periods remain in "
                                "calendar-period averages."
                            ),
                        }[producer]
                    ),
                )
            )

    async def estimate(args):
        repository = repository_for_actor()
        scope = {
            "ledger_id": str(await repository.resolved_ledger_id()),
            "as_of": args.as_of.isoformat(),
            "reporting_currency": await repository.get_reporting_currency(),
            "timezone": get_actor_timezone(),
            "basis": "user_estimate",
        }
        return NativeSource(
            repository.monthly_estimate_relation(as_of=args.as_of),
            (),
            unique_keys=((),),
            capture=lambda rows: {
                "monthly_estimate": rows[0] if rows else None,
                "query_scope": scope,
                "reporting_currency": scope["reporting_currency"],
                "availability": "available" if rows else "empty",
            },
        )

    definitions.append(
        Relation(
            domain="financial",
            view="estimate",
            producer="financial.estimate",
            execution="relation",
            temporal_basis="latest_confirmed_estimate_at_observation_date",
            parameters=p.Observation,
            execute=estimate,
            extractors=(extract_financial_evidence, extract_availability_evidence),
            rows="monthly_estimate",
            keys=(),
            columns=columns(FinancialMonthlyEstimate),
            default_columns=("income", "expense", "net", "currency", "confirmed_at"),
            meaning=(
                "User-confirmed monthly cash-flow estimate; "
                "not recorded income or expenses."
            ),
        )
    )
    return definitions
