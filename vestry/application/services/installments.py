"""
Application service for installment settlement flows.
"""

from __future__ import annotations

import calendar
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

from vestry.application.services.installment_policy import (
    derive_fee_inputs,
    normalize_frequency,
    resolve_fee_amount_for_payment,
    validate_installment_tenor,
)
from vestry.application.services.reconciliation import (
    ensure_installment_adjustment_contra_account,
)
from vestry.application.services.recurring_journal import (
    build_installment_adjustment_payload,
    build_installment_charge_payload,
)
from vestry.application.services.transaction_write import TransactionWriteService
from vestry.ledger.db import session_scope
from vestry.ledger.models import (
    AccountModel,
    CategoryModel,
    InstallmentConfirmationModel,
    InstallmentModel,
)
from vestry.ledger.repositories.base import LedgerRepositoryBase
from vestry.ledger.repositories.fx import LedgerFxService


@dataclass(frozen=True)
class InstallmentTimelineEntry:
    sequence: int
    due_date: date
    amount: Decimal
    currency: str
    recorded_at_settle: bool = False


@dataclass(frozen=True)
class InstallmentSettlementPreview:
    summary: dict[str, Any]
    timeline: list[InstallmentTimelineEntry]
    record_first_payment: bool
    installments_paid_after_settle: int
    next_due_date: date | None


@dataclass(frozen=True)
class InstallmentConversionContext:
    statement_amount: Decimal | None
    statement_period_start: date | None
    statement_period_end: date | None
    statement_note: str | None

    @classmethod
    def from_mapping(
        cls,
        payload: dict[str, Any] | None,
        *,
        repo: LedgerRepositoryBase,
    ) -> "InstallmentConversionContext | None":
        if not payload:
            return None
        return cls(
            statement_amount=(
                repo._to_decimal(payload["statement_amount"])
                if payload.get("statement_amount") is not None
                else None
            ),
            statement_period_start=(
                repo._to_date(payload["statement_period_start"])
                if payload.get("statement_period_start") is not None
                else None
            ),
            statement_period_end=(
                repo._to_date(payload["statement_period_end"])
                if payload.get("statement_period_end") is not None
                else None
            ),
            statement_note=str(payload["statement_note"]).strip()
            if payload.get("statement_note") is not None
            else None,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "statement_amount": float(self.statement_amount) if self.statement_amount is not None else None,
            "statement_period_start": (
                self.statement_period_start.isoformat() if self.statement_period_start is not None else None
            ),
            "statement_period_end": (
                self.statement_period_end.isoformat() if self.statement_period_end is not None else None
            ),
            "statement_note": self.statement_note,
        }


@dataclass(frozen=True)
class InstallmentSettlementCommand:
    name: str
    total_amount: Decimal
    original_amount: Decimal | None
    currency: str
    frequency: str
    installments_total: int
    installment_amount: Decimal
    fee_total: Decimal | None
    fee_per_period: Decimal | None
    settle_date: date
    first_due_date: date
    first_payment_date: date | None
    account_id: str
    category_id: str | None
    source_transaction_id: str | None
    conversion_context: InstallmentConversionContext | None
    auto_post: bool
    exclude_from_budget: bool
    exclude_from_ei: bool
    notes: str | None

    @classmethod
    def from_mapping(cls, payload: dict[str, Any]) -> InstallmentSettlementCommand:
        repo = LedgerRepositoryBase()
        installments_total = validate_installment_tenor(int(payload["installments_total"]))
        fee_total, fee_per_period = derive_fee_inputs(
            installments_total=installments_total,
            fee_total=(
                repo._to_decimal(payload["fee_total"])
                if payload.get("fee_total") is not None
                else None
            ),
            fee_per_period=(
                repo._to_decimal(payload["fee_per_period"])
                if payload.get("fee_per_period") is not None
                else None
            ),
        )
        return cls(
            name=str(payload["name"]).strip(),
            total_amount=repo._to_decimal(payload["total_amount"]),
            original_amount=(
                repo._to_decimal(payload["original_amount"])
                if payload.get("original_amount") is not None
                else None
            ),
            currency=str(payload.get("currency") or "HKD").strip().upper(),
            frequency=normalize_frequency(payload.get("frequency")),
            installments_total=installments_total,
            installment_amount=repo._to_decimal(payload["installment_amount"]),
            fee_total=fee_total,
            fee_per_period=fee_per_period,
            settle_date=repo._to_date(payload.get("settle_date")),
            first_due_date=repo._to_date(payload.get("first_due_date")),
            first_payment_date=(
                repo._to_date(payload["first_payment_date"])
                if payload.get("first_payment_date") is not None
                else None
            ),
            account_id=str(payload["account_id"]),
            category_id=payload.get("category_id"),
            source_transaction_id=payload.get("source_transaction_id"),
            conversion_context=InstallmentConversionContext.from_mapping(
                payload.get("conversion_context"),
                repo=repo,
            ),
            auto_post=bool(payload.get("auto_post", False)),
            exclude_from_budget=bool(payload.get("exclude_from_budget", False)),
            exclude_from_ei=bool(payload.get("exclude_from_ei", False)),
            notes=payload.get("notes"),
        )


def add_months(current: date, months: int) -> date:
    month_index = current.month - 1 + months
    year = current.year + month_index // 12
    month = month_index % 12 + 1
    day = min(current.day, calendar.monthrange(year, month)[1])
    return date(year, month, day)


def advance_due_date(current: date, frequency: str) -> date:
    normalized = normalize_frequency(frequency)
    if normalized == "weekly":
        return date.fromordinal(current.toordinal() + 7)
    if normalized == "yearly":
        return add_months(current, 12)
    return add_months(current, 1)


def build_preview(
    *,
    settle_date: date,
    first_due_date: date,
    first_payment_date: date | None,
    frequency: str,
    installments_total: int,
    installment_amount: Decimal,
    name: str = "",
    currency: str = "HKD",
    total_amount: Decimal | None = None,
    account_id: str = "",
    category_id: str | None = None,
    fee_total: Decimal | None = None,
    fee_per_period: Decimal | None = None,
    conversion_context: InstallmentConversionContext | None = None,
    auto_post: bool = False,
    exclude_from_budget: bool = False,
    exclude_from_ei: bool = False,
    notes: str | None = None,
) -> InstallmentSettlementPreview:
    validate_installment_tenor(installments_total)
    if installment_amount <= 0:
        raise ValueError("installment_amount must be positive")

    normalized_frequency = normalize_frequency(frequency)
    record_first_payment = settle_date >= first_due_date
    if record_first_payment and first_payment_date is None:
        raise ValueError("first_payment_date is required when first payment is recorded")

    installments_paid_after_settle = 1 if record_first_payment else 0
    if installments_paid_after_settle >= installments_total:
        next_due_date = None
    elif record_first_payment:
        next_due_date = advance_due_date(first_due_date, normalized_frequency)
    else:
        next_due_date = first_due_date

    timeline: list[InstallmentTimelineEntry] = []
    due_date = first_due_date
    for sequence in range(1, installments_total + 1):
        timeline.append(
            InstallmentTimelineEntry(
                sequence=sequence,
                due_date=due_date,
                amount=installment_amount,
                currency=(currency or "HKD").strip().upper(),
                recorded_at_settle=record_first_payment and sequence == 1,
            )
        )
        if sequence < installments_total:
            due_date = advance_due_date(due_date, normalized_frequency)

    summary = {
        "name": name,
        "account_id": account_id,
        "category_id": category_id,
        "currency": (currency or "HKD").strip().upper(),
        "total_amount": float(total_amount if total_amount is not None else installment_amount * installments_total),
        "installments_total": installments_total,
        "installment_amount": float(installment_amount),
        "fee_total": float(fee_total or Decimal("0")),
        "fee_per_period": float(fee_per_period or Decimal("0")),
        "frequency": normalized_frequency,
        "settle_date": settle_date.isoformat(),
        "first_due_date": first_due_date.isoformat(),
        "first_payment_date": first_payment_date.isoformat() if first_payment_date else None,
        "record_first_payment": record_first_payment,
        "next_due_date": next_due_date.isoformat() if next_due_date else None,
        "conversion_context": conversion_context.to_dict() if conversion_context is not None else None,
        "auto_post": auto_post,
        "exclude_from_budget": exclude_from_budget,
        "exclude_from_ei": exclude_from_ei,
        "notes": notes,
    }
    return InstallmentSettlementPreview(
        summary=summary,
        timeline=timeline,
        record_first_payment=record_first_payment,
        installments_paid_after_settle=installments_paid_after_settle,
        next_due_date=next_due_date,
    )


class InstallmentSettlementService(LedgerRepositoryBase):
    """Preview and settle installment setups in one place."""

    async def preview(self, request: InstallmentSettlementCommand) -> dict[str, Any]:
        preview = build_preview(
            settle_date=request.settle_date,
            first_due_date=request.first_due_date,
            first_payment_date=request.first_payment_date,
            frequency=request.frequency,
            installments_total=request.installments_total,
            installment_amount=request.installment_amount,
            name=request.name,
            currency=request.currency,
            total_amount=request.total_amount,
            account_id=request.account_id,
            category_id=request.category_id,
            fee_total=request.fee_total,
            fee_per_period=request.fee_per_period,
            conversion_context=request.conversion_context,
            auto_post=request.auto_post,
            exclude_from_budget=request.exclude_from_budget,
            exclude_from_ei=request.exclude_from_ei,
            notes=request.notes,
        )
        return self._preview_to_dict(preview)

    async def settle(self, request: InstallmentSettlementCommand) -> dict[str, Any]:
        preview = build_preview(
            settle_date=request.settle_date,
            first_due_date=request.first_due_date,
            first_payment_date=request.first_payment_date,
            frequency=request.frequency,
            installments_total=request.installments_total,
            installment_amount=request.installment_amount,
            name=request.name,
            currency=request.currency,
            total_amount=request.total_amount,
            account_id=request.account_id,
            category_id=request.category_id,
            fee_total=request.fee_total,
            fee_per_period=request.fee_per_period,
            conversion_context=request.conversion_context,
            auto_post=request.auto_post,
            exclude_from_budget=request.exclude_from_budget,
            exclude_from_ei=request.exclude_from_ei,
            notes=request.notes,
        )

        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            fx_service = LedgerFxService(str(ledger_id))
            write_service = TransactionWriteService(str(ledger_id))
            installment = InstallmentModel(
                ledger_id=ledger_id,
                name=request.name,
                total_amount=request.total_amount,
                original_amount=request.original_amount,
                currency=request.currency,
                frequency=request.frequency,
                installments_total=request.installments_total,
                installments_paid=preview.installments_paid_after_settle,
                installment_amount=request.installment_amount,
                fee_total=request.fee_total or Decimal("0"),
                fee_per_period=request.fee_per_period or Decimal("0"),
                start_date=request.first_due_date,
                next_due_date=preview.next_due_date,
                account_id=self._coerce_uuid(request.account_id),
                category_id=self._coerce_uuid(request.category_id),
                source_transaction_id=self._coerce_uuid(request.source_transaction_id),
                status=(
                    "completed"
                    if preview.installments_paid_after_settle >= request.installments_total
                    else "active"
                ),
                auto_post=request.auto_post,
                exclude_from_budget=request.exclude_from_budget,
                exclude_from_ei=request.exclude_from_ei,
                notes=request.notes,
            )
            session.add(installment)
            await session.flush()

            account = await session.get(AccountModel, installment.account_id)
            adjustment_transaction = None
            if request.conversion_context is not None and account is not None:
                contra_account = await ensure_installment_adjustment_contra_account(
                    session,
                    user_account=account,
                )
                adjustment_payload = build_installment_adjustment_payload(
                    installment_id=self._uuid_str(installment.id) or "",
                    name=installment.name,
                    total_amount=installment.total_amount,
                    currency=installment.currency,
                    card_account_id=self._uuid_str(account.id) or request.account_id,
                    contra_account_id=self._uuid_str(contra_account.id) or "",
                    posted_date=request.settle_date,
                )
                result = await write_service.create_transaction(
                    adjustment_payload,
                    session=session,
                    ledger_id=ledger_id,
                )
                adjustment_transaction = {
                    "id": result["transaction"]["id"],
                    "journal_entry_id": result["transaction"].get("journal_entry_id"),
                }

            first_payment_transaction = None
            if preview.record_first_payment and request.first_payment_date is not None:
                if account is not None:
                    settled_amount = None
                    executed_fx_rate = None
                    if installment.currency.upper() != account.currency.upper():
                        executed_fx_rate = await fx_service.get_rate(
                            installment.currency,
                            account.currency,
                            as_of=request.first_payment_date,
                            session=session,
                            ledger_id=ledger_id,
                        )
                        settled_amount = await fx_service.convert_amount(
                            installment.installment_amount,
                            installment.currency,
                            account.currency,
                            as_of=request.first_payment_date,
                            session=session,
                            ledger_id=ledger_id,
                        )

                    fee_amount = resolve_fee_amount_for_payment(
                        installments_total=installment.installments_total,
                        payment_number=1,
                        fee_total=installment.fee_total,
                        fee_per_period=installment.fee_per_period,
                    )
                    payload = build_installment_charge_payload(
                        installment_id=self._uuid_str(installment.id) or "",
                        name=installment.name,
                        payment_number=1,
                        installments_total=installment.installments_total,
                        installment_amount=installment.installment_amount,
                        contract_currency=installment.currency,
                        settlement_account_id=request.account_id,
                        settlement_currency=account.currency,
                        posted_date=request.first_payment_date,
                        category_id=self._uuid_str(installment.category_id),
                        settled_amount=settled_amount,
                        executed_fx_rate=executed_fx_rate,
                        fx_fee_amount=fee_amount if fee_amount else None,
                        fx_fee_currency=account.currency if fee_amount else None,
                        fx_rate_source="fx_rates" if executed_fx_rate is not None else None,
                        tags=[],
                        exclude_from_budget=installment.exclude_from_budget,
                        exclude_from_ei=installment.exclude_from_ei,
                    )
                    result = await write_service.create_transaction(
                        payload,
                        session=session,
                        ledger_id=ledger_id,
                    )
                    first_payment_transaction = {
                        "id": result["transaction"]["id"],
                        "journal_entry_id": result["transaction"].get("journal_entry_id"),
                    }

            confirmation_payload = {
                "summary": preview.summary,
                "timeline": [self._timeline_entry_to_dict(item) for item in preview.timeline],
            }
            confirmation = InstallmentConfirmationModel(
                ledger_id=ledger_id,
                installment_id=installment.id,
                snapshot=confirmation_payload,
            )
            session.add(confirmation)
            await session.flush()

            installment_payload = self._installment_to_dict(installment)
            if first_payment_transaction is not None:
                installment_payload["transaction_id"] = first_payment_transaction["id"]
                installment_payload["payment_date"] = request.first_payment_date.isoformat()

            return {
                "installment": installment_payload,
                "record_first_payment": preview.record_first_payment,
                "adjustment_transaction_id": adjustment_transaction["id"]
                if adjustment_transaction is not None
                else None,
                "first_payment_transaction_id": first_payment_transaction["id"]
                if first_payment_transaction is not None
                else None,
                "confirmation": {
                    "id": self._uuid_str(confirmation.id),
                    "installment_id": self._uuid_str(confirmation.installment_id),
                    "snapshot": confirmation.snapshot,
                    "created_at": confirmation.created_at.isoformat()
                    if confirmation.created_at
                    else None,
                },
            }

    def _preview_to_dict(self, preview: InstallmentSettlementPreview) -> dict[str, Any]:
        return {
            "summary": preview.summary,
            "timeline": [self._timeline_entry_to_dict(item) for item in preview.timeline],
            "record_first_payment": preview.record_first_payment,
            "installments_paid_after_settle": preview.installments_paid_after_settle,
            "next_due_date": preview.next_due_date.isoformat() if preview.next_due_date else None,
        }

    def _timeline_entry_to_dict(self, entry: InstallmentTimelineEntry) -> dict[str, Any]:
        return {
            "sequence": entry.sequence,
            "due_date": entry.due_date.isoformat(),
            "amount": float(entry.amount),
            "currency": entry.currency,
            "recorded_at_settle": entry.recorded_at_settle,
        }

    def _installment_to_dict(self, row: InstallmentModel) -> dict[str, Any]:
        return {
            "id": self._uuid_str(row.id),
            "name": row.name,
            "total_amount": float(row.total_amount),
            "original_amount": float(row.original_amount) if row.original_amount is not None else None,
            "currency": row.currency,
            "frequency": row.frequency,
            "installments_total": row.installments_total,
            "installments_paid": row.installments_paid,
            "installment_amount": float(row.installment_amount),
            "fee_total": float(row.fee_total) if row.fee_total else 0.0,
            "fee_per_period": float(row.fee_per_period) if row.fee_per_period else 0.0,
            "start_date": row.start_date.isoformat(),
            "next_due_date": row.next_due_date.isoformat() if row.next_due_date else None,
            "account_id": self._uuid_str(row.account_id),
            "category_id": self._uuid_str(row.category_id),
            "source_transaction_id": self._uuid_str(row.source_transaction_id),
            "status": row.status,
            "auto_post": row.auto_post,
            "exclude_from_budget": row.exclude_from_budget,
            "exclude_from_ei": row.exclude_from_ei,
            "notes": row.notes,
        }
