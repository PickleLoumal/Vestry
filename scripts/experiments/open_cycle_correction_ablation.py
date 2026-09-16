"""Real PostgreSQL ablation; isolated tenants, all writes rolled back.

Run with the normal ledger/test DSNs configured. The three historical variants
load the exact pre-fix payment service from BASELINE; production files are never
rewritten. `current` exercises the working implementation.
"""

from __future__ import annotations

import ast
import asyncio
import json
import subprocess
from contextlib import nullcontext
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from sqlalchemy import func, select

import vestry.application.services.credit_card_payment as payment_module
import vestry.ledger.repositories.credit_card_statement as statement_module
import vestry.ledger.services.credit_card_statements as draft_module
from vestry.application.services.reconciliation import AccountReconciliationService
from vestry.application.services.transaction_write import LedgerTransactionModule
from vestry.ledger.business_date import business_date_scope
from vestry.ledger.db import (
    close_ledger_engine,
    ledger_unit_of_work_scope,
    session_scope,
)
from vestry.ledger.models import (
    AccountModel,
    AccountReconciliationModel,
    CreditCardProfileModel,
    CurrentTransactionModel,
)
from vestry.ledger.repositories.credit_card_statement import (
    CreditCardStatementRepository,
)
from vestry.ledger.repositories.ledger import LedgerRepository
from vestry.ledger.tenancy import ledger_owner_scope

BASELINE = "d971497d223c25ea333a18562262ebd4af3eef1b"
DAY = date(2026, 7, 20)


def statement_builder(variant):
    if variant == "current":
        return nullcontext()
    source = subprocess.check_output(
        ["git", "show", f"{BASELINE}:vestry/ledger/services/credit_card_statements.py"],
        text=True,
    )
    node = next(
        node
        for node in ast.parse(source).body
        if isinstance(node, ast.FunctionDef) and node.name == "build_statement_drafts"
    )
    namespace = vars(draft_module).copy()
    exec(
        compile(ast.Module(body=[node], type_ignores=[]), "<baseline-drafts>", "exec"),
        namespace,
    )
    return patch.object(
        statement_module, "build_statement_drafts", namespace["build_statement_drafts"]
    )


def payment_service(variant):
    if variant == "current":
        return payment_module.CreditCardPaymentService
    source = subprocess.check_output(
        [
            "git",
            "show",
            f"{BASELINE}:vestry/application/services/credit_card_payment.py",
        ],
        text=True,
    )
    guard = """            if (
                decision == "reconcile"
                and self._statement_is_open(statement, business_date)
            ):
                raise ValueError(
                    "Cannot reconcile an open cycle that is still accruing charges"
                )
"""
    assert source.count(guard) == 1
    if variant != "baseline":
        source = source.replace(guard, "")
    if variant == "remove_guard_and_freeze":
        source = source.replace(
            'if decision == "reconcile" and paid_amount != original_statement_balance:',
            'if decision == "reconcile" and paid_amount != original_statement_balance '
            "and not self._statement_is_open(statement, business_date):",
        )
    namespace = vars(payment_module).copy()
    exec(compile(source, f"<ablation:{variant}>", "exec"), namespace)
    return namespace["CreditCardPaymentService"]


async def run_case(
    variant, amount, *, currency="HKD", grace_window=False, minimum_rule="fixed_amount"
):
    owner = f"open-correction-ablation-{uuid4().hex}"
    result = {"variant": variant, "payment": str(amount)}
    day = date(2026, 7, 5) if grace_window else DAY
    created = datetime(2026, 6 if grace_window else 7, 1, tzinfo=UTC)
    result.update(currency=currency, grace_window=grace_window)
    with (
        ledger_owner_scope(owner),
        business_date_scope(day),
        statement_builder(variant),
    ):
        async with session_scope() as session:
            try:
                with ledger_unit_of_work_scope(session):
                    ledgers = LedgerRepository(owner_user_id=owner)
                    ledger_id = await ledgers.ensure_primary_ledger()
                    await ledgers.update_ledger(
                        str(ledger_id), reporting_currency=currency
                    )
                    funding = AccountModel(
                        ledger_id=ledger_id,
                        name="Ablation cash",
                        type="asset",
                        currency=currency,
                        opening_balance=Decimal("5000"),
                        opening_balance_as_of=created.date(),
                    )
                    card = AccountModel(
                        ledger_id=ledger_id,
                        name="Ablation card",
                        type="credit_card",
                        currency=currency,
                        opening_balance=Decimal("-1000"),
                        opening_balance_as_of=created.date(),
                        created_at=created,
                    )
                    session.add_all([funding, card])
                    await session.flush()
                    session.add(
                        CreditCardProfileModel(
                            account_id=card.id,
                            statement_day=30,
                            payment_due_day=10,
                            default_funding_account_id=funding.id,
                            minimum_payment_rule=minimum_rule,
                            minimum_payment_fixed_amount=Decimal("100"),
                        )
                    )
                    await session.flush()
                    repo = CreditCardStatementRepository(owner_user_id=owner)
                    writer = LedgerTransactionModule(
                        ledger_id=str(ledger_id), owner_user_id=owner
                    )
                    balances = AccountReconciliationService(
                        ledger_id=str(ledger_id), owner_user_id=owner
                    )
                    statement = (await repo.list_statements(str(card.id)))[0]
                    request = {
                        "account_id": str(card.id),
                        "statement_id": statement["id"],
                        "mode": "custom",
                        "custom_amount": amount,
                        "funding_account_id": str(funding.id),
                        "decision": "reconcile",
                        "payment_date": day,
                        "idempotency_key": "ablation-payment",
                    }

                    async def capture(payload):
                        balance = await balances.get_target_balance_snapshot(
                            account_id=str(card.id)
                        )
                        return {
                            key: str(payload[key])
                            for key in (
                                "statement_balance",
                                "new_charges",
                                "remaining_due",
                                "signed_remainder",
                                "cash_paid_amount",
                                "statement_credit_amount",
                                "balance_correction_amount",
                                "is_open",
                                "is_confirmed",
                                "source",
                            )
                        } | {"card_balance": str(balance.current_balance)}

                    service = payment_service(variant)(owner_user_id=owner)
                    try:
                        paid = await service.pay_statement(**request)
                    except ValueError as exc:
                        result["error"] = str(exc)
                        result["transaction_count"] = await session.scalar(
                            select(func.count())
                            .select_from(CurrentTransactionModel)
                            .where(
                                CurrentTransactionModel.ledger_id == ledger_id,
                            )
                        )
                        return result
                    result["immediate"] = await capture(paid["statement"])
                    result["refresh"] = await capture(
                        (await repo.list_statements(str(card.id)))[0]
                    )
                    await writer.create(
                        {
                            "amount": "50",
                            "currency": currency,
                            "type": "expense",
                            "source_account_id": str(card.id),
                            "date": day.isoformat(),
                            "description": "Later purchase",
                            "category_id": None,
                        }
                    )
                    result["later_purchase"] = await capture(
                        (await repo.list_statements(str(card.id)))[0]
                    )
                    replay = await service.pay_statement(**request)
                    result["retry_same_transaction"] = (
                        replay["transaction"]["id"] == paid["transaction"]["id"]
                    )
                    result["active_transactions_after_retry"] = await session.scalar(
                        select(func.count())
                        .select_from(CurrentTransactionModel)
                        .where(
                            CurrentTransactionModel.ledger_id == ledger_id,
                        )
                    )
                    drafts = await repo._build_drafts(session, card, date(2026, 8, 20))
                    result["next_cycle_previous_balance"] = str(
                        drafts[-1].previous_balance
                    )
                    correction = await session.scalar(
                        select(AccountReconciliationModel).where(
                            AccountReconciliationModel.ledger_id == ledger_id,
                        )
                    )
                    await writer.void(str(correction.correction_transaction_id))
                    result["delete_correction"] = await capture(
                        (await repo.list_statements(str(card.id)))[0]
                    )
                    replay = await service.pay_statement(**request)
                    result["replay_after_delete"] = await capture(replay["statement"])
                    result["correction_status_after_replay"] = correction.status
                    funding_balance = await balances.get_target_balance_snapshot(
                        account_id=str(funding.id)
                    )
                    result["funding_balance"] = str(funding_balance.current_balance)
                    return result
            finally:
                await session.rollback()


async def main():
    import sys

    variants = sys.argv[1:] or ["baseline", "remove_guard", "remove_guard_and_freeze"]
    results = []
    try:
        for variant in variants:
            for amount in (Decimal("800"), Decimal("1200")):
                result = await run_case(variant, amount)
                results.append(result)
                print(json.dumps(result, indent=2), flush=True)
    finally:
        await close_ledger_engine()
    directory = Path("artifacts/open-cycle-correction-ablation")
    directory.mkdir(parents=True, exist_ok=True)
    (directory / ("-".join(variants) + ".json")).write_text(
        json.dumps(results, indent=2) + "\n"
    )


if __name__ == "__main__":
    asyncio.run(main())
