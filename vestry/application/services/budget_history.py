"""Native category/month budget history, with recorded cash-flow semantics."""

from datetime import date, timedelta

from sqlalchemy import String, cast, select

from vestry.application.services.ledger_evidence import extract_budget_history_evidence
from vestry.ledger.business_date import get_actor_timezone
from vestry.ledger.models import CategoryModel
from vestry.ledger.repositories.analytics import LedgerAnalyticsRepository
from vestry.ledger.services.reported_flow import category_month_statement
from vestry.vql import parameters as p
from vestry.vql.catalog import Relation
from vestry.vql.native_plan import NativeSource


def budget_history_relation(provider):
    async def execute(args):
        repository = LedgerAnalyticsRepository(market_data_provider=provider)
        ledger_id = await repository.resolved_ledger_id()
        currency = await repository.get_reporting_currency()
        year, month = divmod(
            args.as_of.year * 12 + args.as_of.month - 1 - args.months, 12
        )
        start = date(year, month + 1, 1)
        end = args.as_of.replace(day=1) - timedelta(days=1)
        flows = await repository.reporting_flow_relation(
            ledger_id=ledger_id,
            base_currency=currency,
            start_bound=start,
            end_bound=end,
            tx_type="expense",
            respect_ei_exclusion=True,
        )
        categories = select(
            cast(CategoryModel.id, String).label("category_id"),
            CategoryModel.name.label("category"),
        ).where(
            CategoryModel.ledger_id == ledger_id,
            CategoryModel.parent_id.is_(None),
            CategoryModel.type == "expense",
            CategoryModel.is_budgetable.is_(True),
        )
        scope = {
            "ledger_id": str(ledger_id),
            "as_of": args.as_of.isoformat(),
            "timezone": get_actor_timezone(),
            "reporting_currency": currency,
            "start_date": start.isoformat(),
            "end_date": end.isoformat(),
            "transaction_types": ["expense"],
            "respect_ei_exclusion": True,
        }

        def capture(records):
            if any(row["missing_category_history"] for row in records):
                raise ValueError(
                    "Posted category history is missing; "
                    "run the category history migration"
                )
            return {
                "items": [
                    {
                        key: value
                        for key, value in row.items()
                        if key != "missing_category_history"
                    }
                    for row in records
                ],
                "query_scope": scope,
            }

        return NativeSource(
            category_month_statement(
                flows, categories, start=start, end=end, currency=currency
            ),
            ("category_key", "month"),
            capture,
            scope=scope,
            unique_keys=(("category_key", "month"),),
            constants={"currency": currency},
        )

    return Relation(
        domain="budget",
        view="history",
        producer="budget.history",
        parameters=p.BudgetHistory,
        execute=execute,
        execution="relation",
        temporal_basis=p.BudgetHistory.temporal_basis,
        extractors=(extract_budget_history_evidence,),
        rows="items",
        keys=("category_key", "month"),
        columns={
            "category_key": {"type": "string"},
            "category_id": {"type": "string", "nullable": True},
            "category": {"type": "string", "temporal_basis": "current_entity_registry"},
            "month": {"type": "string"},
            "amount": {
                "type": "number",
                "unit": "currency",
                "currency_field": "currency",
            },
            "currency": {"type": "string"},
            "source_posting_count": {"type": "integer", "unit": "count"},
        },
        default_columns=(
            "category_id",
            "category",
            "month",
            "amount",
            "currency",
            "source_posting_count",
        ),
        meaning="Recorded expense cash flow by historical root category and complete "
        "calendar month, excluding the current partial month and income/expense "
        "exclusions. Dated FX converts each posting to reporting currency. Zero is "
        "recorded activity, not confirmed bookkeeping completeness. Posting month "
        "does not establish consumption period. Labels use the current registry, "
        "or recorded labels for roots absent from it.",
    )
