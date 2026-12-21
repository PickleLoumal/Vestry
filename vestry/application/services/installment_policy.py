"""
Shared installment policy helpers for tenor, frequency, and fee allocation.
"""

from __future__ import annotations

import calendar
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_DOWN, Decimal
from enum import Enum

from vestry.ledger.currencies import currency_quantum, quantize_currency_amount

INSTALLMENT_TENOR_PRESETS: tuple[int, ...] = (3, 6, 12, 24)
ALLOWED_INSTALLMENT_FREQUENCIES = frozenset({"weekly", "monthly", "yearly"})
_ZERO = Decimal("0")


class InstallmentAmountBasis(str, Enum):
    """Meaning of the user-supplied installment amount."""

    REPAYMENT_TOTAL = "repayment_total"
    REPAYMENT_PER_PERIOD = "repayment_per_period"
    PRINCIPAL_TOTAL = "principal_total"
    PRINCIPAL_PER_PERIOD = "principal_per_period"


class InstallmentFeeBasis(str, Enum):
    """Meaning of the one authoritative fee amount."""

    NONE = "none"
    TOTAL = "total"
    PER_PERIOD = "per_period"


@dataclass(frozen=True)
class ValidatedInstallmentContract:
    """Normalized monetary terms for an immutable installment contract."""

    total_amount: Decimal
    original_amount: Decimal
    installment_amount: Decimal
    fee_total: Decimal
    fee_per_period: Decimal


@dataclass(frozen=True)
class InstallmentPaymentAllocation:
    total: Decimal
    principal: Decimal
    fee: Decimal


@dataclass(frozen=True)
class InstallmentScheduleEntry:
    sequence: int
    due_date: date
    total: Decimal
    principal: Decimal
    fee: Decimal


def installment_posting_reference(
    installment_id: str, payment_number: int, *, fee: bool = False
) -> str:
    provider = "installment_fee" if fee else "installment"
    return f"{provider}:{installment_id}:{payment_number}"


def installment_occurrence_key(
    installment_id: str, payment_number: int, due_date: date, *, fee: bool = False
) -> str:
    """Identity uses the contractual due date, even when paid early or late."""
    root = f"installment:{installment_id}:{payment_number}:{due_date.isoformat()}"
    return f"{root}:fee" if fee else root


def persisted_installment_schedule(row: dict) -> list[dict]:
    """Canonical schedule projection for both legacy uniform and amended plans.

    Money is serialized as decimal strings in snapshots to avoid float drift.
    A snapshot retains the original identity and date of already billed periods.
    """
    snapshot = row.get("schedule_snapshot")
    if snapshot is not None:
        if len(snapshot) != row["installments_total"] or [
            entry["sequence"] for entry in snapshot
        ] != list(range(1, row["installments_total"] + 1)):
            raise ValueError("Invalid installment schedule sequence")
        total = sum((Decimal(entry["total"]) for entry in snapshot), Decimal(0))
        if total != Decimal(str(row.get("repayment_total", row.get("total_amount")))):
            raise ValueError("Installment schedule does not match the contract total")
        for entry in snapshot:
            if (
                Decimal(entry["total"]) <= 0
                or Decimal(entry["principal"]) < 0
                or Decimal(entry["fee"]) < 0
                or Decimal(entry["total"])
                != Decimal(entry["principal"]) + Decimal(entry["fee"])
            ):
                raise ValueError("Invalid installment schedule allocation")
        if sum((Decimal(entry["fee"]) for entry in snapshot), Decimal(0)) != Decimal(
            str(row.get("fee_total") or 0)
        ):
            raise ValueError("Installment schedule does not match the contract fees")
        return [dict(entry) for entry in snapshot]
    entries = []
    currency = row["currency"]
    for number in range(1, row["installments_total"] + 1):
        allocation = resolve_installment_payment(
            total_amount=row.get("repayment_total", row.get("total_amount")),
            regular_amount=row.get(
                "regular_payment_amount", row.get("installment_amount")
            ),
            installments_total=row["installments_total"],
            payment_number=number,
            fee_total=Decimal(str(row["fee_total"]))
            if row.get("fee_total") is not None
            else None,
            fee_per_period=Decimal(str(row["fee_per_period"]))
            if row.get("fee_per_period") is not None
            else None,
            currency=currency,
        )
        anchor = row["start_date"]
        if isinstance(anchor, str):
            anchor = date.fromisoformat(anchor)
        entries.append(
            {
                "sequence": number,
                "due_date": scheduled_due_date(
                    anchor_date=anchor,
                    frequency=row["frequency"],
                    payment_number=number,
                ).isoformat(),
                "total": str(allocation.total),
                "principal": str(allocation.principal),
                "fee": str(allocation.fee),
                "currency": currency,
                "account_id": str(row["account_id"]),
                "category_id": str(row["category_id"])
                if row.get("category_id")
                else None,
                "tags": row.get("tags") or [],
            }
        )
    return entries


def amend_installment_schedule(
    *,
    previous: list[dict],
    paid: int,
    contract: ValidatedInstallmentContract,
    installments_total: int,
    first_due_date: date,
    frequency: str,
    currency: str,
    account_id: str,
    category_id: str | None,
    tags: list[str],
) -> list[dict]:
    """Freeze billed periods and distribute only remaining principal and fee."""
    validate_installment_tenor(installments_total)
    if paid < 0 or paid >= installments_total:
        raise ValueError("The revised plan must retain at least one unpaid period")
    frozen = [dict(entry) for entry in previous[:paid]]
    principal = contract.original_amount - sum(
        (Decimal(entry["principal"]) for entry in frozen), Decimal(0)
    )
    fee = contract.fee_total - sum(
        (Decimal(entry["fee"]) for entry in frozen), Decimal(0)
    )
    if principal <= 0 or fee < 0:
        raise ValueError(
            "Revised principal must exceed billed principal and fees cannot be "
            "less than billed fees"
        )
    count = installments_total - paid
    regular_principal = (principal / count).quantize(
        currency_quantum(currency), rounding=ROUND_DOWN
    )
    regular_fee = (fee / count).quantize(
        currency_quantum(currency), rounding=ROUND_DOWN
    )
    if regular_principal + regular_fee <= 0:
        raise ValueError("The remaining amount is too small for the remaining periods")
    future = []
    for offset in range(count):
        number = paid + offset + 1
        due = scheduled_due_date(
            anchor_date=first_due_date, frequency=frequency, payment_number=number
        )
        if frozen and due.isoformat() <= frozen[-1]["due_date"]:
            raise ValueError("Future due dates must follow the last billed period")
        final = offset == count - 1
        period_principal = (
            principal - regular_principal * offset if final else regular_principal
        )
        period_fee = fee - regular_fee * offset if final else regular_fee
        future.append(
            {
                "sequence": number,
                "due_date": due.isoformat(),
                "total": str(period_principal + period_fee),
                "principal": str(period_principal),
                "fee": str(period_fee),
                "currency": currency,
                "account_id": account_id,
                "category_id": category_id,
                "tags": tags,
            }
        )
    return frozen + future


def _decimal(value: Decimal | float | int | str) -> Decimal:
    return Decimal(str(value))


def quantize_money(
    value: Decimal | float | int | str,
    *,
    currency: str,
) -> Decimal:
    return quantize_currency_amount(_decimal(value), currency)


def _quantize_non_negative_money(
    value: Decimal | float | int | str,
    *,
    field_name: str,
    currency: str,
) -> Decimal:
    decimal_value = _decimal(value)
    if decimal_value < _ZERO:
        raise ValueError(f"{field_name} must be non-negative")
    return quantize_currency_amount(decimal_value, currency)


def normalize_frequency(frequency: str | None) -> str:
    normalized = (frequency or "").strip().lower()
    if normalized in ALLOWED_INSTALLMENT_FREQUENCIES:
        return normalized
    allowed = ", ".join(sorted(ALLOWED_INSTALLMENT_FREQUENCIES))
    raise ValueError(f"frequency must be one of: {allowed}")


def validate_installment_tenor(installments_total: int) -> int:
    tenor = int(installments_total)
    if tenor not in INSTALLMENT_TENOR_PRESETS:
        allowed = ", ".join(str(item) for item in INSTALLMENT_TENOR_PRESETS)
        raise ValueError(f"installments_total must be one of: {allowed}")
    return tenor


def derive_fee_inputs(
    *,
    installments_total: int,
    fee_total: Decimal | None,
    fee_per_period: Decimal | None,
    currency: str,
) -> tuple[Decimal, Decimal]:
    validate_installment_tenor(installments_total)
    if fee_total is not None and fee_per_period is not None:
        total = _quantize_non_negative_money(
            fee_total,
            field_name="fee_total",
            currency=currency,
        )
        per_period = _quantize_non_negative_money(
            fee_per_period,
            field_name="fee_per_period",
            currency=currency,
        )
        implied_total = quantize_money(
            per_period * Decimal(installments_total),
            currency=currency,
        )
        if abs(implied_total - total) > currency_quantum(currency):
            raise ValueError(
                "fee_total and fee_per_period differ by more than "
                f"{currency_quantum(currency)}"
            )
        return (total, per_period)

    if fee_total is None and fee_per_period is None:
        return (_ZERO, _ZERO)

    if fee_total is not None:
        total = _quantize_non_negative_money(
            fee_total,
            field_name="fee_total",
            currency=currency,
        )
        per_period = (total / Decimal(installments_total)).quantize(
            currency_quantum(currency),
            rounding=ROUND_DOWN,
        )
        return (total, per_period)

    per_period = _quantize_non_negative_money(
        fee_per_period or _ZERO,
        field_name="fee_per_period",
        currency=currency,
    )
    total = quantize_money(
        per_period * Decimal(installments_total),
        currency=currency,
    )
    return (total, per_period)


def normalize_installment_terms(
    *,
    amount_basis: InstallmentAmountBasis | str,
    amount: Decimal | float | int | str,
    installments_total: int,
    currency: str,
    fee_basis: InstallmentFeeBasis | str,
    fee_amount: Decimal | float | int | str | None = None,
    regular_payment_amount: Decimal | float | int | str | None = None,
) -> ValidatedInstallmentContract:
    """Derive one canonical cash contract from an explicitly labelled amount.

    ``repayment_total`` means the supplied amount already includes every fee.
    ``principal_total`` means the supplied amount excludes fees.
    ``principal_per_period`` means the supplied amount is principal for one
    ordinary period. The final period absorbs any currency-rounding remainder.
    """

    try:
        basis = InstallmentAmountBasis(amount_basis)
    except ValueError as exc:
        allowed = ", ".join(item.value for item in InstallmentAmountBasis)
        raise ValueError(f"amount_basis must be one of: {allowed}") from exc

    tenor = validate_installment_tenor(installments_total)
    normalized_amount = quantize_money(amount, currency=currency)
    if normalized_amount <= _ZERO:
        raise ValueError("amount must be positive")

    try:
        normalized_fee_basis = InstallmentFeeBasis(fee_basis)
    except ValueError as exc:
        allowed = ", ".join(item.value for item in InstallmentFeeBasis)
        raise ValueError(f"fee_basis must be one of: {allowed}") from exc

    if normalized_fee_basis is InstallmentFeeBasis.NONE:
        if fee_amount is not None and _decimal(fee_amount) != _ZERO:
            raise ValueError("fee_amount must be omitted when fee_basis is none")
        normalized_fee_total = _ZERO
        normalized_fee_per_period = _ZERO
    else:
        if fee_amount is None:
            raise ValueError("fee_amount is required when the installment has a fee")
        normalized_fee_amount = _quantize_non_negative_money(
            fee_amount,
            field_name="fee_amount",
            currency=currency,
        )
        if normalized_fee_basis is InstallmentFeeBasis.PER_PERIOD:
            normalized_fee_per_period = normalized_fee_amount
            normalized_fee_total = quantize_money(
                normalized_fee_per_period * Decimal(tenor),
                currency=currency,
            )
        else:
            normalized_fee_total = normalized_fee_amount
            normalized_fee_per_period = (
                normalized_fee_total / Decimal(tenor)
            ).quantize(
                currency_quantum(currency),
                rounding=ROUND_DOWN,
            )

    if basis is InstallmentAmountBasis.REPAYMENT_TOTAL:
        repayment_total = normalized_amount
        if normalized_fee_total >= repayment_total:
            raise ValueError("fee_total must be less than repayment_total")
        principal_total = quantize_money(
            repayment_total - normalized_fee_total,
            currency=currency,
        )
        computed_regular_payment = quantize_money(
            repayment_total / Decimal(tenor),
            currency=currency,
        )
    elif basis is InstallmentAmountBasis.REPAYMENT_PER_PERIOD:
        computed_regular_payment = normalized_amount
        repayment_total = quantize_money(
            computed_regular_payment * Decimal(tenor),
            currency=currency,
        )
        if normalized_fee_total >= repayment_total:
            raise ValueError("fee_total must be less than repayment_total")
        principal_total = quantize_money(
            repayment_total - normalized_fee_total,
            currency=currency,
        )
    elif basis is InstallmentAmountBasis.PRINCIPAL_TOTAL:
        principal_total = normalized_amount
        repayment_total = quantize_money(
            principal_total + normalized_fee_total,
            currency=currency,
        )
        computed_regular_payment = quantize_money(
            repayment_total / Decimal(tenor),
            currency=currency,
        )
    else:
        principal_per_period = normalized_amount
        principal_total = quantize_money(
            principal_per_period * Decimal(tenor),
            currency=currency,
        )
        repayment_total = quantize_money(
            principal_total + normalized_fee_total,
            currency=currency,
        )
        computed_regular_payment = quantize_money(
            principal_per_period + normalized_fee_per_period,
            currency=currency,
        )

    if regular_payment_amount is not None:
        asserted_regular_payment = quantize_money(
            regular_payment_amount,
            currency=currency,
        )
        if asserted_regular_payment != computed_regular_payment:
            raise ValueError(
                "regular_payment_amount conflicts with the normalized contract"
            )

    return validate_installment_contract(
        installments_total=tenor,
        total_amount=repayment_total,
        original_amount=principal_total,
        installment_amount=computed_regular_payment,
        fee_total=normalized_fee_total,
        fee_per_period=(
            normalized_fee_per_period
            if normalized_fee_basis is InstallmentFeeBasis.PER_PERIOD
            else None
        ),
        currency=currency,
    )


def validate_installment_contract(
    *,
    installments_total: int,
    total_amount: Decimal | float | int | str,
    original_amount: Decimal | float | int | str | None,
    installment_amount: Decimal | float | int | str,
    fee_total: Decimal | None,
    fee_per_period: Decimal | None,
    currency: str,
) -> ValidatedInstallmentContract:
    """Validate the cash contract instead of accepting unrelated amount fields.

    ``total_amount`` is the contractual cash repayment (principal plus fees),
    while ``installment_amount`` is the ordinary period amount. Only the final
    period may differ, and only to absorb currency rounding.
    """

    tenor = validate_installment_tenor(installments_total)
    total = quantize_money(total_amount, currency=currency)
    per_period = quantize_money(installment_amount, currency=currency)
    if total <= _ZERO:
        raise ValueError("total_amount must be positive")
    if per_period <= _ZERO:
        raise ValueError("installment_amount must be positive")

    normalized_fee_total, normalized_fee_per_period = derive_fee_inputs(
        installments_total=tenor,
        fee_total=fee_total,
        fee_per_period=fee_per_period,
        currency=currency,
    )
    if original_amount is not None:
        principal = quantize_money(original_amount, currency=currency)
        if principal <= _ZERO:
            raise ValueError("original_amount must be positive")
        if total != quantize_money(
            principal + normalized_fee_total,
            currency=currency,
        ):
            raise ValueError("total_amount must equal original_amount plus fee_total")
    else:
        if normalized_fee_total >= total:
            raise ValueError("fee_total must be less than total_amount")
        principal = quantize_money(
            total - normalized_fee_total,
            currency=currency,
        )

    expected_regular_amount = quantize_money(
        total / Decimal(tenor),
        currency=currency,
    )
    if abs(per_period - expected_regular_amount) > currency_quantum(currency):
        raise ValueError(
            "installment_amount must equal the rounded regular repayment amount"
        )

    final_amount = quantize_money(
        total - per_period * Decimal(max(tenor - 1, 0)),
        currency=currency,
    )
    if final_amount <= _ZERO:
        raise ValueError("final installment amount must be positive")

    return ValidatedInstallmentContract(
        total_amount=total,
        original_amount=principal,
        installment_amount=per_period,
        fee_total=normalized_fee_total,
        fee_per_period=normalized_fee_per_period,
    )


def scheduled_installment_amount(
    *,
    total_amount: Decimal | float | int | str,
    regular_amount: Decimal | float | int | str,
    installments_total: int,
    payment_number: int,
    currency: str,
) -> Decimal:
    """Return the exact amount for a 1-based payment number.

    The regular amount applies to every period except the final one, which
    absorbs the contract's cent-rounding remainder.
    """

    tenor = validate_installment_tenor(installments_total)
    if payment_number < 1 or payment_number > tenor:
        raise ValueError("payment_number must be within the installment tenor")
    total = quantize_money(total_amount, currency=currency)
    regular = quantize_money(regular_amount, currency=currency)
    if payment_number < tenor:
        return regular
    return quantize_money(
        total - regular * Decimal(tenor - 1),
        currency=currency,
    )


def derive_first_due_date(
    *,
    next_due_date: date,
    frequency: str,
    installments_paid: int,
) -> date:
    """Reconstruct a stable first-due anchor from legacy progress data."""

    paid = int(installments_paid)
    if paid < 0:
        raise ValueError("installments_paid must be non-negative")
    if paid == 0:
        return next_due_date

    normalized = normalize_frequency(frequency)
    if normalized == "weekly":
        candidate = date.fromordinal(next_due_date.toordinal() - 7 * paid)
    else:
        months = paid * (12 if normalized == "yearly" else 1)
        month_index = next_due_date.year * 12 + next_due_date.month - 1 - months
        year, zero_based_month = divmod(month_index, 12)
        month = zero_based_month + 1
        next_is_month_end = (
            next_due_date.day
            == calendar.monthrange(next_due_date.year, next_due_date.month)[1]
        )
        day = (
            calendar.monthrange(year, month)[1]
            if next_is_month_end
            else min(next_due_date.day, calendar.monthrange(year, month)[1])
        )
        candidate = date(year, month, day)

    if (
        scheduled_due_date(
            anchor_date=candidate,
            frequency=normalized,
            payment_number=paid + 1,
        )
        != next_due_date
    ):
        raise ValueError("next_due_date cannot be reconciled to a first due anchor")
    return candidate


def scheduled_due_date(
    *,
    anchor_date: date,
    frequency: str,
    payment_number: int,
) -> date:
    """Return the due date for a 1-based payment while preserving its anchor.

    Month-end and leap-day contracts are derived from the original first due
    date rather than from the previously clamped date, preventing date drift.
    """

    if payment_number < 1:
        raise ValueError("payment_number must be positive")
    offset = payment_number - 1
    normalized = normalize_frequency(frequency)
    if normalized == "weekly":
        return date.fromordinal(anchor_date.toordinal() + 7 * offset)
    months = offset * (12 if normalized == "yearly" else 1)
    month_index = anchor_date.month - 1 + months
    year = anchor_date.year + month_index // 12
    month = month_index % 12 + 1
    anchor_is_month_end = (
        anchor_date.day
        == calendar.monthrange(
            anchor_date.year,
            anchor_date.month,
        )[1]
    )
    day = (
        calendar.monthrange(year, month)[1]
        if anchor_is_month_end
        else min(anchor_date.day, calendar.monthrange(year, month)[1])
    )
    return date(year, month, day)


def resolve_installment_payment(
    *,
    total_amount: Decimal | float | int | str,
    regular_amount: Decimal | float | int | str,
    installments_total: int,
    payment_number: int,
    fee_total: Decimal | None,
    fee_per_period: Decimal | None,
    currency: str,
) -> InstallmentPaymentAllocation:
    """Allocate one scheduled cash payment between principal and fee."""

    payment_total = scheduled_installment_amount(
        total_amount=total_amount,
        regular_amount=regular_amount,
        installments_total=installments_total,
        payment_number=payment_number,
        currency=currency,
    )
    fee = resolve_fee_amount_for_payment(
        installments_total=installments_total,
        payment_number=payment_number,
        fee_total=fee_total,
        fee_per_period=fee_per_period,
        currency=currency,
    )
    if fee > payment_total:
        raise ValueError("installment fee cannot exceed the scheduled payment")
    return InstallmentPaymentAllocation(
        total=payment_total,
        principal=quantize_money(payment_total - fee, currency=currency),
        fee=fee,
    )


def resolve_fee_amount_for_payment(
    *,
    installments_total: int,
    payment_number: int,
    fee_total: Decimal | None,
    fee_per_period: Decimal | None,
    currency: str,
) -> Decimal:
    validate_installment_tenor(installments_total)
    if fee_total is not None:
        total = _quantize_non_negative_money(
            fee_total,
            field_name="fee_total",
            currency=currency,
        )
    elif fee_per_period is not None:
        per_period_input = _quantize_non_negative_money(
            fee_per_period,
            field_name="fee_per_period",
            currency=currency,
        )
        total = quantize_money(
            per_period_input * Decimal(installments_total),
            currency=currency,
        )
    else:
        total = _ZERO

    if fee_per_period is not None:
        base_per_period = _quantize_non_negative_money(
            fee_per_period,
            field_name="fee_per_period",
            currency=currency,
        )
    elif total > 0:
        base_per_period = (total / Decimal(installments_total)).quantize(
            currency_quantum(currency),
            rounding=ROUND_DOWN,
        )
    else:
        base_per_period = _ZERO

    if total <= 0 or payment_number <= 0:
        return _ZERO

    if payment_number >= installments_total:
        prior_total = quantize_money(
            base_per_period * Decimal(max(installments_total - 1, 0)),
            currency=currency,
        )
        return quantize_money(total - prior_total, currency=currency)

    return base_per_period


def build_installment_schedule(
    *,
    contract: ValidatedInstallmentContract,
    installments_total: int,
    first_due_date: date,
    frequency: str,
    currency: str,
) -> tuple[InstallmentScheduleEntry, ...]:
    """Project the authoritative immutable schedule from one contract."""

    tenor = validate_installment_tenor(installments_total)
    schedule: list[InstallmentScheduleEntry] = []
    for payment_number in range(1, tenor + 1):
        allocation = resolve_installment_payment(
            total_amount=contract.total_amount,
            regular_amount=contract.installment_amount,
            installments_total=tenor,
            payment_number=payment_number,
            fee_total=contract.fee_total,
            fee_per_period=contract.fee_per_period,
            currency=currency,
        )
        schedule.append(
            InstallmentScheduleEntry(
                sequence=payment_number,
                due_date=scheduled_due_date(
                    anchor_date=first_due_date,
                    frequency=frequency,
                    payment_number=payment_number,
                ),
                total=allocation.total,
                principal=allocation.principal,
                fee=allocation.fee,
            )
        )
    return tuple(schedule)
