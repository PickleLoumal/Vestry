"""Posted-history reads use SQL; repair views own reconstruction rehearsals."""

from decimal import Decimal
from functools import partial

from sqlalchemy import String, cast, func, literal, select, true
from sqlalchemy.dialects.postgresql import JSONB

from vestry.application.services.ledger_commands.context import current_command_request
from vestry.application.services.ledger_diagnostic_evidence import (
    extract_diagnostic_evidence,
)
from vestry.application.services.ledger_history_action import (
    LedgerHistoryReadRequest,
    read_ledger_history,
)
from vestry.application.services.vql_record_sources import nested_records
from vestry.attribution.tool_evidence import EvidenceObservation
from vestry.ledger.models import (
    AccountModel,
    JournalEntryModel,
    PostingModel,
    TransactionSourceIdentityModel,
)
from vestry.ledger.repositories.base import LedgerRepositoryBase
from vestry.ledger.transaction_sources import INTERNAL_SOURCE_PROVIDERS
from vestry.vql.catalog import ParentColumn, Relation
from vestry.vql.native_plan import NativeSource
from vestry.vql.parameters import Observation
from vestry.vql.results import source_values


def _count(description):
    return {"type": "integer", "unit": "count", "description": description}


_DATE = {"type": "string", "format": "date"}
_HISTORY_COLUMNS = {
    "as_of": _DATE,
    "summary.account_count": _count(
        "Registered non-system accounts, including archived accounts."
    ),
    "summary.posted_transaction_count": _count(
        "Currently posted transactions dated on or before as_of."
    ),
    "summary.first_transaction_date": {**_DATE, "nullable": True},
    "summary.last_transaction_date": {**_DATE, "nullable": True},
}
_MONTH_COLUMNS = {
    "period": {"type": "string", "description": "Transaction business month, YYYY-MM."},
    "transaction_count": _count(
        "Posted transactions in this business month through as_of."
    ),
    "imported_transaction_count": _count(
        "Posted transactions whose primary source provider is external."
    ),
    "internal_source_transaction_count": _count(
        "Posted transactions whose primary source provider is a Vestry workflow."
    ),
    "unattributed_transaction_count": _count(
        "Posted transactions without a primary source identity."
    ),
}
_ACCOUNT_COLUMNS = {
    "account_id": {"type": "string", "format": "uuid"},
    "name": {"type": "string"},
    "currency": {"type": "string"},
    "opening_balance": {
        "type": "quantity",
        "currency_field": "currency",
        "description": "Recorded opening balance in account currency.",
    },
    "opening_balance_as_of": {**_DATE, "nullable": True},
    "first_activity": {**_DATE, "nullable": True},
}


def _posted(ledger_id, as_of):
    journal, source = JournalEntryModel, TransactionSourceIdentityModel
    return (
        select(
            journal.id,
            journal.transaction_id,
            journal.occurred_at,
            source.id.label("source_id"),
            source.provider,
        )
        .outerjoin(
            source,
            (source.ledger_id == journal.ledger_id)
            & (source.transaction_id == journal.transaction_id)
            & source.is_primary,
        )
        .where(
            journal.ledger_id == ledger_id,
            journal.status == "posted",
            journal.occurred_at <= as_of,
        )
        .subquery()
    )


def _members(posted):
    # Keep the exact counted facts in the ordinary immutable source proof.
    return func.jsonb_agg(
        func.jsonb_build_object(
            "journal_id",
            cast(posted.c.id, String),
            "transaction_id",
            cast(posted.c.transaction_id, String),
            "occurred_at",
            posted.c.occurred_at,
            "provider",
            posted.c.provider,
            "source_id",
            cast(posted.c.source_id, String),
        ),
        type_=JSONB,
    )


def _history_statement(view, ledger_id, as_of):
    account = AccountModel
    posted = _posted(ledger_id, as_of)
    if view == "history_months":
        period = func.to_char(posted.c.occurred_at, "YYYY-MM", type_=String)
        internal = posted.c.provider.in_(sorted(INTERNAL_SOURCE_PROVIDERS))
        return select(
            period.label("period"),
            func.count().label("transaction_count"),
            func.count()
            .filter(posted.c.provider.is_not(None) & ~internal)
            .label("imported_transaction_count"),
            func.count().filter(internal).label("internal_source_transaction_count"),
            func.count()
            .filter(posted.c.provider.is_(None))
            .label("unattributed_transaction_count"),
            _members(posted).label("source_records"),
        ).group_by(period)
    if view == "history_accounts":
        first = (
            select(
                PostingModel.account_id,
                func.min(posted.c.occurred_at).label("first_activity"),
            )
            .join(posted, posted.c.id == PostingModel.journal_entry_id)
            .where(PostingModel.ledger_id == ledger_id)
            .group_by(PostingModel.account_id)
            .subquery()
        )
        return (
            select(
                cast(account.id, String).label("account_id"),
                account.name,
                account.currency,
                account.opening_balance,
                account.opening_balance_as_of,
                first.c.first_activity,
            )
            .outerjoin(first, first.c.account_id == account.id)
            .where(account.ledger_id == ledger_id, account.is_system.is_(False))
        )
    accounts = (
        select(
            func.count().label("account_count"),
            func.jsonb_agg(cast(account.id, String), type_=JSONB).label("account_ids"),
        )
        .where(account.ledger_id == ledger_id, account.is_system.is_(False))
        .subquery()
    )
    transactions = select(
        func.count().label("transaction_count"),
        func.min(posted.c.occurred_at).label("first_date"),
        func.max(posted.c.occurred_at).label("last_date"),
        _members(posted).label("source_records"),
    ).subquery()
    return select(
        literal(as_of).label("as_of"),
        accounts.c.account_count.label("summary.account_count"),
        transactions.c.transaction_count.label("summary.posted_transaction_count"),
        transactions.c.first_date.label("summary.first_transaction_date"),
        transactions.c.last_date.label("summary.last_transaction_date"),
        accounts.c.account_ids,
        transactions.c.source_records,
    ).select_from(accounts.join(transactions, true()))


def _history_evidence(data, *, columns):
    for position, row in enumerate(data["rows"]):
        for field, schema in columns.items():
            if schema.get("unit") != "count" and field != "opening_balance":
                continue
            currency = row.get("currency") if field == "opening_balance" else None
            value = next(source_values(row, field))[1]
            yield EvidenceObservation(
                source="ledger",
                kind="metric",
                label=field,
                numeric_value=Decimal(str(value)),
                display_value=f"{value} {currency}" if currency else str(value),
                locator=f"rows.{position}.{field}",
                unit="currency" if currency else "count",
                currency=currency,
                measure=field,
                entity_scope=f"account:{row['account_id']}"
                if "account_id" in row
                else None,
                temporal_scope=row.get("period") or row.get("opening_balance_as_of"),
                calculation_method=schema["description"],
            )


def history_relations(provider):
    relations = []
    for view, columns, keys, meaning in (
        (
            "history",
            _HISTORY_COLUMNS,
            (),
            "Registered accounts and currently posted transactions through as_of. "
            "First and last dates describe recorded activity.",
        ),
        (
            "history_months",
            _MONTH_COLUMNS,
            ("period",),
            "Counts of posted transactions by business month "
            "and primary source provenance.",
        ),
        (
            "history_accounts",
            _ACCOUNT_COLUMNS,
            ("account_id",),
            "Registered non-system accounts, their opening observations "
            "and first posted activity through as_of.",
        ),
    ):

        async def execute(args, view=view, columns=columns, keys=keys):
            ledger_id = await LedgerRepositoryBase().resolved_ledger_id()
            scope = {
                "ledger_id": str(ledger_id),
                "as_of": args.as_of.isoformat(),
                "status": "posted",
                "includes_archived": True,
            }
            return NativeSource(
                _history_statement(view, ledger_id, args.as_of),
                keys,
                nested_records("rows", scope),
                {name: name for name in columns},
                scope=scope,
                unique_keys=(keys,),
            )

        relations.append(
            Relation(
                domain="ledger",
                view=view,
                producer="ledger." + view,
                parameters=Observation,
                execute=execute,
                execution="relation",
                temporal_basis="transaction_business_date",
                extractors=(partial(_history_evidence, columns=columns),),
                rows="rows",
                keys=keys,
                columns=columns,
                default_columns=tuple(columns),
                meaning=meaning,
            )
        )

    async def rehearsal(args):
        context = current_command_request()
        return await read_ledger_history(
            args,
            owner=context.actor,
            session_id=context.session_id,
            market_data_provider=provider,
        )

    for view, path, keys, columns in (
        (
            "history_candidates",
            "repair_candidate.accounts",
            ("account_id",),
            {
                "account_id": {"type": "string"},
                "account_name": {"type": "string"},
                "currency": {"type": "string"},
                **{
                    field: {"type": "quantity", "currency_field": "currency"}
                    for field in ("import_delta", "compensation_delta")
                },
                **{
                    field: _count("Transactions contributing to this repair candidate.")
                    for field in ("import_count", "compensation_count")
                },
            },
        ),
        *[
            (
                view,
                "preview." + phase,
                ("as_of",),
                {
                    "as_of": _DATE,
                    "net_worth": {
                        "type": "quantity",
                        "currency_field": "reporting_currency",
                    },
                    "reporting_currency": {"type": "string"},
                },
            )
            for view, phase in (
                ("history_before", "monthly_before"),
                ("history_after", "monthly_after"),
            )
        ],
    ):
        relations.append(
            Relation(
                domain="ledger",
                view=view,
                producer="ledger.history_rehearsal",
                parameters=LedgerHistoryReadRequest,
                execute=rehearsal,
                effect="rehearsal",
                effect_when_present="coverage_start",
                extractors=(extract_diagnostic_evidence,),
                rows=path,
                keys=keys,
                columns={
                    **columns,
                    "preview_ref": {"type": "string", "nullable": True},
                },
                default_columns=(*columns, "preview_ref"),
                parents=(
                    ParentColumn(
                        name="preview_ref",
                        rows="",
                        field="preview_ref",
                        schema={"type": "string", "nullable": True},
                        key=False,
                    ),
                ),
                meaning="History repair candidates and reconstruction rehearsals. "
                "coverage_start rehearses the canonical repair in a rolled-back "
                "transaction; "
                "preview_ref identifies its reviewed plan for ledger.repair_history.",
            )
        )
    return relations
