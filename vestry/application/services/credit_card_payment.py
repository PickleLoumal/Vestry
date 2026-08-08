"""Application service for paying persisted credit-card statements."""

from __future__ import annotations

import contextlib
import hashlib
import json
from datetime import date
from decimal import Decimal
from typing import Any, Literal

from sqlalchemy import func, select
from sqlalchemy.orm import selectinload

from vestry.application.services.reconciliation import AccountReconciliationService
from vestry.application.services.transaction_write import LedgerTransactionModule
from vestry.ledger.business_date import ledger_business_date
from vestry.ledger.currencies import (
    quantize_currency_amount,
    validate_currency_amount_precision,
)
from vestry.ledger.db import session_scope
from vestry.ledger.models import (
    AccountModel,
    CreditCardStatementModel,
    CreditCardStatementPaymentModel,
    CurrentTransactionModel,
    LedgerModel,
)
from vestry.ledger.repositories.base import LedgerRepositoryBase
from vestry.ledger.repositories.credit_card_statement import (
    CreditCardStatementRepository,
)
from vestry.ledger.services.account_balance import compute_single_account_balance
from vestry.ledger.services.credit_card_statements import (
    classify_payment,
    remaining_statement_due,
    resolve_payment_amount,
)

PaymentMode = Literal["minimum", "full", "custom"]
OverUnderDecision = Literal["carry", "overpay", "reconcile"]


class CreditCardPaymentSnapshotConflictError(ValueError):
    """The statement changed after the user approved a payment revision."""


def is_credit_card_statement_payment_eligible(row: dict[str, Any]) -> bool:
    """Project payability from the statement lifecycle and FIFO obligation state."""

    return (
        row.get("cycle_state") in {"naturally_closed", "manually_closed"}
        and row.get("obligation_state") in {"unpaid", "partially_paid"}
        and Decimal(str(row.get("settlement_remaining_due") or 0)) > 0
    )


def credit_card_payment_snapshot_fingerprint(
    *,
    account_id: str,
    statement_id: str,
    closing_date: date | str,
    due_date: date | str,
    currency: str,
    statement_balance: Decimal,
    minimum_payment_due: Decimal,
    effective_paid_amount: Decimal,
    remaining_due: Decimal,
) -> str:
    """Hash the exact statement values from which an approved amount is derived."""

    normalized_currency = str(currency).upper()

    def money(value: Decimal) -> str:
        return format(
            quantize_currency_amount(Decimal(str(value)), normalized_currency),
            "f",
        )

    payload = {
        "account_id": str(account_id),
        "statement_id": str(statement_id),
        "closing_date": (
            closing_date.isoformat()
            if isinstance(closing_date, date)
            else str(closing_date)
        ),
        "due_date": (
            due_date.isoformat() if isinstance(due_date, date) else str(due_date)
        ),
        "currency": normalized_currency,
        "statement_balance": money(statement_balance),
        "minimum_payment_due": money(minimum_payment_due),
        "effective_paid_amount": money(effective_paid_amount),
        "remaining_due": money(remaining_due),
    }
    encoded = json.dumps(
        payload,
        allow_nan=False,
        ensure_ascii=True,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def validate_credit_card_payment_approval_snapshot(
    *,
    current_snapshot_fingerprint: str,
    expected_snapshot_fingerprint: str | None,
    current_payment_amount: Decimal,
    approved_payment_amount: Decimal | None,
) -> None:
    """Fail closed when execution no longer matches the approved revision."""

    if (
        expected_snapshot_fingerprint is not None
        and current_snapshot_fingerprint != expected_snapshot_fingerprint
    ):
        raise CreditCardPaymentSnapshotConflictError(
            "Credit-card statement changed after approval; refresh payment options "
            "and approve a new proposal"
        )
    if (
        approved_payment_amount is not None
        and current_payment_amount != approved_payment_amount
    ):
        raise CreditCardPaymentSnapshotConflictError(
            "Credit-card payment amount changed after approval; refresh payment "
            "options and approve a new proposal"
        )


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
        funding_amount: Decimal | None = None,
        decision: OverUnderDecision | None = None,
        payment_date: date | None = None,
        idempotency_key: str | None = None,
        require_finalized: bool = False,
        approved_payment_amount: Decimal | None = None,
        expected_snapshot_fingerprint: str | None = None,
    ) -> dict[str, Any]:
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
            if account is None or account.type != "credit_card":
                raise ValueError("Statement account is not a credit card")
            business_date = ledger_business_date()
            if require_finalized and self._statement_is_open(statement, business_date):
                raise ValueError(
                    "Open-cycle forecasts cannot be paid through the conversational "
                    "statement-payment tool"
                )
            if (
                decision == "reconcile"
                and self._statement_is_open(statement, business_date)
            ):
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

            normalized_idempotency_key = (idempotency_key or "").strip() or None
            if normalized_idempotency_key is not None:
                existing_payment = await self._load_idempotent_payment_transaction(
                    session,
                    statement_id=statement.id,
                    ledger_id=account.ledger_id,
                    idempotency_key=normalized_idempotency_key,
                )
                if existing_payment is not None:
                    existing_transaction, existing_payment_amount = existing_payment
                    self._validate_idempotent_payment_replay(
                        existing_transaction,
                        payment_amount=existing_payment_amount,
                        funding_account_id=funding.id,
                        card_account_id=account.id,
                        card_currency=account.currency,
                        funding_currency=funding.currency,
                        funding_amount=funding_amount,
                        mode=mode,
                        custom_amount=custom_amount,
                        payment_date=payment_date,
                    )
                    return self._statement_payment_response(
                        statement,
                        self._existing_transaction_payload(existing_transaction),
                        currency=account.currency,
                    )

            # "paid" baseline = max(date-allocated inflows, explicit payments). The
            # date-allocated figure counts organic inflows (so we never overpay an
            # open cycle already covered by income/transfers); the explicit ledger
            # counts late payments dated outside the cycle (so we never double-pay).
            explicit_paid = await self._sum_paid_amount(
                session,
                statement.id,
                currency=account.currency,
            )
            existing_paid_amount = self._effective_paid_baseline(
                draft_paid=statement.cash_paid_amount,
                explicit_paid=explicit_paid,
                currency=account.currency,
            )
            original_statement_balance = self._money(
                statement.statement_balance,
                currency=account.currency,
            )
            remaining_due = remaining_statement_due(
                statement_balance=statement.statement_balance,
                paid_amount=existing_paid_amount,
                currency=account.currency,
            )
            if remaining_due <= Decimal("0.00"):
                raise ValueError("Statement is already fully paid")

            amount = resolve_payment_amount(
                mode=mode,
                custom_amount=custom_amount,
                minimum_due=statement.minimum_payment_due,
                statement_balance=statement.statement_balance,
                paid_amount=existing_paid_amount,
                currency=account.currency,
            )
            if amount <= Decimal("0.00"):
                if mode == "minimum":
                    raise ValueError("Minimum payment is already satisfied")
                raise ValueError("Payment amount must be greater than zero")

            current_snapshot_fingerprint = credit_card_payment_snapshot_fingerprint(
                account_id=str(account.id),
                statement_id=str(statement.id),
                closing_date=statement.closing_date,
                due_date=statement.due_date,
                currency=account.currency,
                statement_balance=original_statement_balance,
                minimum_payment_due=self._money(
                    statement.minimum_payment_due,
                    currency=account.currency,
                ),
                effective_paid_amount=existing_paid_amount,
                remaining_due=remaining_due,
            )
            validate_credit_card_payment_approval_snapshot(
                current_snapshot_fingerprint=current_snapshot_fingerprint,
                expected_snapshot_fingerprint=expected_snapshot_fingerprint,
                current_payment_amount=amount,
                approved_payment_amount=(
                    None
                    if approved_payment_amount is None
                    else self._money(
                        approved_payment_amount,
                        currency=account.currency,
                    )
                ),
            )

            source_amount = self._resolve_funding_amount(
                payment_amount=amount,
                card_currency=account.currency,
                funding_amount=funding_amount,
                funding_currency=funding.currency,
            )

            payment_kind = classify_payment(
                paid_amount=amount,
                statement_balance=remaining_due,
                currency=account.currency,
            )
            if payment_kind == "under" and decision not in {"carry", "reconcile"}:
                raise ValueError(
                    "Underpayment requires decision='carry' or 'reconcile'"
                )
            if payment_kind == "over" and decision not in {"overpay", "reconcile"}:
                raise ValueError(
                    "Overpayment requires decision='overpay' or 'reconcile'"
                )

            transactions = LedgerTransactionModule(ledger_id=str(account.ledger_id))
            description = (
                f"Payment for {account.name} statement "
                f"{statement.closing_date.isoformat()}"
            )
            payment_payload: dict[str, Any] = {
                "type": "transfer",
                "source_account_id": str(funding.id),
                "destination_account_id": str(account.id),
                "amount": float(source_amount),
                "currency": funding.currency,
                "date": (payment_date or ledger_business_date()).isoformat(),
                "transaction_date": (
                    payment_date or ledger_business_date()
                ).isoformat(),
                "description": description,
                "exclude_from_budget": True,
                "exclude_from_ei": True,
                "tags": [],
                "source_type": "credit_card_payment",
                "source_id": str(statement.id),
            }
            if funding.currency.upper() != account.currency.upper():
                payment_payload.update(
                    {
                        "original_amount": float(source_amount),
                        "original_currency": funding.currency,
                        "settled_amount": float(amount),
                        "settled_currency": account.currency,
                        "fx_rate_source": "actual_received_amount",
                    }
                )
            if normalized_idempotency_key is not None:
                payment_payload["idempotency_key"] = normalized_idempotency_key
                payment_payload["external_ref"] = self._payment_external_ref(
                    statement_id=statement.id,
                    idempotency_key=normalized_idempotency_key,
                )
            result = await transactions.create(
                payment_payload,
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
            paid_amount = self._money(
                existing_paid_amount + amount,
                currency=account.currency,
            )
            statement.paid_amount = paid_amount
            statement.cash_paid_amount = paid_amount
            if decision == "reconcile" and paid_amount != original_statement_balance:
                self._protect_reconciled_statement(
                    statement,
                    paid_amount=paid_amount,
                    currency=account.currency,
                )
            statement.status = self._status_for_paid_amount(
                paid_amount=paid_amount,
                statement_balance=statement.statement_balance,
                is_open=self._statement_is_open(statement, ledger_business_date()),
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
                    currency=account.currency,
                )
                reconciliation_idempotency_key = (
                    f"credit-card-statement:{statement.id}:payment:{tx_id}"
                )
                await AccountReconciliationService(
                    ledger_id=str(account.ledger_id),
                    owner_user_id=self._owner_user_id,
                ).apply_target_balance(
                    account_id=str(account.id),
                    target_balance=str(target_balance),
                    currency=account.currency,
                    expected_current_balance=str(current_balance),
                    idempotency_key=reconciliation_idempotency_key,
                    notes="Credit-card statement payment reconciliation",
                    trigger_source="credit_card_statement_payment",
                    session=session,
                )

            await session.flush()
            response = self._statement_payment_response(
                statement,
                result["transaction"],
                currency=account.currency,
            )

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
        stmt = stmt.with_for_update()
        return (await session.execute(stmt)).scalars().first()

    @staticmethod
    async def _load_idempotent_payment_transaction(
        session,
        *,
        statement_id,
        ledger_id,
        idempotency_key: str,
    ) -> tuple[CurrentTransactionModel, Decimal] | None:
        row = (
            await session.execute(
                select(
                    CurrentTransactionModel,
                    CreditCardStatementPaymentModel.amount,
                )
                .join(
                    CreditCardStatementPaymentModel,
                    CreditCardStatementPaymentModel.transaction_id
                    == CurrentTransactionModel.id,
                )
                .where(
                    CreditCardStatementPaymentModel.statement_id == statement_id,
                    CurrentTransactionModel.ledger_id == ledger_id,
                    CurrentTransactionModel.idempotency_key == idempotency_key,
                )
            )
        ).first()
        if row is None:
            return None
        return row[0], row[1]

    @staticmethod
    def _validate_idempotent_payment_replay(
        transaction: CurrentTransactionModel,
        *,
        payment_amount: Decimal,
        funding_account_id,
        card_account_id,
        card_currency: str,
        funding_currency: str,
        funding_amount: Decimal | None,
        mode: PaymentMode,
        custom_amount: Decimal | None,
        payment_date: date | None,
    ) -> None:
        if (
            transaction.account_id != funding_account_id
            or transaction.counter_account_id != card_account_id
        ):
            raise ValueError("idempotency_key was already used for another payment")
        if payment_date is not None and transaction.date != payment_date:
            raise ValueError(
                "idempotency_key was already used with another payment date"
            )
        if (
            mode == "custom"
            and custom_amount is not None
            and (
                CreditCardPaymentService._money(
                    custom_amount,
                    currency=card_currency,
                    validate=True,
                )
                != CreditCardPaymentService._money(
                    payment_amount,
                    currency=card_currency,
                )
            )
        ):
            raise ValueError(
                "idempotency_key was already used with another payment amount"
            )
        requested_funding_amount = CreditCardPaymentService._resolve_funding_amount(
            payment_amount=payment_amount,
            card_currency=card_currency,
            funding_amount=funding_amount,
            funding_currency=funding_currency,
        )
        if requested_funding_amount != CreditCardPaymentService._money(
            transaction.amount,
            currency=funding_currency,
        ):
            raise ValueError(
                "idempotency_key was already used with another funding amount"
            )

    @staticmethod
    def _payment_external_ref(*, statement_id, idempotency_key: str) -> str:
        digest = hashlib.sha256(idempotency_key.encode("utf-8")).hexdigest()
        return f"credit-card-payment:{statement_id}:{digest}"

    @staticmethod
    def _existing_transaction_payload(
        transaction: CurrentTransactionModel,
    ) -> dict[str, Any]:
        return {
            "id": str(transaction.id),
            "type": transaction.type,
            "source_account_id": str(transaction.account_id),
            "destination_account_id": (
                str(transaction.counter_account_id)
                if transaction.counter_account_id is not None
                else None
            ),
            "amount": float(transaction.amount),
            "currency": transaction.currency,
            "date": transaction.date.isoformat(),
            "description": transaction.description,
            "external_ref": transaction.external_ref,
        }

    @staticmethod
    async def _sum_paid_amount(
        session,
        statement_id,
        *,
        currency: str,
    ) -> Decimal:
        total = await session.scalar(
            select(
                func.coalesce(func.sum(CreditCardStatementPaymentModel.amount), 0)
            ).where(CreditCardStatementPaymentModel.statement_id == statement_id)
        )
        return CreditCardPaymentService._money(total or 0, currency=currency)

    @staticmethod
    def _money(
        value: Decimal | float | int | str,
        *,
        currency: str,
        validate: bool = False,
    ) -> Decimal:
        amount = Decimal(str(value))
        if validate:
            return validate_currency_amount_precision(amount, currency)
        return quantize_currency_amount(amount, currency)

    @staticmethod
    def _resolve_funding_amount(
        *,
        payment_amount: Decimal | float | int | str,
        card_currency: str,
        funding_amount: Decimal | float | int | str | None,
        funding_currency: str,
    ) -> Decimal:
        card_amount = CreditCardPaymentService._money(
            payment_amount,
            currency=card_currency,
            validate=True,
        )
        if card_currency.upper() == funding_currency.upper():
            if funding_amount is None:
                return CreditCardPaymentService._money(
                    card_amount,
                    currency=funding_currency,
                )
            source_amount = CreditCardPaymentService._money(
                funding_amount,
                currency=funding_currency,
                validate=True,
            )
            if source_amount != card_amount:
                raise ValueError(
                    "funding_amount must equal the payment amount for "
                    "same-currency payments"
                )
            return source_amount
        if funding_amount is None:
            raise ValueError("funding_amount is required for a cross-currency payment")
        return CreditCardPaymentService._money(
            funding_amount,
            currency=funding_currency,
            validate=True,
        )

    @staticmethod
    def _effective_paid_baseline(
        *,
        draft_paid: Decimal | float | int | str | None,
        explicit_paid: Decimal | float | int | str | None,
        currency: str,
    ) -> Decimal:
        return max(
            CreditCardPaymentService._money(draft_paid or 0, currency=currency),
            CreditCardPaymentService._money(explicit_paid or 0, currency=currency),
        )

    @staticmethod
    def _reconcile_target_balance(
        *,
        current_balance: Decimal,
        original_statement_balance: Decimal,
        paid_amount: Decimal,
        currency: str,
    ) -> Decimal:
        delta = CreditCardPaymentService._money(
            paid_amount,
            currency=currency,
        ) - CreditCardPaymentService._money(
            original_statement_balance,
            currency=currency,
        )
        return (
            CreditCardPaymentService._money(current_balance, currency=currency) - delta
        )

    @staticmethod
    def _protect_reconciled_statement(
        statement: CreditCardStatementModel,
        *,
        paid_amount: Decimal,
        currency: str,
    ) -> None:
        statement.statement_balance = CreditCardPaymentService._money(
            paid_amount,
            currency=currency,
        )
        statement.is_confirmed = True
        statement.source = "reconciled"

    @staticmethod
    def _status_for_paid_amount(
        *,
        paid_amount: Decimal,
        statement_balance: Decimal,
        is_open: bool = False,
    ) -> str:
        if is_open:
            return "open"
        if paid_amount <= Decimal("0.00"):
            return "closed"
        if paid_amount >= statement_balance:
            return "paid"
        return "partially_paid"

    @staticmethod
    def _statement_is_open(
        statement: CreditCardStatementModel,
        as_of: date,
    ) -> bool:
        return statement.closing_date > as_of and (
            statement.manual_close_date is None or statement.manual_close_date > as_of
        )

    @staticmethod
    def _statement_payment_response(
        statement: CreditCardStatementModel,
        transaction: dict[str, Any],
        *,
        as_of: date | None = None,
        currency: str,
    ) -> dict[str, Any]:
        today = as_of or ledger_business_date()
        statement_payload = CreditCardStatementRepository()._statement_to_dict(
            statement,
            is_open=CreditCardPaymentService._statement_is_open(statement, today),
            as_of=today,
            currency=currency,
        )
        return {
            "statement": statement_payload,
            "transaction": transaction,
        }
