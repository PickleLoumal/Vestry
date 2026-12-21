"""Posted transaction relations, independent of REST pagination and its DTOs."""

from decimal import Decimal

from pydantic_core import to_jsonable_python
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import JSONB

from vestry.application.services.ledger_evidence import (
    extract_posted_transactions_evidence,
)
from vestry.application.services.ledger_transaction_query_contract import (
    PostedTransactionRecord,
)
from vestry.attribution.tool_evidence import EvidenceObservation
from vestry.data_contract import columns_for_model
from vestry.ledger.business_date import get_actor_timezone
from vestry.ledger.repositories.analytics import LedgerAnalyticsRepository
from vestry.ledger.repositories.transaction import LedgerTransactionRepository
from vestry.ledger.services.reported_flow import reported_amount, reporting_rate_join
from vestry.vql.catalog import Relation
from vestry.vql.native_plan import NativeSource
from vestry.vql.parameters import PostedTransactions
from vestry.vql.sources import DatabaseReader


def tag_positions(payload):
    return [
        EvidenceObservation(
            source="ledger",
            kind="metric",
            label="Stored tag position",
            numeric_value=Decimal(row["position"]),
            display_value=str(row["position"]),
            unit="count",
            measure="array_position",
            locator=f"items.{index}.position",
        )
        for index, row in enumerate(payload["items"])
    ]


def transaction_relations(provider):
    columns = columns_for_model(PostedTransactionRecord)
    columns["amount"] = {**columns["amount"], "currency_field": "currency"}
    columns["original_amount"] = {
        **columns["original_amount"],
        "currency_field": "original_currency",
        "unit": "currency",
        "measure": "original_amount",
        "description": "Original amount recorded at foreign-currency settlement.",
    }
    columns["reporting_amount.amount"] = {
        **columns["reporting_amount.amount"],
        "currency_field": "reporting_amount.currency",
        "label": "Reporting amount",
        "description": "Transaction-date FX valuation in ledger reporting currency.",
    }
    columns.update(
        {
            name: {"type": "string"}
            for name in (
                "source_type",
                "source_id",
                "external_ref",
                "source_account_type",
                "destination_account_type",
            )
        }
    )
    for side in ("source", "destination"):
        columns.update(
            {
                f"{side}_account_is_system": {"type": "boolean", "nullable": True},
                f"{side}_account_system_purpose": {
                    "type": "string",
                    "nullable": True,
                    "description": (
                        "Stored system-account purpose; reconciliation_contra is a "
                        "balancing account for an observation adjustment, not an "
                        "external cash transfer."
                    ),
                },
                f"{side}_account_linked_account_id": {
                    "type": "string",
                    "nullable": True,
                },
            }
        )
    columns["description"] = {
        "type": "string",
        "description": "Exact posted journal description.",
    }
    columns = {
        field: {**shape, "temporal_basis": "journal_revision"}
        for field, shape in columns.items()
    }
    columns["reporting_amount.amount"]["temporal_basis"] = (
        "transaction_date_fx_valuation"
    )
    columns["reporting_amount.currency"]["temporal_basis"] = (
        "current_ledger_reporting_currency"
    )
    columns["recorded_at"] = {
        "type": "string",
        "format": "date-time",
        "temporal_basis": "journal_recorded_time",
    }
    for name in (
        "source_account",
        "destination_account",
        "source_account_type",
        "destination_account_type",
        "source_account_is_system",
        "source_account_system_purpose",
        "source_account_linked_account_id",
        "destination_account_is_system",
        "destination_account_system_purpose",
        "destination_account_linked_account_id",
        "subscription_name",
        "subscription_id",
        "card_network",
        "card_last4",
        "installment_source_plan_ids",
        "installment_payments_total",
        "installment_plan_id",
        "installment_kind",
        "installment_payment_number",
        "source_type",
        "source_id",
    ):
        if name in columns:
            columns[name] = {
                **columns[name],
                "temporal_basis": "current_entity_registry",
            }

    def reader(entry_kind=None, *, tags=False):
        async def execute(args, *, fields=frozenset(), selection=None):
            repository = LedgerTransactionRepository(market_data_provider=provider)
            ledger_id = await repository.resolved_ledger_id()
            statement = (
                repository.tag_relation(
                    ledger_id, as_of=args.as_of, known_at=args.known_at
                )
                if tags
                else repository.posted_relation(
                    ledger_id,
                    as_of=args.as_of,
                    entry_kind=entry_kind,
                    known_at=args.known_at,
                )
            )
            rates = []
            currency = None
            native_selection = selection
            if any(name.startswith("reporting_amount.") for name in fields):
                # FX acquisition consumes the selected relation before the native
                # graph is built. Apply its selection once at that boundary.
                if selection is not None:
                    statement = selection.project(statement).columns(
                        *statement.selected_columns
                    )
                    native_selection = None
                analytics = LedgerAnalyticsRepository(market_data_provider=provider)
                currency = await analytics.get_reporting_currency()
                rates = await analytics.reporting_rates(
                    statement,
                    date_field="transaction_date",
                    base_currency=currency,
                    ledger_id=ledger_id,
                    known_at=args.known_at,
                )
                source = statement.subquery("posted_reporting")
                priced, rate = reporting_rate_join(
                    source,
                    currency=currency,
                    date_field="transaction_date",
                    rates=rates,
                )
                statement = select(
                    *source.c,
                    func.jsonb_build_object(
                        "amount",
                        reported_amount(source.c.amount, rate, currency),
                        "currency",
                        currency,
                        type_=JSONB,
                    ).label("reporting_amount"),
                ).select_from(priced)
            scope = {
                "ledger_id": str(ledger_id),
                "entity_scope": f"ledger:{ledger_id}",
                "as_of": args.as_of.isoformat(),
                "end_date": args.as_of.isoformat(),
                "timezone": get_actor_timezone(),
                "basis": "posted_account_currency",
                "known_at": args.known_at.isoformat() if args.known_at else None,
                **({"relational_predicates": selection.scope()} if selection else {}),
                **({"entry_kind": entry_kind} if entry_kind else {}),
                **(
                    {
                        "reporting_currency": currency,
                        "reporting_valuation": "transaction_date",
                        "fx_policy": (
                            "stored_rates_visible_at_known_at"
                            if args.known_at is not None
                            else (
                                "canonical_ledger_historical_"
                                "or_current_for_future_dates"
                            )
                        ),
                    }
                    if currency
                    else {}
                ),
            }

            def capture(rows):
                rows = to_jsonable_python(rows)
                coordinates = (
                    {(row["currency"], row["transaction_date"]) for row in rows}
                    if rates
                    else set()
                )
                return {
                    "items": rows,
                    "query_scope": scope,
                    **(
                        {
                            "reporting_rates": [
                                {
                                    "base_currency": base,
                                    "quote_currency": currency,
                                    "date": day.isoformat(),
                                    "rate": str(rate),
                                }
                                for base, day, rate in rates
                                if (base, day.isoformat()) in coordinates
                            ]
                        }
                        if currency
                        else {}
                    ),
                }

            return NativeSource(
                statement,
                ("transaction_id", "position") if tags else ("transaction_id",),
                capture,
                selection=native_selection,
                unique_keys=(("transaction_id", "position"),)
                if tags
                else (("transaction_id",),),
                constants={"reporting_amount.currency": currency} if currency else {},
            )

        return (
            execute
            if tags
            else DatabaseReader(
                load=None,
                fields=frozenset(name for name in columns if "." not in name),
                relation=execute,
                limit_keys=("transaction_id",),
                native_fields=frozenset(columns),
                fixed_fields=frozenset(
                    name for name in columns if not name.startswith("reporting_amount.")
                ),
            )
        )

    return [
        Relation(
            domain=domain,
            view=view,
            producer=producer,
            parameters=PostedTransactions,
            detail_output=True,
            execution="relation",
            temporal_basis="journal_revision_by_business_and_recorded_time",
            execute=reader(entry_kind),
            extractors=(extract_posted_transactions_evidence,),
            rows="items",
            keys=("transaction_id",),
            columns=columns,
            default_columns=(
                "transaction_date",
                "description",
                "source_account",
                "transaction_type",
                "entry_kind",
                "category",
                "amount",
                "currency",
                "reporting_amount.amount",
                "reporting_amount.currency",
            ),
            meaning=(
                "Posted journal revisions on or before as_of, at optional known_at, "
                "with amount in the posting currency and original_amount in "
                "original_currency for FX transactions. reporting_amount is valued "
                "at each transaction date "
                "in the current ledger reporting currency. known_at limits the "
                "revisions and FX observations published through that instant. "
                "Stored account and linked contract identities, exact "
                "journal descriptions and historical category snapshots. Reference "
                "labels and contract links use the current entity registry. Selection, "
                "ordering, joins and aggregates are relation operations. Account "
                "type is its stored classification, not a balance sign. Posted "
                "charges are actual bookings, not recurring equivalents or forecasts."
            ),
        )
        for domain, view, producer, entry_kind in (
            ("transaction", "default", "transactions", None),
            ("subscription", "charges", "subscription.charges", "subscription_charge"),
            ("installment", "charges", "installment.charges", "installment_charge"),
        )
    ] + [
        Relation(
            domain="transaction",
            view="tags",
            producer="transaction.tags",
            parameters=PostedTransactions,
            detail_output=True,
            execution="relation",
            temporal_basis="journal_revision_by_business_and_recorded_time",
            execute=reader(tags=True),
            extractors=(tag_positions,),
            rows="items",
            keys=("transaction_id", "position"),
            columns={
                "transaction_id": {"type": "string"},
                "journal_entry_id": {"type": "string"},
                "tag": {"type": ["string", "null"]},
                "position": {
                    "type": "integer",
                    "description": "One-based stored array position.",
                },
            },
            default_columns=("transaction_id", "tag"),
            meaning="Stored transaction tags with journal revision and array position. "
            "Empty arrays produce no rows; duplicates retain their separate positions.",
        )
    ]
