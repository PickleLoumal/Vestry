"""Application service for paying persisted credit-card statements."""

from __future__ import annotations

import hashlib
import json
from datetime import date
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.orm import selectinload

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
from vestry.ledger.services.account_balance import compute_account_balances
from vestry.ledger.services.account_balance_view import compute_account_balance_views
from vestry.ledger.services.account_write_lock import lock_ledger_accounts_for_write
from vestry.ledger.services.credit_card_statements import (
    resolve_payment_amount,
)
from vestry.market.tools import MarketDataProvider

PaymentMode = Literal["minimum", "full", "custom"]


class CreditCardPaymentActionCommand(BaseModel):
    """Durable exact command frozen by proposal approval contract v6."""

    model_config = ConfigDict(strict=True, extra="forbid")

    action_contract_ref: Literal["propose_credit_card_payment@6"]
    account_id: str
    statement_id: str
    mode: PaymentMode
    custom_amount: str | None
    funding_account_id: str
    funding_amount: str | None
    card_currency: str
    funding_currency: str
    funding_balance: str
    payment_date: str
    approved_payment_amount: str
    expected_snapshot_fingerprint: str
    payment_options_scope: dict[str, object]
    idempotency_key: str


class CreditCardPaymentSnapshotConflictError(ValueError):
    """The statement changed after the user approved a payment revision."""


def is_credit_card_statement_assistant_visible(row: dict[str, Any]) -> bool:
    """User-handled bills and fully excluded forecasts are outside Chat's scope."""
    return not row["manually_closed"] and (
        row["cycle_state"] != "open" or Decimal(str(row["planned_payment_amount"])) > 0
    )


def current_issued_statement_id(rows: list[dict[str, Any]], as_of: date) -> str | None:
    """Choose the current issued bill before filtering handled/paid statements.

    Never fall back to an older bill when the current one is handled or paid.
    Passing the due date alone does not advance the statement month.
    """
    issued = [row for row in rows if row["closing_date"] <= as_of.isoformat()]
    current = max(issued, key=lambda row: row["closing_date"], default=None)
    return str(current["id"]) if current is not None else None


def is_credit_card_statement_payment_eligible(
    row: dict[str, Any], *, current_statement_id: str | None
) -> bool:
    """Only the current issued positive obligation is an agent payment choice."""

    return (
        current_statement_id is not None
        and str(row.get("id")) == current_statement_id
        and row.get("cycle_state") == "naturally_closed"
        and row.get("obligation_state") in {"unpaid", "partially_paid"}
        and is_credit_card_statement_assistant_visible(row)
        and row.get("reminder_state") != "suppressed"
        and Decimal(str(row.get("remaining_due") or 0)) > 0
    )


async def read_credit_card_assistant_state(
    repository: CreditCardStatementRepository, account_id: str, *, as_of: date
) -> dict[str, Any]:
    """Canonical statement visibility and payment state for all assistant reads."""
    all_rows = await repository.list_statements(account_id, as_of=as_of)
    current_id = current_issued_statement_id(all_rows, as_of)
    rows = [row for row in all_rows if is_credit_card_statement_assistant_visible(row)]
    # Read visibility and obligation status are not payment-entry eligibility.
    # Retain historical debt and forecast information for analysis/reminders.
    obligations = [
        row
        for row in rows
        if Decimal(str(row.get("remaining_due") or 0)) > 0
        and row.get("reminder_state") != "suppressed"
    ]
    status = (
        "payment_required"
        if any(row["cycle_state"] != "open" for row in obligations)
        else "forecast_only"
        if obligations
        else "no_payment_required"
    )
    return {
        "statements": rows,
        "statement_payment_status": status,
        "current_statement_id": current_id,
    }


def credit_card_payment_snapshot_fingerprint(
    *,
    account_id: str,
    statement_id: str,
    closing_date: date | str,
    due_date: date | str,
    currency: str,
    statement_balance: Decimal,
    minimum_payment_due: Decimal,
    paid_amount: Decimal,
    cash_paid_amount: Decimal,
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
        "paid_amount": money(paid_amount),
        "cash_paid_amount": money(cash_paid_amount),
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

    async def preview_payment(
        self,
        *,
        account_id: str,
        statement_id: str,
        mode: PaymentMode,
        funding_account_id: str,
        custom_amount: Decimal | None = None,
        funding_amount: Decimal | None = None,
    ) -> dict[str, str]:
        """Resolve the exact cash transfer and remaining obligation on the server.

        Submission revalidates this snapshot under the account write lock.
        Neither preview nor payment changes the recorded statement amount.
        """
        async with session_scope() as session:
            with ledger_unit_of_work_scope(session):
                rows = await CreditCardStatementRepository(
                    owner_user_id=self._owner_user_id
                ).list_statements(account_id)
            row = next((row for row in rows if row["id"] == statement_id), None)
            if row is None:
                raise ValueError("Statement not found")
            statement = await self._load_statement(session, account_id, statement_id)
            account = statement.account
            funding = await session.scalar(
                select(AccountModel).where(
                    AccountModel.id == self._coerce_uuid(funding_account_id),
                    AccountModel.ledger_id == account.ledger_id,
                    AccountModel.type == "asset",
                    AccountModel.is_system.is_(False),
                    AccountModel.archived_at.is_(None),
                )
            )
            if funding is None:
                raise ValueError("Funding account not found")
            if row["remaining_due"] <= 0 and mode != "custom":
                raise ValueError("Statement is already fully paid")
            amount = resolve_payment_amount(
                mode=mode,
                custom_amount=custom_amount,
                minimum_due=row["minimum_payment_due"],
                statement_balance=row["statement_balance"],
                paid_amount=row["paid_amount"],
                minimum_paid_amount=row["cash_paid_amount"],
                currency=account.currency,
            )
            if amount <= 0:
                raise ValueError("Payment amount must be greater than zero")
            debit = self._resolve_funding_amount(
                payment_amount=amount,
                card_currency=account.currency,
                funding_amount=funding_amount,
                funding_currency=funding.currency,
            )
            remainder = row["remaining_due"] - amount
            card_balances = await compute_account_balances(
                session=session,
                ledger_id=account.ledger_id,
                accounts=[account],
                as_of=ledger_business_date(),
            )
            card_credit = max(card_balances[account.id] + amount, Decimal(0))
            return {
                "payment_amount": format(
                    self._money(amount, currency=account.currency), "f"
                ),
                "funding_amount": format(
                    self._money(debit, currency=funding.currency), "f"
                ),
                "remaining_due": format(
                    self._money(
                        max(remainder, Decimal("0")), currency=account.currency
                    ),
                    "f",
                ),
                "card_credit": format(
                    self._money(card_credit, currency=account.currency),
                    "f",
                ),
                "snapshot_fingerprint": credit_card_payment_snapshot_fingerprint(
                    account_id=account_id,
                    statement_id=statement_id,
                    closing_date=date.fromisoformat(row["closing_date"]),
                    due_date=date.fromisoformat(row["due_date"]),
                    currency=account.currency,
                    statement_balance=row["statement_balance"],
                    minimum_payment_due=row["minimum_payment_due"],
                    paid_amount=row["paid_amount"],
                    cash_paid_amount=row["cash_paid_amount"],
                    remaining_due=row["remaining_due"],
                ),
            }

    async def pay_statement(
        self,
        *,
        account_id: str,
        statement_id: str,
        mode: PaymentMode,
        custom_amount: Decimal | None = None,
        funding_account_id: str | None = None,
        funding_amount: Decimal | None = None,
        payment_date: date | None = None,
        idempotency_key: str | None = None,
        approved_payment_amount: Decimal | None = None,
        expected_snapshot_fingerprint: str | None = None,
        expected_card_currency: str | None = None,
        expected_funding_currency: str | None = None,
        expected_funding_balance: Decimal | None = None,
        expected_options_scope: dict[str, object] | None = None,
    ) -> dict[str, Any]:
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
                payment_date=payment_date,
                approved_payment_amount=approved_payment_amount,
                expected_snapshot_fingerprint=expected_snapshot_fingerprint,
                expected_card_currency=expected_card_currency,
                expected_funding_currency=expected_funding_currency,
                expected_funding_balance=expected_funding_balance,
                expected_options_scope=expected_options_scope,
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
                captured_fingerprint = str(captured_scope.pop("scope_fingerprint", ""))
                if (
                    scope_fingerprint(captured_scope) != captured_fingerprint
                    or str(captured_scope.get("ledger_id")) != str(account.ledger_id)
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
                        fx_rate_resolver=LedgerFxService(
                            ledger_id=str(account.ledger_id),
                            market_data_provider=self._market_data_provider,
                        ),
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
                    with ledger_unit_of_work_scope(session):
                        refreshed = await CreditCardStatementRepository(
                            owner_user_id=self._owner_user_id,
                        ).list_statements(account_id)
                    return {
                        "statement": next(
                            row for row in refreshed if row["id"] == statement_id
                        ),
                        "transaction": self._existing_transaction_payload(
                            existing_transaction
                        ),
                    }
            # Use the canonical settlement projection, rebuilt under the same
            # account lock as the transfer. No second payment accumulator.
            with ledger_unit_of_work_scope(session):
                rows = await CreditCardStatementRepository(
                    owner_user_id=self._owner_user_id
                ).list_statements(account_id)
            row = next(row for row in rows if row["id"] == statement_id)
            if (
                expected_options_scope is not None
                and not is_credit_card_statement_payment_eligible(
                    row,
                    current_statement_id=current_issued_statement_id(
                        rows, business_date
                    ),
                )
            ):
                raise CreditCardPaymentSnapshotConflictError(
                    "Statement is no longer available for a Chat payment; "
                    "refresh its status first"
                )
            existing_paid_amount = self._money(
                row["paid_amount"], currency=account.currency
            )
            original_statement_balance = self._money(
                row["statement_balance"],
                currency=account.currency,
            )
            remaining_due = row["remaining_due"]
            # Recording an actual transfer is independent of our debt estimate.
            # A settled statement has no automatic payment amount, but a user
            # may still record a positive custom payment that really occurred.
            if remaining_due <= Decimal("0.00") and mode != "custom":
                raise ValueError("Statement is already fully paid")

            amount = resolve_payment_amount(
                mode=mode,
                custom_amount=custom_amount,
                minimum_due=row["minimum_payment_due"],
                statement_balance=row["statement_balance"],
                paid_amount=existing_paid_amount,
                minimum_paid_amount=row["cash_paid_amount"],
                currency=account.currency,
            )
            if amount <= Decimal("0.00"):
                if mode == "minimum":
                    raise ValueError("Minimum payment is already satisfied")
                raise ValueError("Payment amount must be greater than zero")

            current_snapshot_fingerprint = credit_card_payment_snapshot_fingerprint(
                account_id=str(account.id),
                statement_id=str(statement.id),
                closing_date=date.fromisoformat(row["closing_date"]),
                due_date=date.fromisoformat(row["due_date"]),
                currency=account.currency,
                statement_balance=original_statement_balance,
                minimum_payment_due=self._money(
                    row["minimum_payment_due"],
                    currency=account.currency,
                ),
                paid_amount=existing_paid_amount,
                remaining_due=remaining_due,
                cash_paid_amount=row["cash_paid_amount"],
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

            transactions = LedgerTransactionModule(
                ledger_id=str(account.ledger_id),
                market_data_provider=self._market_data_provider,
            )
            description = f"Payment for {account.name} statement {row['closing_date']}"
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

            with ledger_unit_of_work_scope(session):
                refreshed = await CreditCardStatementRepository(
                    owner_user_id=self._owner_user_id,
                ).list_statements(account_id)
            statement_payload = next(
                row for row in refreshed if row["id"] == statement_id
            )
            return {
                "statement": statement_payload,
                "transaction": result["transaction"],
            }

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
            "amount": format(transaction.amount, "f"),
            "currency": transaction.currency,
            "date": transaction.date.isoformat(),
            "description": transaction.description,
            "external_ref": transaction.external_ref,
        }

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
