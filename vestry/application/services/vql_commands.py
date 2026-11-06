"""Native VQL commands backed by the canonical ledger unit of work."""

from contextlib import asynccontextmanager
from dataclasses import fields as dataclass_fields
from decimal import Decimal
from functools import partial

from pydantic_core import to_jsonable_python

from vestry.application.services.budget_plan import BudgetPlanService
from vestry.application.services.ledger_commands.catalog import (
    COMMAND_DEFINITIONS,
    resolve_command,
)
from vestry.application.services.ledger_commands.context import (
    CommandExecutionContext,
    command_execution_scope,
    current_command_request,
)
from vestry.application.services.ledger_commands.execution import (
    LedgerCommandExecutor,
    resolve_subscription_changes,
)
from vestry.application.services.ledger_commands.receipts import (
    receipt_evidence,
    receipt_fields,
)
from vestry.application.services.ledger_evidence import (
    extract_accounts_read_evidence,
    extract_categories_read_evidence,
)
from vestry.application.services.ledger_read_contract import LedgerStatementHistoryItem
from vestry.application.services.reconciliation_contract import ReconciliationRecord
from vestry.application.services.transaction_write import LedgerTransactionModule
from vestry.attribution.tool_evidence import EvidenceObservation
from vestry.data_contract import columns_for_model
from vestry.ledger.business_date import ledger_business_date
from vestry.ledger.db import (
    current_ledger_unit_of_work,
    ledger_unit_of_work_scope,
    session_scope,
)
from vestry.ledger.repositories.account import LedgerAccountRepository
from vestry.ledger.repositories.category import LedgerCategoryRepository
from vestry.ledger.transaction_sources import TransactionSourceRecord, source_record
from vestry.presentation.schemas.accounts import (
    AccountResponse,
    CreditCardStatementResponse,
)
from vestry.presentation.schemas.categories import CategoryResponse
from vestry.vql.catalog import Command, ParentColumn, ResultShape
from vestry.vql.commands import CommandExecutor


def transaction_evidence(data):
    for i, row in enumerate(data["items"]):
        yield EvidenceObservation(
            source="ledger",
            kind="metric",
            label="Committed transaction amount",
            display_value=f"{row['amount']} {row['currency']}",
            numeric_value=Decimal(row["amount"]),
            unit="currency",
            currency=row["currency"],
            measure="cash_flow_amount",
            locator=f"items.{i}.amount",
            metadata={
                "source_record_key": row["transaction_id"],
                "journal_entry_id": row["journal_entry_id"],
            },
        )


def transaction_receipt(rows, *, ledger_id, operation):
    return {
        "items": [
            {
                "transaction_id": str(r.id),
                "journal_entry_id": str(r.journal_entry_id),
                "account_id": str(r.account_id),
                "counter_account_id": str(r.counter_account_id)
                if r.counter_account_id
                else None,
                "type": r.type,
                "entry_kind": r.entry_kind,
                "category_id": str(r.category_id) if r.category_id else None,
                "category_snapshot": r.category_snapshot,
                "category_name": (r.category_snapshot or {}).get("name"),
                "category_path": (r.category_snapshot or {}).get("path"),
                "date": r.date.isoformat(),
                "description": r.description,
                "notes": r.notes,
                "tags": r.tags,
                "exclude_from_budget": r.exclude_from_budget,
                "exclude_from_ei": r.exclude_from_ei,
                "amount": str(r.amount),
                "currency": r.currency,
            }
            for r in rows
        ],
        "query_scope": {
            "ledger_id": str(ledger_id),
            "as_of": ledger_business_date().isoformat(),
            "operation": operation,
        },
    }


def reconciliation_evidence(data):
    for i, item in enumerate(data["items"]):
        row = item["reconciliation"]
        for field in (
            "balance_before",
            "target_balance",
            "difference_amount",
            "balance_after",
        ):
            yield EvidenceObservation(
                source="ledger",
                kind="metric",
                label=field.replace("_", " ").capitalize(),
                display_value=f"{row[field]} {row['currency']}",
                numeric_value=Decimal(row[field]),
                unit="currency",
                currency=row["currency"],
                measure="account_balance_change"
                if field == "difference_amount"
                else "account_balance",
                locator=f"items.{i}.reconciliation.{field}",
                metadata={
                    "source_record_key": row["id"],
                    "account_id": row["account_id"],
                    "transaction_date": row["transaction_date"],
                    "correction_transaction_id": row["correction_transaction_id"],
                },
            )


def build_command_executor(market_data_provider):
    def insert_entities(domain):
        @asynccontextmanager
        async def insert(args):
            repo = (
                LedgerAccountRepository(
                    args.ledger_id, market_data_provider=market_data_provider
                )
                if domain == "account"
                else LedgerCategoryRepository(args.ledger_id)
            )
            session = current_ledger_unit_of_work()
            ledger_id = await repo._resolve_ledger_id(session)
            rows = [row.model_dump(mode="python") for row in args.rows]
            result = await (
                repo.create_accounts(rows)
                if domain == "account"
                else repo.create_many(rows)
            )
            yield {
                "accounts" if domain == "account" else "items": to_jsonable_python(
                    result
                ),
                "count" if domain == "account" else "total": len(result),
                "ledger_id": str(ledger_id),
                "query_scope": {
                    "ledger_id": str(ledger_id),
                    "as_of": ledger_business_date().isoformat(),
                    "operation": f"{domain}.insert",
                },
            }

        return insert

    @asynccontextmanager
    async def insert_transactions(args):
        writer = LedgerTransactionModule(
            args.ledger_id,
            market_data_provider=market_data_provider,
        )
        session = current_ledger_unit_of_work()
        ledger_id = await writer._resolve_ledger_id(session)
        batch = await writer.create_many(
            [r.model_dump(by_alias=True, exclude_none=True) for r in args.rows],
            session=session,
            ledger_id=ledger_id,
        )
        # Seal values and evidence before this transaction commits. The
        # writer's returned rows supply the receipt without another read.
        yield {
            **transaction_receipt(
                batch.rows, ledger_id=ledger_id, operation="transaction.insert"
            ),
            "source_records": [source_record(source) for source in batch.sources],
        }

    commands = [
        Command(
            domain="transaction",
            action="insert",
            producer="transaction.insert",
            parameters=resolve_command("transaction", "insert").parameters,
            execute=insert_transactions,
            batch_field="rows",
            extractors=(transaction_evidence,),
            rows="items",
            keys=("transaction_id",),
            meaning=("Committed journal transactions with recorded category ancestry."),
            results={
                "tags": ResultShape(
                    domain="transaction",
                    producer="transaction.insert",
                    extractors=(),
                    rows="items.*.tags",
                    keys=("tag",),
                    element="tag",
                    meaning="Committed tags with their transaction identity.",
                    parents=(
                        ParentColumn(
                            name="transaction_id",
                            rows="items.*",
                            field="transaction_id",
                            schema={"type": "string", "format": "uuid"},
                        ),
                    ),
                    columns={
                        "transaction_id": {"type": "string", "format": "uuid"},
                        "tag": {"type": "string"},
                    },
                    default_columns=("transaction_id", "tag"),
                ),
                "sources": ResultShape(
                    domain="transaction",
                    producer="transaction.insert",
                    extractors=(),
                    rows="source_records",
                    keys=("provider", "account_id", "external_id"),
                    meaning=(
                        "Committed external records linked to their transaction, "
                        "including original source fields."
                    ),
                    columns=columns_for_model(TransactionSourceRecord),
                    default_columns=(
                        "transaction_id",
                        "provider",
                        "external_id",
                        "account_id",
                        "record_kind",
                        "is_primary",
                        "data_json",
                    ),
                ),
            },
            columns={
                **{
                    name: {"type": "string"}
                    for name in (
                        "transaction_id",
                        "journal_entry_id",
                        "type",
                        "entry_kind",
                        "account_id",
                        "category_id",
                        "category_name",
                        "category_path",
                        "date",
                        "description",
                        "currency",
                    )
                },
                "counter_account_id": {
                    "type": "string",
                    "format": "uuid",
                    "nullable": True,
                },
                "exclude_from_budget": {"type": "boolean"},
                "exclude_from_ei": {"type": "boolean"},
                "notes": {"type": "string", "nullable": True},
                "amount": {"type": "quantity", "unit": "currency"},
            },
            default_columns=("description", "date", "amount", "category_name"),
        ),
    ]
    for domain, response, extractor, rows, defaults in (
        (
            "account",
            AccountResponse,
            extract_accounts_read_evidence,
            "accounts",
            ("name", "type", "currency_code", "current_balance"),
        ),
        (
            "category",
            CategoryResponse,
            extract_categories_read_evidence,
            "items",
            ("name", "type", "full_path"),
        ),
    ):
        commands.append(
            Command(
                domain=domain,
                action="insert",
                producer=f"{domain}.insert",
                parameters=resolve_command(domain, "insert").parameters,
                execute=insert_entities(domain),
                batch_field="rows",
                extractors=(extractor,),
                rows=rows,
                keys=("id",),
                meaning=resolve_command(domain, "insert").meaning,
                columns=columns_for_model(response),
                default_columns=defaults,
            )
        )

    def execute(domain, action, result_data):
        @asynccontextmanager
        async def commit(parameters):
            context = current_command_request()
            session = current_ledger_unit_of_work()
            with command_execution_scope(
                CommandExecutionContext(context.actor, session)
            ):
                executor = LedgerCommandExecutor(
                    market_data_provider, context=context, session=session
                )
                result = await getattr(executor, f"{domain}_{action}")(parameters)
                receipt = result_data(result)
                yield {
                    **receipt,
                    "query_scope": {
                        **receipt.get("query_scope", {}),
                        "operation": f"{domain}.{action}",
                        "actor": context.actor,
                        "as_of": ledger_business_date().isoformat(),
                    },
                }

        return commit

    commands.append(
        Command(
            domain="account",
            action="reconcile",
            producer="account.reconcile",
            parameters=resolve_command("account", "reconcile").parameters,
            execute=execute("account", "reconcile", lambda result: result),
            extractors=(reconciliation_evidence,),
            rows="items.*.reconciliation",
            keys=("id",),
            parents=(
                ParentColumn(
                    name="idempotent_retry",
                    rows="items.*",
                    field="idempotent_retry",
                    schema={"type": "boolean"},
                    key=False,
                ),
            ),
            meaning=resolve_command("account", "reconcile").meaning,
            columns={
                **columns_for_model(ReconciliationRecord),
                "idempotent_retry": {"type": "boolean"},
            },
            default_columns=(
                "account_id",
                "transaction_date",
                "balance_before",
                "difference_amount",
                "balance_after",
                "status",
            ),
        )
    )

    from vestry.application.services.vql import build_catalog

    record_relations = build_catalog(market_data_provider)
    budget_definition = record_relations.resolve("budget", "definition")
    budget_command = resolve_command("budget", "plan")
    commands.append(
        Command(
            **{
                field.name: getattr(budget_definition, field.name)
                for field in dataclass_fields(ResultShape)
                if field.name not in {"producer", "meaning"}
            },
            producer="budget.plan",
            meaning=budget_command.meaning,
            action=budget_command.action,
            parameters=budget_command.parameters,
            execute=execute(
                "budget",
                "plan",
                lambda result: BudgetPlanService.validate(result).model_dump(
                    mode="python"
                ),
            ),
            results={
                suffix: record_relations.resolve("budget", f"definition_{suffix}")
                for suffix in ("categories", "tags", "leaves")
            },
        )
    )
    definitions = [
        d
        for d in COMMAND_DEFINITIONS
        if d.action != "insert"
        and (d.domain, d.action) not in {("account", "reconcile"), ("budget", "plan")}
    ]
    for definition in definitions:
        domain, action = definition.domain, definition.action
        parameters, meaning = definition.parameters, definition.meaning
        record = (
            record_relations.resolve(domain, definition.result_view)
            if definition.result_view is not None
            else None
        )
        result_rows = (
            ".".join(filter(None, ("results.*.result", definition.result_path)))
            if record
            else "fields"
        )
        column_paths = (
            {"frequency": "schedule.frequency"} if domain == "subscription" else {}
        )
        columns = (
            {
                **record.columns,
                "deleted": {"type": "boolean"},
                "removed": {"type": "boolean"},
            }
            if record
            else {"field": {"type": "string"}, "value": {"type": "scalar"}}
        )
        receipt_rows = result_rows if record else None
        receipt_columns = columns
        if domain == "payment":
            # A write confirms the affected bill and payment. Per-transaction
            # statement activity belongs to a later analysis query, not to the
            # command receipt's evidence graph.
            statement_columns = {
                **columns_for_model(LedgerStatementHistoryItem),
                **{
                    name: shape
                    for name, shape in columns_for_model(
                        CreditCardStatementResponse
                    ).items()
                    if name.startswith(("manual_close_", "carry_forward_"))
                },
            }
            receipt_rows = "results.*.result"
            receipt_columns = (
                {
                    **{
                        "statement." + name: shape
                        for name, shape in statement_columns.items()
                    },
                    "transaction": {"type": "object"},
                }
                if action == "pay_statement"
                else statement_columns
            )

        def fields(
            result,
            operation=f"{domain}.{action}",
            rows=receipt_rows,
            columns=receipt_columns,
            column_paths=column_paths,
        ):
            results = [{"action": operation, "result": result}]
            return {
                "results": results,
                "fields": receipt_fields(
                    results, rows=rows, columns=columns, column_paths=column_paths
                ),
            }

        commands.append(
            Command(
                domain=domain,
                action=action,
                producer=f"{domain}.{action}",
                parameters=parameters,
                execute=execute(
                    domain,
                    action,
                    fields,
                ),
                prepare=(
                    partial(resolve_subscription_changes, market_data_provider)
                    if (domain, action) == ("subscription", "change")
                    else None
                ),
                extractors=(
                    partial(
                        receipt_evidence,
                        columns=columns,
                        column_paths=column_paths,
                        rows=result_rows if record else None,
                    ),
                ),
                rows=result_rows,
                keys=record.keys if record else ("source_locator",),
                column_references={} if record else {"value": "source_locator"},
                column_paths=column_paths,
                meaning=meaning,
                columns=columns,
                default_columns=record.default_columns
                if record
                else ("field", "value"),
            )
        )

    @asynccontextmanager
    async def transaction():
        async with session_scope() as session:
            with ledger_unit_of_work_scope(session):
                yield

    return CommandExecutor(commands, transaction_scope=transaction)
