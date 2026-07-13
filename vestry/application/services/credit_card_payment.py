"""Application service for paying persisted credit-card statements."""

from __future__ import annotations

import contextlib
from datetime import date
from decimal import Decimal
from typing import Any, Literal

from sqlalchemy import func, select
from sqlalchemy.orm import selectinload

from vestry.application.services.reconciliation import AccountReconciliationService
from vestry.application.services.transaction_write import TransactionWriteService
from vestry.ledger.db import session_scope
from vestry.ledger.models import (
    AccountModel,
    CreditCardStatementModel,
    CreditCardStatementPaymentModel,
    LedgerModel,
)
from vestry.ledger.repositories.base import LedgerRepositoryBase
from vestry.ledger.repositories.credit_card_statement import (
    CreditCardStatementRepository,
)
from vestry.ledger.services.account_balance import compute_single_account_balance
from vestry.ledger.services.credit_card_statements import (
    classify_payment,
    payment_progress,
    remaining_statement_due,
    resolve_payment_amount,
)

PaymentMode = Literal["minimum", "full", "custom"]
OverUnderDecision = Literal["carry", "overpay", "reconcile"]


class CreditCardPaymentService(LedgerRepositoryBase):
    """Pay a statement by creating a real funding-account to card transfer."""

    async def pay_statement(
        self,
        *,
        account_id: str,
        statement_id: str,
        mode: PaymentMode,
        custom_amount: Decimal | None = None,
        funding_account_id: str | None = None,
        decision: OverUnderDecision | None = None,
        payment_date: date | None = None,
    ) -> dict[str, Any]:
        reconciliation_payload: dict[str, str] | None = None
        # Re-derive snapshots first so we pay against the live cycle, not a stale
        # one. This matters most for the open cycle, which keeps accruing charges
        # and inflows. Reuses build_statement_drafts (the single source of truth).
        # A card missing statement_day / payment_due_day cannot derive drafts; a
        # confirmed snapshot is still payable, so we skip the refresh there.
        with contextlib.suppress(ValueError):
            await CreditCardStatementRepository(
                owner_user_id=self._owner_user_id,
            ).list_statements(account_id)
        async with session_scope() as session:
            statement = await self._load_statement(session, account_id, statement_id)
            if statement is None:
                raise ValueError("Statement not found")
            account = statement.account
            if account is None or account.subtype != "credit_card":
                raise ValueError("Statement account is not a credit card")
            if decision == "reconcile" and statement.closing_date > date.today():
                raise ValueError(
                    "Cannot reconcile an open cycle that is still accruing charges"
                )

            funding_id = funding_account_id or (
                str(account.credit_card_profile.default_funding_account_id)
                if account.credit_card_profile
                and account.credit_card_profile.default_funding_account_id
                else None
            )
            if funding_id is None:
                raise ValueError("funding_account_id is required")
            funding_stmt = (
                select(AccountModel)
                .join(LedgerModel, LedgerModel.id == AccountModel.ledger_id)
                .where(
                    AccountModel.id == self._coerce_uuid(funding_id),
                    AccountModel.ledger_id == account.ledger_id,
                    AccountModel.is_system.is_(False),
                    AccountModel.type == "asset",
                )
            )
            if self._owner_user_id:
                funding_stmt = funding_stmt.where(
                    LedgerModel.owner_user_id == self._owner_user_id
                )
            funding = (await session.execute(funding_stmt)).scalars().first()
            if funding is None:
                raise ValueError("Funding account not found")

            # "paid" baseline = max(date-allocated inflows, explicit payments). The
            # date-allocated figure counts organic inflows (so we never overpay an
            # open cycle already covered by income/transfers); the explicit ledger
            # counts late payments dated outside the cycle (so we never double-pay).
            explicit_paid = await self._sum_paid_amount(session, statement.id)
            existing_paid_amount = self._effective_paid_baseline(
                draft_paid=statement.paid_amount,
                explicit_paid=explicit_paid,
            )
            original_statement_balance = self._money(statement.statement_balance)
            remaining_due = remaining_statement_due(
                statement_balance=statement.statement_balance,
                paid_amount=existing_paid_amount,
            )
            if remaining_due <= Decimal("0.00"):
                raise ValueError("Statement is already fully paid")

            amount = resolve_payment_amount(
                mode=mode,
                custom_amount=custom_amount,
                minimum_due=statement.minimum_payment_due,
                statement_balance=statement.statement_balance,
                paid_amount=existing_paid_amount,
            )
            if amount <= Decimal("0.00"):
                raise ValueError("Payment amount must be greater than zero")

            payment_kind = classify_payment(
                paid_amount=amount,
                statement_balance=remaining_due,
            )
            if payment_kind == "under" and decision not in {"carry", "reconcile"}:
                raise ValueError(
                    "Underpayment requires decision='carry' or 'reconcile'"
                )
            if payment_kind == "over" and decision not in {"overpay", "reconcile"}:
                raise ValueError(
                    "Overpayment requires decision='overpay' or 'reconcile'"
                )

            writer = TransactionWriteService(ledger_id=str(account.ledger_id))
            description = (
                f"Payment for {account.name} statement "
                f"{statement.closing_date.isoformat()}"
            )
            result = await writer.create_transaction(
                {
                    "type": "transfer",
                    "source_account_id": str(funding.id),
                    "destination_account_id": str(account.id),
                    "amount": float(amount),
                    "currency": account.currency,
                    "date": (payment_date or date.today()).isoformat(),
                    "transaction_date": (payment_date or date.today()).isoformat(),
                    "description": description,
                    "exclude_from_budget": True,
                    "exclude_from_ei": True,
                    "tags": ["credit-card-payment"],
                },
                session=session,
                ledger_id=account.ledger_id,
            )
            if not result.get("success"):
                raise ValueError(
                    str(result.get("message") or "Payment transfer failed")
                )
            tx_id = self._coerce_uuid(result["transaction"]["id"])
            session.add(
                CreditCardStatementPaymentModel(
                    statement_id=statement.id,
                    transaction_id=tx_id,
                    amount=amount,
                )
            )
            await session.flush()

            # The transfer we just wrote is itself a new inflow; the next draft
            # recompute will attribute it by date, so the effective paid total is
            # simply the baseline plus this payment.
            paid_amount = self._money(existing_paid_amount + amount)
            statement.paid_amount = paid_amount
            if decision == "reconcile" and paid_amount != original_statement_balance:
                self._protect_reconciled_statement(
                    statement,
                    paid_amount=paid_amount,
                )
            statement.status = self._status_for_paid_amount(
                paid_amount=paid_amount,
                statement_balance=statement.statement_balance,
            )

            if decision == "reconcile":
                current_balance = await compute_single_account_balance(
                    session=session,
                    ledger_id=account.ledger_id,
                    account=account,
                )
                target_balance = self._reconcile_target_balance(
                    current_balance=current_balance,
                    original_statement_balance=original_statement_balance,
                    paid_amount=paid_amount,
                )
                idempotency_key = (
                    f"credit-card-statement:{statement.id}:payment:{tx_id}"
                )
                reconciliation_payload = {
                    "account_id": str(account.id),
                    "target_balance": str(target_balance),
                    "currency": account.currency,
                    "expected_current_balance": str(current_balance),
                    "idempotency_key": idempotency_key,
                    "notes": "Credit-card statement payment reconciliation",
                }

            await session.flush()
            response = self._statement_payment_response(
                statement, result["transaction"]
            )

        if reconciliation_payload is not None:
            await AccountReconciliationService(
                ledger_id=self._ledger_id,
                owner_user_id=self._owner_user_id,
            ).apply_target_balance(**reconciliation_payload)
        return response

    async def _load_statement(
        self,
        session,
        account_id: str,
        statement_id: str,
    ) -> CreditCardStatementModel | None:
        stmt = (
            select(CreditCardStatementModel)
            .join(
                AccountModel,
                AccountModel.id == CreditCardStatementModel.account_id,
            )
            .join(LedgerModel, LedgerModel.id == AccountModel.ledger_id)
            .options(
                selectinload(CreditCardStatementModel.account).selectinload(
                    AccountModel.credit_card_profile
                )
            )
            .where(
                CreditCardStatementModel.id == self._coerce_uuid(statement_id),
                CreditCardStatementModel.account_id == self._coerce_uuid(account_id),
                CreditCardStatementModel.ledger_id == AccountModel.ledger_id,
                AccountModel.is_system.is_(False),
            )
        )
        if self._owner_user_id:
            stmt = stmt.where(LedgerModel.owner_user_id == self._owner_user_id)
        return (await session.execute(stmt)).scalars().first()

    @staticmethod
    async def _sum_paid_amount(session, statement_id) -> Decimal:
        total = await session.scalar(
            select(
                func.coalesce(func.sum(CreditCardStatementPaymentModel.amount), 0)
            ).where(CreditCardStatementPaymentModel.statement_id == statement_id)
        )
        return CreditCardPaymentService._money(total or 0)

    @staticmethod
    def _money(value: Decimal | float | int | str) -> Decimal:
        return Decimal(str(value)).quantize(Decimal("0.01"))

    @staticmethod
    def _effective_paid_baseline(
        *,
        draft_paid: Decimal | float | int | str | None,
        explicit_paid: Decimal | float | int | str | None,
    ) -> Decimal:
        return max(
            CreditCardPaymentService._money(draft_paid or 0),
            CreditCardPaymentService._money(explicit_paid or 0),
        )

    @staticmethod
    def _reconcile_target_balance(
        *,
        current_balance: Decimal,
        original_statement_balance: Decimal,
        paid_amount: Decimal,
    ) -> Decimal:
        delta = CreditCardPaymentService._money(
            paid_amount
        ) - CreditCardPaymentService._money(original_statement_balance)
        return CreditCardPaymentService._money(current_balance) - delta

    @staticmethod
    def _protect_reconciled_statement(
        statement: CreditCardStatementModel,
        *,
        paid_amount: Decimal,
    ) -> None:
        statement.statement_balance = CreditCardPaymentService._money(paid_amount)
        statement.is_confirmed = True
        statement.source = "reconciled"

    @staticmethod
    def _status_for_paid_amount(
        *,
        paid_amount: Decimal,
        statement_balance: Decimal,
    ) -> str:
        if paid_amount <= Decimal("0.00"):
            return "closed"
        if paid_amount >= statement_balance:
            return "paid"
        return "partially_paid"

    @staticmethod
    def _statement_payment_response(
        statement: CreditCardStatementModel,
        transaction: dict[str, Any],
        *,
        as_of: date | None = None,
    ) -> dict[str, Any]:
        today = as_of or date.today()
        progress = payment_progress(
            paid_amount=statement.paid_amount,
            statement_balance=statement.statement_balance,
        )
        return {
            "statement": {
                "id": str(statement.id),
                "account_id": str(statement.account_id),
                "ledger_id": str(statement.ledger_id),
                "cycle_start_date": statement.cycle_start_date.isoformat(),
                "closing_date": statement.closing_date.isoformat(),
                "due_date": statement.due_date.isoformat(),
                "previous_balance": float(statement.previous_balance),
                "new_charges": float(statement.new_charges),
                "payments_credits": float(statement.payments_credits),
                "statement_balance": float(statement.statement_balance),
                "minimum_payment_due": float(statement.minimum_payment_due),
                "paid_amount": float(statement.paid_amount),
                "payment_progress_label": progress.label,
                "payment_progress_kind": progress.kind,
                "payment_progress_paid_percent": progress.paid_percent,
                "payment_progress_overpaid_percent": progress.overpaid_percent,
                "status": statement.status,
                "source": statement.source,
                "is_confirmed": bool(statement.is_confirmed),
                "is_open": statement.closing_date > today
                and (
                    statement.manual_close_date is None
                    or statement.manual_close_date > today
                ),
                "carry_forward_disabled": bool(statement.carry_forward_disabled),
                "carry_forward_note": statement.carry_forward_note,
                "carry_forward_updated_at": (
                    statement.carry_forward_updated_at.isoformat()
                    if statement.carry_forward_updated_at is not None
                    else None
                ),
                "manually_closed": statement.manual_close_date is not None,
                "manual_close_date": (
                    statement.manual_close_date.isoformat()
                    if statement.manual_close_date is not None
                    else None
                ),
                "manual_close_note": statement.manual_close_note,
                "manual_close_updated_at": (
                    statement.manual_close_updated_at.isoformat()
                    if statement.manual_close_updated_at is not None
                    else None
                ),
                "manual_close_actionable": (
                    CreditCardStatementRepository._manual_close_actionable(
                        statement,
                        today,
                    )
                ),
                "notes": statement.notes,
            },
            "transaction": transaction,
        }
