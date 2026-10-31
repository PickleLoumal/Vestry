"""Financial metric relations, using the canonical calculation owners."""

from pydantic_core import to_jsonable_python

from vestry.agents.quant import QuantAgent
from vestry.agents.quant.balance_evidence import extract_balance_evidence
from vestry.agents.quant.evidence import extract_quant_evidence
from vestry.agents.quant.models import QuantReport
from vestry.application.services import financial_analysis as analysis
from vestry.application.services.financial_analysis_contract import (
    QuantBalance,
    QuantCashFlowRow,
    QuantCashFlowSummary,
    QuantCashFlowWindow,
    QuantExpenseBreakdown,
    QuantIncomeBreakdown,
    QuantMonthlyEstimate,
)
from vestry.attribution.financial_evidence import extract_availability_evidence
from vestry.attribution.scope import scope_payload_with_fingerprint
from vestry.ledger.business_date import get_actor_timezone, ledger_business_date
from vestry.vql import parameters as p
from vestry.vql.catalog import ParentColumn, Relation
from vestry.vql.native_plan import NativeSource


def financial_relations(provider, columns):
    agent = QuantAgent(market_data_provider=provider)
    definitions = []

    def operation(function):
        async def execute(args):
            parameters = args.model_dump(mode="json")
            repository = agent.sql_repo
            if isinstance(args, (p.Health, p.Cashflow)):
                window = await repository.resolve_cashflow_window(**args.model_dump())
                data = to_jsonable_python(await function(agent=agent, window=window))
            else:
                data = to_jsonable_python(await function(agent=agent, **parameters))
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
                            "transaction_types": [
                                window["filters"]["transaction_type"]
                            ],
                            "respect_ei_exclusion": window["filters"][
                                "respect_ei_exclusion"
                            ],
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

        return execute

    for producer, function, params, extractor, views in (
        (
            "health",
            analysis.health,
            p.Health,
            extract_quant_evidence,
            (
                (
                    "financial",
                    "health",
                    QuantReport,
                    "metrics",
                    "report.metrics",
                    (),
                    "avg_monthly_income avg_monthly_expense avg_monthly_net_flow "
                    "savings_rate_percent net_burn_runway_months "
                    "zero_income_coverage_months",
                ),
                (
                    "financial",
                    "health_cashflow",
                    QuantReport,
                    "metrics.cash_flow",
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
                    QuantBalance,
                    "",
                    "balance",
                    (),
                    "net_worth total_assets total_liabilities liquid_assets "
                    "installment_commitments currency",
                ),
                (
                    "financial",
                    "positions",
                    QuantBalance,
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
            extract_quant_evidence,
            (
                (
                    "financial",
                    "expenses",
                    QuantExpenseBreakdown,
                    "",
                    "expense_breakdown",
                    (),
                    "period total_expense source_transaction_count currency",
                ),
                (
                    "financial",
                    "expense_categories",
                    QuantExpenseBreakdown,
                    "categories",
                    "expense_breakdown.categories",
                    ("path",),
                    "path amount percentage currency",
                ),
                (
                    "financial",
                    "expense_trend",
                    QuantExpenseBreakdown,
                    "trend",
                    "expense_breakdown.trend",
                    ("period",),
                    "period amount",
                ),
                (
                    "financial",
                    "expense_comparison",
                    QuantExpenseBreakdown,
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
            extract_quant_evidence,
            (
                (
                    "financial",
                    "income",
                    QuantIncomeBreakdown,
                    "",
                    "income_breakdown",
                    (),
                    "period total_income source_transaction_count currency",
                ),
                (
                    "financial",
                    "income_categories",
                    QuantIncomeBreakdown,
                    "sources",
                    "income_breakdown.sources",
                    ("path",),
                    "path amount percentage currency",
                ),
                (
                    "financial",
                    "income_trend",
                    QuantIncomeBreakdown,
                    "trend",
                    "income_breakdown.trend",
                    ("period",),
                    "period amount",
                ),
            ),
        ),
        (
            "cashflow",
            analysis.cashflow,
            p.Cashflow,
            extract_quant_evidence,
            (
                (
                    "financial",
                    "cashflow",
                    QuantCashFlowRow,
                    "",
                    "cash_flow",
                    ("period",),
                    "period income expense net is_partial",
                ),
                (
                    "financial",
                    "cashflow_summary",
                    QuantCashFlowSummary,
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
                window_columns = columns(QuantCashFlowWindow, "")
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
                            schema=columns(QuantCashFlowSummary, "")["month_count"],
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
        repository = agent.sql_repo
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
            extractors=(extract_quant_evidence, extract_availability_evidence),
            rows="monthly_estimate",
            keys=(),
            columns=columns(QuantMonthlyEstimate),
            default_columns=("income", "expense", "net", "currency", "confirmed_at"),
            meaning=(
                "User-confirmed monthly cash-flow estimate; "
                "not recorded income or expenses."
            ),
        )
    )
    return definitions
