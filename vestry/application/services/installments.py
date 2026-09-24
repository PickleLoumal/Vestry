"""Canonical installment lifecycle.

Every entry point—REST, conversation proposals, onboarding, CSV import, and
administrative import—must normalize user intent into ``InstallmentCommand``.
The ledger repository persists that command; it does not define a second
financial contract.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from enum import StrEnum
from typing import Any

from vestry.application.services.installment_policy import (
    InstallmentAmountBasis,
    InstallmentFeeBasis,
    ValidatedInstallmentContract,
    build_installment_schedule,
    normalize_frequency,
    normalize_installment_terms,
    scheduled_due_date,
    validate_installment_tenor,
)
from vestry.ledger.currencies import normalize_currency_code, quantize_currency_amount
from vestry.ledger.repositories.installment import LedgerInstallmentRepository
from vestry.market.tools import MarketDataProvider


class InstallmentOrigin(StrEnum):
    MANUAL = "manual"
    CONVERSATION = "conversation"
    STATEMENT_CONVERSION = "statement_conversion"
    ONBOARDING = "onboarding"
    CSV_IMPORT = "csv_import"
    LEGACY_IMPORT = "legacy_import"


@dataclass(frozen=True)
class InstallmentConversionContext:
    statement_amount: Decimal
    statement_period_start: date | None = None
    statement_period_end: date | None = None
    statement_note: str | None = None

    @classmethod
    def from_mapping(
        cls,
        payload: dict[str, Any] | None,
        *,
        currency: str,
    ) -> InstallmentConversionContext | None:
        if not payload:
            return None
        raw_amount = payload.get("statement_amount")
        if raw_amount is None:
            raise ValueError("statement_amount is required for statement conversion")
        period_start = _optional_date(payload.get("statement_period_start"))
        period_end = _optional_date(payload.get("statement_period_end"))
        if (
            period_start is not None
            and period_end is not None
            and period_end < period_start
        ):
            raise ValueError(
                "statement_period_end must be on or after statement_period_start"
            )
        amount = quantize_currency_amount(Decimal(str(raw_amount)), currency)
        if amount <= 0:
            raise ValueError("statement_amount must be positive")
        return cls(
            statement_amount=amount,
            statement_period_start=period_start,
            statement_period_end=period_end,
            statement_note=_optional_text(payload.get("statement_note")),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "statement_amount": float(self.statement_amount),
            "statement_period_start": (
                self.statement_period_start.isoformat()
                if self.statement_period_start is not None
                else None
            ),
            "statement_period_end": (
                self.statement_period_end.isoformat()
                if self.statement_period_end is not None
                else None
            ),
            "statement_note": self.statement_note,
        }


@dataclass(frozen=True)
class InstallmentCommand:
    name: str
    amount_basis: InstallmentAmountBasis
    amount: Decimal
    fee_basis: InstallmentFeeBasis
    fee_amount: Decimal | None
    contract: ValidatedInstallmentContract
    currency: str
    frequency: str
    installments_total: int
    installments_paid: int
    start_date: date
    next_due_date: date
    first_payment_date: date | None
    account_id: str
    category_id: str | None
    source_transaction_id: str | None
    tags: tuple[str, ...]
    origin: InstallmentOrigin
    conversion_context: InstallmentConversionContext | None
    origin_metadata: dict[str, Any]
    auto_post: bool
    exclude_from_budget: bool
    exclude_from_ei: bool
    notes: str | None
    idempotency_key: str
    create_adjustment_transaction: bool

    @classmethod
    def from_mapping(cls, payload: dict[str, Any]) -> InstallmentCommand:
        name = str(payload.get("name") or "").strip()
        if not name:
            raise ValueError("name is required")
        currency = normalize_currency_code(str(payload.get("currency") or ""))
        installments_total = validate_installment_tenor(
            int(payload["installments_total"])
        )
        amount_basis = InstallmentAmountBasis(str(payload["amount_basis"]))
        fee_basis = InstallmentFeeBasis(str(payload.get("fee_basis") or "none"))
        amount = quantize_currency_amount(Decimal(str(payload["amount"])), currency)
        fee_amount = (
            quantize_currency_amount(
                Decimal(str(payload["fee_amount"])),
                currency,
            )
            if payload.get("fee_amount") is not None
            else None
        )
        contract = normalize_installment_terms(
            amount_basis=amount_basis,
            amount=amount,
            fee_basis=fee_basis,
            fee_amount=fee_amount,
            installments_total=installments_total,
            currency=currency,
            regular_payment_amount=(
                Decimal(str(payload["regular_payment_amount"]))
                if payload.get("regular_payment_amount") is not None
                else None
            ),
        )
        frequency = normalize_frequency(str(payload.get("frequency") or ""))
        installments_paid = int(payload.get("installments_paid") or 0)
        if not 0 <= installments_paid < installments_total:
            raise ValueError(
                "installments_paid must be between 0 and installments_total - 1"
            )
        start_date = _required_date(payload.get("start_date"), field_name="start_date")
        expected_next_due_date = scheduled_due_date(
            anchor_date=start_date,
            frequency=frequency,
            payment_number=installments_paid + 1,
        )
        supplied_next_due_date = _optional_date(payload.get("next_due_date"))
        if (
            supplied_next_due_date is not None
            and supplied_next_due_date != expected_next_due_date
        ):
            raise ValueError(
                "next_due_date must match the immutable installment schedule"
            )
        first_payment_date = _optional_date(payload.get("first_payment_date"))
        if first_payment_date is not None and installments_paid != 0:
            raise ValueError(
                "first_payment_date cannot be combined with pre-existing progress"
            )

        conversion_context = InstallmentConversionContext.from_mapping(
            payload.get("conversion_context"),
            currency=currency,
        )
        raw_origin = payload.get("origin")
        if raw_origin is None:
            raw_origin = (
                InstallmentOrigin.STATEMENT_CONVERSION.value
                if conversion_context is not None
                else InstallmentOrigin.MANUAL.value
            )
        origin = InstallmentOrigin(str(raw_origin))
        if (
            origin is InstallmentOrigin.STATEMENT_CONVERSION
            and conversion_context is None
        ):
            raise ValueError(
                "conversion_context is required for statement_conversion origin"
            )
        if conversion_context is not None:
            if origin is not InstallmentOrigin.STATEMENT_CONVERSION:
                raise ValueError(
                    "conversion_context requires statement_conversion origin"
                )
            if conversion_context.statement_amount != contract.original_amount:
                raise ValueError(
                    "statement_amount must equal the normalized installment principal"
                )

        account_id = str(payload.get("account_id") or "").strip()
        if not account_id:
            raise ValueError("account_id is required")
        idempotency_key = str(payload.get("idempotency_key") or "").strip()
        if not 8 <= len(idempotency_key) <= 255:
            raise ValueError("idempotency_key must contain 8 to 255 characters")
        return cls(
            name=name,
            amount_basis=amount_basis,
            amount=amount,
            fee_basis=fee_basis,
            fee_amount=fee_amount,
            contract=contract,
            currency=currency,
            frequency=frequency,
            installments_total=installments_total,
            installments_paid=installments_paid,
            start_date=start_date,
            next_due_date=expected_next_due_date,
            first_payment_date=first_payment_date,
            account_id=account_id,
            category_id=_optional_text(payload.get("category_id")),
            source_transaction_id=_optional_text(payload.get("source_transaction_id")),
            tags=tuple(
                str(item).strip()
                for item in payload.get("tags") or []
                if str(item).strip()
            ),
            origin=origin,
            conversion_context=conversion_context,
            origin_metadata=dict(payload.get("origin_metadata") or {}),
            auto_post=bool(payload.get("auto_post", False)),
            exclude_from_budget=bool(payload.get("exclude_from_budget", False)),
            exclude_from_ei=bool(payload.get("exclude_from_ei", False)),
            notes=_optional_text(payload.get("notes")),
            idempotency_key=idempotency_key,
            create_adjustment_transaction=bool(
                payload.get("create_adjustment_transaction", True)
            ),
        )


def build_installment_preview(command: InstallmentCommand) -> dict[str, Any]:
    schedule = build_installment_schedule(
        contract=command.contract,
        installments_total=command.installments_total,
        currency=command.currency,
        first_due_date=command.start_date,
        frequency=command.frequency,
    )
    paid_after_create = command.installments_paid + (
        1 if command.first_payment_date is not None else 0
    )
    next_due_date = (
        scheduled_due_date(
            anchor_date=command.start_date,
            frequency=command.frequency,
            payment_number=paid_after_create + 1,
        )
        if paid_after_create < command.installments_total
        else None
    )
    return {
        "summary": {
            "name": command.name,
            "currency": command.currency,
            "amount_basis": command.amount_basis.value,
            "amount": float(command.amount),
            "fee_basis": command.fee_basis.value,
            "fee_amount": (
                float(command.fee_amount) if command.fee_amount is not None else None
            ),
            "repayment_total": float(command.contract.total_amount),
            "principal_total": float(command.contract.original_amount),
            "fee_total": float(command.contract.fee_total),
            "fee_per_period": float(command.contract.fee_per_period),
            "regular_payment_amount": float(command.contract.installment_amount),
            "final_payment_amount": float(schedule[-1].total),
            "installments_total": command.installments_total,
            "installments_paid": command.installments_paid,
            "frequency": command.frequency,
            "start_date": command.start_date.isoformat(),
            "next_due_date": (
                next_due_date.isoformat() if next_due_date is not None else None
            ),
            "first_payment_date": (
                command.first_payment_date.isoformat()
                if command.first_payment_date is not None
                else None
            ),
            "account_id": command.account_id,
            "category_id": command.category_id,
            "source_transaction_id": command.source_transaction_id,
            "origin": command.origin.value,
            "conversion_context": (
                command.conversion_context.to_dict()
                if command.conversion_context is not None
                else None
            ),
            "auto_post": command.auto_post,
            "exclude_from_budget": command.exclude_from_budget,
            "exclude_from_ei": command.exclude_from_ei,
            "notes": command.notes,
        },
        "schedule": [
            {
                "sequence": entry.sequence,
                "due_date": entry.due_date.isoformat(),
                "total": float(entry.total),
                "principal": float(entry.principal),
                "fee": float(entry.fee),
                "currency": command.currency,
                "progress": (
                    "historical_reported"
                    if entry.sequence <= command.installments_paid
                    else "record_on_create"
                    if entry.sequence == 1 and command.first_payment_date is not None
                    else "scheduled"
                ),
            }
            for entry in schedule
        ],
    }


class InstallmentLifecycle:
    """One application interface for installment preview, creation, and posting."""

    def __init__(
        self,
        *,
        market_data_provider: MarketDataProvider,
        repository: LedgerInstallmentRepository | None = None,
    ) -> None:
        self._repository = repository or LedgerInstallmentRepository(
            market_data_provider=market_data_provider
        )

    async def preview(self, command: InstallmentCommand) -> dict[str, Any]:
        return build_installment_preview(command)

    async def list(self, *, active_only: bool = False) -> list[dict[str, Any]]:
        return await self._repository.list(active_only=active_only)

    async def create(self, command: InstallmentCommand) -> dict[str, Any]:
        return await self._repository.create(
            name=command.name,
            contract=command.contract,
            amount_basis=command.amount_basis.value,
            input_amount=command.amount,
            fee_basis=command.fee_basis.value,
            fee_amount=command.fee_amount,
            currency=command.currency,
            frequency=command.frequency,
            installments_total=command.installments_total,
            installments_paid=command.installments_paid,
            start_date=command.start_date,
            next_due_date=command.next_due_date,
            account_id=command.account_id,
            category_id=command.category_id,
            source_transaction_id=command.source_transaction_id,
            tags=list(command.tags),
            auto_post=command.auto_post,
            exclude_from_budget=command.exclude_from_budget,
            exclude_from_ei=command.exclude_from_ei,
            notes=command.notes,
            idempotency_key=command.idempotency_key,
            origin=command.origin.value,
            origin_metadata={
                **command.origin_metadata,
                **(
                    {"conversion_context": command.conversion_context.to_dict()}
                    if command.conversion_context is not None
                    else {}
                ),
            },
            progress_basis=(
                "historical_reported"
                if command.installments_paid > 0
                else "posted_transactions"
            ),
            first_payment_date=command.first_payment_date,
            first_payment_idempotency_key=(
                f"{command.idempotency_key}:payment:1"
                if command.first_payment_date is not None
                else None
            ),
            create_adjustment_transaction=command.create_adjustment_transaction,
        )

    async def preview_delete(self, installment_id: str) -> dict[str, Any] | None:
        return await self._repository.preview_delete(installment_id)

    async def delete(
        self,
        installment_id: str,
        *,
        expected_snapshot: str,
        delete_generated_transactions: bool = False,
    ) -> dict[str, Any] | None:
        return await self._repository.delete(
            installment_id,
            expected_snapshot=expected_snapshot,
            delete_generated_transactions=delete_generated_transactions,
        )

    async def update(
        self,
        installment_id: str,
        **changes: Any,
    ) -> dict[str, Any] | None:
        return await self._repository.update(installment_id, **changes)

    async def pay(
        self,
        installment_id: str,
        *,
        expected_payment_number: int,
        idempotency_key: str,
        payment_date: date | None = None,
    ) -> dict[str, Any] | None:
        return await self._repository.pay(
            installment_id,
            expected_payment_number=expected_payment_number,
            idempotency_key=idempotency_key,
            payment_date=payment_date,
        )


def _required_date(value: Any, *, field_name: str) -> date:
    parsed = _optional_date(value)
    if parsed is None:
        raise ValueError(f"{field_name} is required")
    return parsed


def _optional_date(value: Any) -> date | None:
    if value is None or value == "":
        return None
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value))


def _optional_text(value: Any) -> str | None:
    if value is None:
        return None
    normalized = str(value).strip()
    return normalized or None
