"""Coding-runtime access to existing canonical ledger commands and their contracts."""

import uuid
from datetime import UTC, date, datetime
from decimal import Decimal

from sqlalchemy import text

from vestry.application.services.reconciliation import AccountReconciliationService
from vestry.application.services.transaction_write import (
    ENTRY_KINDS_BY_TRANSACTION_TYPE,
    LedgerTransactionModule,
)
from vestry.ledger.currencies import currency_minor_units, supported_currency_codes
from vestry.ledger.db import ledger_unit_of_work_scope, session_scope
from vestry.ledger.models import LedgerModel
from vestry.ledger.repositories.account import LedgerAccountRepository
from vestry.ledger.repositories.category import LedgerCategoryRepository
from vestry.ledger.services.account_balance import compute_account_balances
from vestry.ledger.services.account_write_lock import lock_ledger_accounts_for_write
from vestry.ledger.tag_query import CANONICAL_LEDGER_TAGS


class LedgerExecutionService:
    def __init__(self, *, market_data_provider, row_models):
        self.market_data_provider = market_data_provider
        self.row_models = row_models

    async def execute(self, request):
        operation = request["operation"]
        if operation == "describe":
            name = request.get("name")
            if name is not None and name not in self.row_models:
                raise ValueError(f"Unsupported ledger operation: {name}")
            return {
                "operations": {
                    key: model.model_json_schema()
                    for key, model in self.row_models.items()
                    if name is None or key == name
                },
                "transaction_entry_kinds": {
                    key: sorted(kinds)
                    for key, kinds in ENTRY_KINDS_BY_TRANSACTION_TYPE.items()
                },
                "business_tags": list(CANONICAL_LEDGER_TAGS),
                "currency_minor_units": {
                    code: currency_minor_units(code)
                    for code in sorted(supported_currency_codes())
                },
            }
        if operation not in self.row_models:
            raise ValueError(f"Unsupported ledger operation: {operation}")
        # The same models advertise and validate the executable fields. No
        # unknown command fields can silently disappear before a financial write.
        raw_rows = request["rows"]
        if not isinstance(raw_rows, list):
            raise ValueError("rows must be an array")
        model = self.row_models[operation]
        rows = []
        for index, row in enumerate(raw_rows):
            try:
                parsed = model.model_validate(row)
                rows.append(
                    parsed.model_dump(mode="python", by_alias=True, exclude_none=True)
                )
            except ValueError as exc:
                # Pydantic owns field errors; do not echo financial input values.
                from pydantic import ValidationError

                if isinstance(exc, ValidationError):
                    paths = [
                        ".".join(map(str, error["loc"]))
                        for error in exc.errors(include_input=False)
                    ]
                    raise ValueError(
                        f"rows.{index}: invalid fields {', '.join(paths)}"
                    ) from exc
                raise
        ledger_id = uuid.UUID(request["ledger_id"])
        async with session_scope() as session:
            ledger = await session.get(LedgerModel, ledger_id)
            if ledger is None:
                raise ValueError("Ledger not found")
            owner = str(ledger.owner_user_id)
            with ledger_unit_of_work_scope(session):
                if operation == "create_transactions":
                    writer = LedgerTransactionModule(
                        str(ledger_id),
                        market_data_provider=self.market_data_provider,
                        owner_user_id=owner,
                    )
                    posted = await writer.create_many(
                        rows, session=session, ledger_id=ledger_id
                    )
                    result = [
                        {
                            "transaction_id": str(row.id),
                            "journal_entry_id": str(row.journal_entry_id),
                            "account_id": str(row.account_id),
                            "category_id": str(row.category_id)
                            if row.category_id
                            else None,
                            "category_snapshot": row.category_snapshot,
                            "category_name": (row.category_snapshot or {}).get("name"),
                            "category_path": (row.category_snapshot or {}).get("path"),
                            "date": row.date.isoformat(),
                            "description": row.description,
                            "amount": str(row.amount),
                            "currency": row.currency,
                        }
                        for row in posted
                    ]
                elif operation == "create_accounts":
                    repository = LedgerAccountRepository(
                        str(ledger_id),
                        owner_user_id=owner,
                        market_data_provider=self.market_data_provider,
                    )
                    result = []
                    for row in rows:
                        arguments = dict(row)
                        arguments["opening_balance"] = Decimal(
                            str(arguments["opening_balance"])
                        )
                        if isinstance(arguments.get("opening_balance_as_of"), str):
                            arguments["opening_balance_as_of"] = date.fromisoformat(
                                arguments["opening_balance_as_of"]
                            )
                        account = await repository.create_account(**arguments)
                        result.append(
                            {
                                "account_id": account["id"],
                                "id": account["id"],
                                "name": account["name"],
                                "type": account["type"],
                                "currency": account["currency_code"],
                                "balance": account["current_balance"],
                            }
                        )
                elif operation == "create_categories":
                    repository = LedgerCategoryRepository(
                        str(ledger_id), owner_user_id=owner
                    )
                    result = [await repository.create(**row) for row in rows]
                else:
                    locked_accounts = await lock_ledger_accounts_for_write(
                        session,
                        ledger_id=ledger_id,
                        account_ids=[uuid.UUID(row["account_id"]) for row in rows],
                    )
                    service = AccountReconciliationService(
                        str(ledger_id),
                        owner_user_id=owner,
                        market_data_provider=self.market_data_provider,
                    )
                    command = (
                        service.reconcile_target_balance
                        if operation == "reconcile_balances"
                        else service.apply_balance_correction
                    )
                    result = []
                    for row in rows:
                        arguments = dict(row)
                        as_of = arguments.pop("date")
                        applied = await command(
                            **arguments,
                            transaction_date=as_of,
                            trigger_source="coding_runtime",
                            session=session,
                        )
                        result.append(
                            {
                                **applied["reconciliation"],
                                "idempotent_retry": applied["idempotent_retry"],
                            }
                        )
                # Capture bounded ledger-wide facts after the canonical commands,
                # in their own transaction. The bridge exposes them only after commit.
                await session.flush()
                state = await self._ledger_state(session, ledger_id)
                if operation in {"reconcile_balances", "correct_balances"}:
                    balances = await compute_account_balances(
                        session=session,
                        ledger_id=ledger_id,
                        accounts=list(locked_accounts.values()),
                    )
                    state["reconciled_account_count"] = len(balances)
                    state["nonzero_reconciled_account_count"] = sum(
                        balance != 0 for balance in balances.values()
                    )
        return {"rows": result, "ledger_state": state}

    @staticmethod
    async def _ledger_state(session, ledger_id):
        row = (
            (
                await session.execute(
                    text("""
                        SELECT * FROM (
                          SELECT
                            count(*) FILTER (WHERE NOT is_system)
                              AS user_account_count,
                            count(*) FILTER (WHERE is_system)
                              AS system_account_count
                          FROM accounts WHERE ledger_id=:ledger
                        ) AS account_counts
                        CROSS JOIN (
                          SELECT count(*) AS category_count,
                            count(*) FILTER (WHERE parent_id IS NULL)
                              AS root_category_count,
                            count(*) FILTER (WHERE parent_id IS NOT NULL)
                              AS child_category_count
                          FROM categories WHERE ledger_id=:ledger
                        ) AS category_counts
                        CROSS JOIN (
                          SELECT count(*) AS transaction_count
                          FROM transactions WHERE ledger_id=:ledger
                        ) AS transaction_counts
                        CROSS JOIN (
                          SELECT count(*) AS journal_count
                          FROM journal_entries WHERE ledger_id=:ledger
                        ) AS journal_counts
                        CROSS JOIN (
                          SELECT count(*) AS source_record_count,
                            count(DISTINCT transaction_id)
                              FILTER (WHERE provider LIKE 'csv:%')
                              AS imported_transaction_count
                          FROM transaction_source_identities WHERE ledger_id=:ledger
                        ) AS source_counts
                        CROSS JOIN (
                          SELECT
                            count(*) FILTER (WHERE request_kind='target_balance')
                              AS target_reconciliation_count,
                            count(*) FILTER (WHERE request_kind='balance_correction')
                              AS balance_correction_count
                          FROM account_reconciliations WHERE ledger_id=:ledger
                        ) AS reconciliation_counts
                    """),
                    {"ledger": ledger_id},
                )
            )
            .mappings()
            .one()
        )
        return {
            "ledger_id": str(ledger_id),
            "captured_at": datetime.now(UTC).isoformat(),
            **dict(row),
        }
