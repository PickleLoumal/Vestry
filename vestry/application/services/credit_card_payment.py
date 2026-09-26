"""Application service for paying persisted credit-card statements."""

from __future__ import annotations

from vestry.market.tools import MarketDataProvider

import contextlib
import hashlib
import json
from datetime import date
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from vestry.application.services.reconciliation import AccountReconciliationService
from vestry.application.services.transaction_write import LedgerTransactionModule
from vestry.attribution.scope import scope_fingerprint
from vestry.ledger.business_date import ledger_business_date
from vestry.ledger.currencies import (
    quantize_currency_amount,
    validate_currency_amount_precision,
)
from vestry.ledger.db import ledger_unit_of_work_scope, session_scope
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
from vestry.ledger.repositories.fx import LedgerFxService
from vestry.ledger.services.account_balance_view import compute_account_balance_views
from vestry.ledger.services.account_write_lock import lock_ledger_accounts_for_write
from vestry.ledger.services.credit_card_statements import (
    classify_payment,
    remaining_statement_due,
    resolve_payment_amount,
)

PaymentMode = Literal["minimum", "full", "custom"]
OverUnderDecision = Literal["carry", "overpay", "reconcile"]


class CreditCardPaymentActionCommand(BaseModel):
    """Durable exact command frozen by proposal approval contract v3."""

    model_config = ConfigDict(strict=True, extra="forbid")

    action_contract_ref: Literal["propose_credit_card_payment@3"]
    account_id: str
    statement_id: str
    mode: PaymentMode
    custom_amount: str | None
    funding_account_id: str
    funding_amount: str | None
    card_currency: str
    funding_currency: str
    funding_balance: str
    over_under_decision: OverUnderDecision | None
    payment_date: str
    approved_payment_amount: str
    expected_snapshot_fingerprint: str
    payment_options_scope: dict[str, object]
    idempotency_key: str


class CreditCardPaymentSnapshotConflictError(ValueError):
    """The statement changed after the user approved a payment revision."""


def is_credit_card_statement_payment_eligible(row: dict[str, Any]) -> bool:
    """Project payability from the statement lifecycle and FIFO obligation state.

    Open cycles are payable too: a mid-cycle payment against the accruing
    forecast is the same funding-account-to-card transfer the account detail
    page performs, so chat shares one eligibility rule with the REST path.
    Only settled statements (no positive FIFO settlement remainder) drop out.
    """

    return (
        row.get("cycle_state") in {"open", "naturally_closed", "manually_closed"}
        and row.get("obligation_state") in {"forecast", "unpaid", "partially_paid"}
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

    def __init__(
        self,
        ledger_id: str | None = None,
        *,
        market_data_provider: MarketDataProvider,
        owner_user_id: str | None = None,
    ) -> None:
        super().__init__(ledger_id=ledger_id, owner_user_id=owner_user_id)
        self._market_data_provider = market_data_provider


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
        approved_payment_amount: Decimal | None = None,
        expected_snapshot_fingerprint: str | None = None,
        expected_card_currency: str | None = None,
        expected_funding_currency: str | None = None,
        expected_funding_balance: Decimal | None = None,
        expected_options_scope: dict[str, object] | None = None,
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
            funding_id = funding_account_id or (
                str(account.credit_card_profile.default_funding_account_id)
                if account.credit_card_profile
                and account.credit_card_profile.default_funding_account_id
                else None
            )
            if funding_id is None:
                raise ValueError("funding_account_id is required")
            funding_uuid = self._coerce_uuid(funding_id)
            request_payload, request_fingerprint = self._payment_request_identity(
                account_id=account.id,
                statement_id=statement.id,
                mode=mode,
                custom_amount=custom_amount,
                funding_account_id=funding_uuid,
                funding_amount=funding_amount,
                decision=decision,
                payment_date=payment_date,
                approved_payment_amount=approved_payment_amount,
                expected_snapshot_fingerprint=expected_snapshot_fingerprint,
                expected_card_currency=expected_card_currency,
                expected_funding_currency=expected_funding_currency,
                expected_funding_balance=expected_funding_balance,
                expected_options_scope=expected_options_scope,
            )
            normalized_idempotency_key = (idempotency_key or "").strip() or None
            if normalized_idempotency_key is not None:
                existing_payment = await self._load_idempotent_payment_transaction(
                    session,
                    statement_id=statement.id,
                    ledger_id=account.ledger_id,
                    idempotency_key=normalized_idempotency_key,
                )
                if existing_payment is not None:
                    existing_transaction, existing_payment_row = existing_payment
                    if existing_payment_row.request_fingerprint != request_fingerprint:
                        raise ValueError(
                            "idempotency_key was already used with a different payload"
                        )
                    return self._statement_payment_response(
                        statement,
                        self._existing_transaction_payload(existing_transaction),
                        currency=account.currency,
                    )
            funding_stmt = (
                select(AccountModel)
                .join(LedgerModel, LedgerModel.id == AccountModel.ledger_id)
                .where(
                    AccountModel.id == funding_uuid,
                    AccountModel.ledger_id == account.ledger_id,
                    AccountModel.is_system.is_(False),
                    AccountModel.type == "asset",
                    AccountModel.archived_at.is_(None),
                )
            )
            if self._owner_user_id:
                funding_stmt = funding_stmt.where(
                    LedgerModel.owner_user_id == self._owner_user_id
                )
            funding = (await session.execute(funding_stmt)).scalars().first()
            if funding is None:
                raise ValueError("Funding account not found")
            locked_accounts = await lock_ledger_accounts_for_write(
                session,
                ledger_id=account.ledger_id,
                account_ids=[account.id, funding.id],
            )
            account = locked_accounts[account.id]
            funding = locked_accounts[funding.id]
            if (
                account.archived_at is not None
                or account.is_system
                or account.type != "credit_card"
            ):
                raise CreditCardPaymentSnapshotConflictError(
                    "Credit-card account is no longer payment-eligible"
                )
            if (
                funding.archived_at is not None
                or funding.is_system
                or funding.type != "asset"
            ):
                raise CreditCardPaymentSnapshotConflictError(
                    "Funding account is no longer payment-eligible"
                )
            if expected_card_currency is not None and (
                account.currency.upper() != expected_card_currency.upper()
            ):
                raise CreditCardPaymentSnapshotConflictError(
                    "Credit-card currency changed after approval"
                )
            if expected_funding_currency is not None and (
                funding.currency.upper() != expected_funding_currency.upper()
            ):
                raise CreditCardPaymentSnapshotConflictError(
                    "Funding account currency changed after approval"
                )
            if expected_options_scope is not None:
                captured_scope = dict(expected_options_scope)
                captured_fingerprint = str(
                    captured_scope.pop("scope_fingerprint", "")
                )
                if (
                    scope_fingerprint(captured_scope) != captured_fingerprint
                    or str(captured_scope.get("ledger_id"))
                    != str(account.ledger_id)
                    or str(captured_scope.get("account_id")) != str(account.id)
                ):
                    raise CreditCardPaymentSnapshotConflictError(
                        "Payment-options scope changed after approval"
                    )
            if expected_funding_balance is not None:
                funding_view = (
                    await compute_account_balance_views(
                        session=session,
                        accounts=[funding],
                        fx_rate_resolver=LedgerFxService(ledger_id=str(account.ledger_id), market_data_provider=self._market_data_provider),
                    )
                )[funding.id]
                expected_balance = self._money(
                    expected_funding_balance,
                    currency=funding.currency,
                )
                if funding_view.current_balance != expected_balance:
                    raise CreditCardPaymentSnapshotConflictError(
                        "Funding account balance changed after approval"
                    )

            existing_paid_amount = await self._attributed_paid_amount(
                session,
                statement,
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

            transactions = LedgerTransactionModule(ledger_id=str(account.ledger_id), market_data_provider=self._market_data_provider)
            description = (
                f"Payment for {account.name} statement "
                f"{statement.closing_date.isoformat()}"
            )
            effective_payment_date = payment_date or business_date
            payment_payload: dict[str, Any] = {
                "type": "transfer",
                "source_account_id": str(funding.id),
                "destination_account_id": str(account.id),
                "amount": format(source_amount, "f"),
                "currency": funding.currency,
                "date": effective_payment_date.isoformat(),
                "transaction_date": effective_payment_date.isoformat(),
                "description": description,
                "exclude_from_budget": True,
                "exclude_from_ei": True,
                "tags": [],
                "source_type": "credit_card_payment",
                "source_id": str(statement.id),
                "payment_action_fingerprint": request_fingerprint,
                "payment_mode": mode,
                "payment_decision": decision,
            }
            if funding.currency.upper() != account.currency.upper():
                payment_payload.update(
                    {
                        "original_amount": format(source_amount, "f"),
                        "original_currency": funding.currency,
                        "settled_amount": format(amount, "f"),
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
                    request_fingerprint=request_fingerprint,
                    request_payload=request_payload,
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
            if self._statement_owns_cash_payment(
                statement,
                effective_payment_date,
            ):
                statement.cash_paid_amount = self._money(
                    Decimal(statement.cash_paid_amount) + amount,
                    currency=account.currency,
                )
            if decision == "reconcile":
                correction_difference = self._money(
                    original_statement_balance - paid_amount,
                    currency=account.currency,
                )
                reconciliation_idempotency_key = (
                    f"credit-card-statement:{statement.id}:payment:{tx_id}"
                )
                await AccountReconciliationService(
                    market_data_provider=self._market_data_provider,
                    ledger_id=str(account.ledger_id),
                    owner_user_id=self._owner_user_id,
                ).apply_balance_correction(
                    account_id=str(account.id),
                    difference_amount=str(correction_difference),
                    currency=account.currency,
                    idempotency_key=reconciliation_idempotency_key,
                    notes="Credit-card statement payment reconciliation",
                    trigger_source="credit_card_statement_payment",
                    transaction_date=effective_payment_date,
                    session=session,
                )
                if self._statement_is_open(statement, business_date):
                    # The journal owns the correction. Rebuild through the same
                    # projection used on refresh, in this payment's transaction;
                    # the open cycle remains mutable as new activity arrives.
                    with ledger_unit_of_work_scope(session):
                        await CreditCardStatementRepository(
                            owner_user_id=self._owner_user_id,
                        ).list_statements(account_id)
                elif correction_difference:
                    # An already-issued statement retains its corrected snapshot.
                    statement.statement_balance = paid_amount
                    statement.minimum_payment_due = min(
                        statement.minimum_payment_due, paid_amount,
                    )
                    statement.balance_correction_amount += correction_difference
                    statement.is_confirmed = True
                    statement.source = "reconciled"

            statement.status = self._status_for_paid_amount(
                paid_amount=statement.paid_amount,
                statement_balance=statement.statement_balance,
                is_open=self._statement_is_open(statement, business_date),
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
    ) -> tuple[CurrentTransactionModel, CreditCardStatementPaymentModel] | None:
        row = (
            await session.execute(
                select(
                    CurrentTransactionModel,
                    CreditCardStatementPaymentModel,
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
    def _payment_request_identity(
        *,
        account_id,
        statement_id,
        mode: PaymentMode,
        custom_amount: Decimal | None,
        funding_account_id,
        funding_amount: Decimal | None,
        decision: OverUnderDecision | None,
        payment_date: date | None,
        approved_payment_amount: Decimal | None,
        expected_snapshot_fingerprint: str | None,
        expected_card_currency: str | None,
        expected_funding_currency: str | None,
        expected_funding_balance: Decimal | None,
        expected_options_scope: dict[str, object] | None,
    ) -> tuple[dict[str, object], str]:
        def money(value: Decimal | None) -> str | None:
            return None if value is None else format(Decimal(value), "f")
        payload: dict[str, object] = {
            "contract_version": "4",
            "account_id": str(account_id),
            "statement_id": str(statement_id),
            "mode": mode,
            "custom_amount": money(custom_amount),
            "funding_account_id": str(funding_account_id),
            "funding_amount": money(funding_amount),
            "decision": decision,
            "payment_date": payment_date.isoformat() if payment_date else None,
            "approved_payment_amount": money(approved_payment_amount),
            "expected_snapshot_fingerprint": expected_snapshot_fingerprint,
            "expected_card_currency": expected_card_currency,
            "expected_funding_currency": expected_funding_currency,
            "expected_funding_balance": money(expected_funding_balance),
            "expected_options_scope": expected_options_scope,
        }
        encoded = json.dumps(
            payload,
            allow_nan=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode()
        return payload, hashlib.sha256(encoded).hexdigest()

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
    async def _attributed_paid_amount(
        session,
        statement: CreditCardStatementModel,
        *,
        currency: str,
    ) -> Decimal:
        rows = (
            await session.execute(
                select(
                    CreditCardStatementPaymentModel.amount,
                    CurrentTransactionModel.date,
                )
                .join(
                    CurrentTransactionModel,
                    CurrentTransactionModel.id
                    == CreditCardStatementPaymentModel.transaction_id,
                )
                .where(
                    CreditCardStatementPaymentModel.statement_id == statement.id
                )
            )
        ).all()
        explicit_total = sum((Decimal(row.amount) for row in rows), Decimal("0"))
        date_owned_explicit = sum(
            (
                Decimal(row.amount)
                for row in rows
                if CreditCardPaymentService._statement_owns_cash_payment(
                    statement,
                    row.date,
                )
            ),
            Decimal("0"),
        )
        return CreditCardPaymentService._money(
            Decimal(statement.cash_paid_amount)
            + explicit_total
            - date_owned_explicit,
            currency=currency,
        )

    @staticmethod
    def _statement_owns_cash_payment(
        statement: CreditCardStatementModel,
        payment_date: date,
    ) -> bool:
        return statement.cycle_start_date <= payment_date <= statement.due_date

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
