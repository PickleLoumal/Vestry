"""Canonical source projectors for amounts that are due or overdue."""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from enum import StrEnum
from typing import Any

from vestry.application.services.installment_policy import (
    persisted_installment_schedule,
    scheduled_due_date,
    scheduled_installment_amount,
)
from vestry.attribution.scope import scope_fingerprint
from vestry.ledger.business_date import normalize_timezone_name
from vestry.ledger.currencies import (
    quantize_currency_amount,
    validate_currency_amount_precision,
)
from vestry.ledger.subscription_recurrence import (
    SubscriptionPauseInterval,
    SubscriptionScheduleRevision,
    project_occurrences,
)
from vestry.ledger.tag_query import normalize_tags_for_api


class ObligationSourceType(StrEnum):
    INSTALLMENT = "installment"
    SUBSCRIPTION = "subscription"
    CARD_STATEMENT = "card_statement"


class ObligationOccurrenceStatus(StrEnum):
    UPCOMING = "upcoming"
    DUE = "due"
    OVERDUE = "overdue"


class ObligationAvailabilityState(StrEnum):
    AVAILABLE = "available"
    PARTIAL = "partial"
    UNAVAILABLE = "unavailable"


_ALL_SOURCE_TYPES = tuple(ObligationSourceType)


@dataclass(frozen=True, slots=True)
class ObligationQueryScope:
    """Immutable identity of one actor-ledger upcoming-payments query."""

    ledger_id: str
    as_of: date
    horizon_start: date
    horizon_date: date
    timezone: str
    include_overdue: bool
    source_types: tuple[ObligationSourceType, ...]

    @classmethod
    def create(
        cls,
        *,
        ledger_id: str,
        as_of: date,
        horizon_days: int,
        timezone: str,
        include_overdue: bool,
        source_types: list[str] | tuple[str, ...] | None = None,
    ) -> ObligationQueryScope:
        normalized_ledger_id = str(ledger_id or "").strip()
        if not normalized_ledger_id:
            raise ValueError("obligation query ledger_id is required")
        bounded_horizon_days = max(0, min(int(horizon_days), 365))
        selected = (
            tuple(ObligationSourceType(value) for value in source_types)
            if source_types is not None
            else _ALL_SOURCE_TYPES
        )
        normalized_sources = tuple(sorted(set(selected), key=lambda item: item.value))
        return cls(
            ledger_id=normalized_ledger_id,
            as_of=as_of,
            horizon_start=as_of,
            horizon_date=as_of + timedelta(days=bounded_horizon_days),
            timezone=normalize_timezone_name(timezone),
            include_overdue=bool(include_overdue),
            source_types=normalized_sources,
        )

    @property
    def horizon_days(self) -> int:
        return (self.horizon_date - self.as_of).days

    @property
    def fingerprint(self) -> str:
        return scope_fingerprint(self.metadata(include_fingerprint=False))

    def includes(self, source_type: ObligationSourceType) -> bool:
        return source_type in self.source_types

    def contains(self, due_date: date) -> bool:
        return (
            self.include_overdue or due_date >= self.horizon_start
        ) and due_date <= self.horizon_date

    def metadata(self, *, include_fingerprint: bool = True) -> dict[str, Any]:
        metadata: dict[str, Any] = {
            "ledger_id": self.ledger_id,
            "entity_scope": f"ledger:{self.ledger_id}",
            "as_of": self.as_of.isoformat(),
            "horizon_start": self.horizon_start.isoformat(),
            "horizon_date": self.horizon_date.isoformat(),
            "timezone": self.timezone,
            "include_overdue": self.include_overdue,
            "source_types": [item.value for item in self.source_types],
        }
        if include_fingerprint:
            metadata["scope_fingerprint"] = self.fingerprint
        return metadata


@dataclass(frozen=True, slots=True)
class PaymentObligation:
    """Source-preserving snapshot of one payable occurrence."""

    source_type: ObligationSourceType
    source_id: str
    occurrence_key: str
    name: str
    amount: Decimal
    currency: str
    due_date: date
    account_id: str
    account_name: str
    status: ObligationOccurrenceStatus
    detail_snapshot: dict[str, Any]

    def to_dict(self, *, scope_fingerprint: str) -> dict[str, Any]:
        return {
            "source_type": self.source_type.value,
            "source_id": self.source_id,
            "occurrence_key": self.occurrence_key,
            "name": self.name,
            "amount": float(self.amount),
            "currency": self.currency,
            "due_date": self.due_date.isoformat(),
            "account_id": self.account_id,
            "account_name": self.account_name,
            "status": self.status.value,
            "scope_fingerprint": scope_fingerprint,
            "detail_snapshot": _json_safe(self.detail_snapshot),
        }


@dataclass(frozen=True, slots=True)
class ObligationProjectionIssue:
    source_type: ObligationSourceType
    source_id: str | None
    code: str
    reason: str

    def to_dict(self) -> dict[str, str | None]:
        return {
            "source_type": self.source_type.value,
            "source_id": self.source_id,
            "code": self.code,
            "reason": self.reason,
        }


def project_subscription_obligations(
    row: dict[str, Any],
    *,
    scope: ObligationQueryScope,
    account_name: str,
    category: dict[str, Any] | None,
) -> tuple[PaymentObligation, ...]:
    source_id = _required_identity(row.get("id"), source="subscription")
    amount, currency = _money(row.get("amount"), row.get("currency"), "subscription")
    schedule = row.get("schedule")
    if not isinstance(schedule, dict):
        raise RuntimeError("subscription schedule is required")
    frequency = str(schedule.get("frequency") or "")
    revision = SubscriptionScheduleRevision(
        revision_id=schedule["revision_id"],
        subscription_date=date.fromisoformat(schedule["subscription_date"]),
        effective_from=date.fromisoformat(schedule["effective_from"]),
        effective_until=None,
        timezone=schedule["timezone"],
        frequency=schedule["frequency"],
    )
    pauses = tuple(
        SubscriptionPauseInterval(
            paused_from=date.fromisoformat(item["paused_from"]),
            resumed_on=date.fromisoformat(item["resumed_on"])
            if item["resumed_on"]
            else None,
        )
        for item in row["pause_intervals"]
    )
    posted_dates = {
        date.fromisoformat(item["occurrence_key"].rsplit(":", 1)[1])
        for item in row["occurrence_bindings"]
    }
    common_detail = {
        "source_status": "active" if row.get("active", True) else "inactive",
        "frequency": frequency,
        **_category_snapshot(row.get("category_id"), category),
        "tags": normalize_tags_for_api(row.get("tags")),
        "auto_post": bool(row.get("auto_post", False)),
        "schedule": dict(schedule),
        "source_url": _optional_str(row.get("source_url")),
        "active": bool(row.get("active", True)),
    }
    obligations: list[PaymentObligation] = []
    for occurrence in project_occurrences(
        subscription_id=source_id,
        revisions=(revision,),
        start=date.min if scope.include_overdue else scope.horizon_start,
        end=scope.horizon_date,
        pauses=pauses,
    ):
        if occurrence.due_date in posted_dates:
            continue
        due_date = occurrence.due_date
        if not scope.contains(due_date):
            continue
        obligations.append(
            PaymentObligation(
                source_type=ObligationSourceType.SUBSCRIPTION,
                source_id=source_id,
                occurrence_key=occurrence.occurrence_key,
                name=str(row.get("name") or "Subscription"),
                amount=amount,
                currency=currency,
                due_date=due_date,
                account_id=_required_identity(
                    row.get("account_id"), source="subscription account"
                ),
                account_name=_required_identity(
                    account_name, source="subscription account name"
                ),
                status=_occurrence_status(due_date, scope.as_of),
                detail_snapshot=dict(common_detail),
            )
        )
    return tuple(obligations)


def project_installment_obligations(
    row: dict[str, Any],
    *,
    scope: ObligationQueryScope,
    account_name: str,
    category: dict[str, Any] | None,
) -> tuple[PaymentObligation, ...]:
    source_id = _required_identity(row.get("id"), source="installment")
    regular_amount, currency = _money(
        row.get("installment_amount"), row.get("currency"), "installment"
    )
    total_amount, _ = _money(
        row.get("total_amount"),
        currency,
        "installment total",
    )
    installments_total = _required_installment_count(
        row.get("installments_total"), field="installments_total", minimum=1
    )
    installments_paid = _required_installment_count(
        row.get("installments_paid"), field="installments_paid", minimum=0
    )
    if installments_paid >= installments_total:
        raise RuntimeError(
            "active installment must have installments_paid < installments_total"
        )
    anchor = _required_date(row.get("start_date"), source="installment start date")
    frequency = str(row.get("frequency") or "monthly")
    next_due = _required_date(
        row.get("next_due_date"), source="installment next due date"
    )
    expected_next_due = scheduled_due_date(
        anchor_date=anchor,
        frequency=frequency,
        payment_number=installments_paid + 1,
    )
    if next_due != expected_next_due:
        raise RuntimeError("installment next due does not match its canonical schedule")
    source_status = str(row.get("status") or "active")
    common_detail = {
        "source_status": source_status,
        "frequency": frequency,
        **_category_snapshot(row.get("category_id"), category),
        "tags": normalize_tags_for_api(row.get("tags")),
        "auto_post": bool(row.get("auto_post", False)),
        "installments_total": installments_total,
        "exclude_from_budget": bool(row.get("exclude_from_budget", False)),
        "exclude_from_ei": bool(row.get("exclude_from_ei", False)),
        "installments_paid": installments_paid,
        "total_amount": _optional_decimal(row.get("total_amount")),
        "original_amount": _optional_decimal(row.get("original_amount")),
        "fee_per_period": _optional_decimal(row.get("fee_per_period")),
        "source_transaction_id": _optional_str(row.get("source_transaction_id")),
    }
    obligations: list[PaymentObligation] = []
    snapshot = (
        persisted_installment_schedule(row)
        if row.get("schedule_snapshot") is not None
        else None
    )
    for payment_number in range(installments_paid + 1, installments_total + 1):
        due_date = scheduled_due_date(
            anchor_date=anchor,
            frequency=frequency,
            payment_number=payment_number,
        )
        if not scope.contains(due_date):
            continue
        obligations.append(
            PaymentObligation(
                source_type=ObligationSourceType.INSTALLMENT,
                source_id=source_id,
                occurrence_key=(
                    f"installment:{source_id}:{payment_number}:{due_date.isoformat()}"
                ),
                name=str(row.get("name") or "Installment"),
                amount=Decimal(snapshot[payment_number - 1]["total"])
                if snapshot is not None
                else scheduled_installment_amount(
                    total_amount=total_amount,
                    regular_amount=regular_amount,
                    installments_total=installments_total,
                    payment_number=payment_number,
                    currency=currency,
                ),
                currency=currency,
                due_date=due_date,
                account_id=_required_identity(
                    row.get("account_id"), source="installment account"
                ),
                account_name=_required_identity(
                    account_name, source="installment account name"
                ),
                status=_occurrence_status(due_date, scope.as_of),
                detail_snapshot={
                    **common_detail,
                    "payment_number": payment_number,
                    "remaining_payments": installments_total - payment_number + 1,
                },
            )
        )
    return tuple(obligations)


def project_card_statement_obligation(
    row: dict[str, Any],
    *,
    scope: ObligationQueryScope,
    due_date: date,
    account_name: str,
    currency: str,
    covered_statement_amount: Decimal = Decimal("0"),
) -> PaymentObligation:
    source_id = _required_identity(row.get("id"), source="card statement")
    remaining, normalized_currency = _money(
        row.get("remaining_due"), currency, "card_statement"
    )
    # Closing snapshots include carried debt. Earlier due amounts already
    # cover that cash requirement, while each source snapshot stays intact.
    amount = max(remaining - covered_statement_amount, Decimal("0"))
    return PaymentObligation(
        source_type=ObligationSourceType.CARD_STATEMENT,
        source_id=source_id,
        occurrence_key=f"card_statement:{source_id}:{due_date.isoformat()}",
        name=f"{account_name or 'Credit card'} statement",
        amount=amount,
        currency=normalized_currency,
        due_date=due_date,
        account_id=_required_identity(
            row.get("account_id"), source="card statement account"
        ),
        account_name=_required_identity(
            account_name, source="card statement account name"
        ),
        status=_occurrence_status(due_date, scope.as_of),
        detail_snapshot={
            "source_status": str(row.get("status") or "pending"),
            "statement_id": source_id,
            "settlement_remaining_due": remaining,
            "remaining_due": remaining,
            "statement_balance": _optional_decimal(row.get("statement_balance")),
            "minimum_payment_due": _optional_decimal(row.get("minimum_payment_due")),
            "paid_amount": _optional_decimal(row.get("paid_amount")),
            "closing_date": _optional_date(row.get("closing_date")),
            "is_confirmed": bool(row.get("is_confirmed", False)),
            "cycle_state": _optional_str(row.get("cycle_state")),
            "obligation_state": _optional_str(row.get("obligation_state")),
            "reminder_reason": _optional_str(row.get("reminder_reason")),
            "amount_kind": "incremental_statement_remaining_due"
            if covered_statement_amount > 0
            else "settlement_remaining_due",
        },
    )


def availability_payload(
    *,
    obligations: Collection[object],
    issues: list[ObligationProjectionIssue],
) -> dict[str, Any]:
    if issues and obligations:
        state = ObligationAvailabilityState.PARTIAL
        reason = "Some obligation sources could not be projected."
    elif issues:
        state = ObligationAvailabilityState.UNAVAILABLE
        reason = (
            "No known obligations were returned, but some sources could not be "
            "projected. This does not establish that no payment is due."
        )
    else:
        state = ObligationAvailabilityState.AVAILABLE
        reason = None
    return {
        "state": state.value,
        "reason": reason,
        "issues": [issue.to_dict() for issue in issues],
    }


def _occurrence_status(
    due_date: date,
    as_of: date,
) -> ObligationOccurrenceStatus:
    if due_date < as_of:
        return ObligationOccurrenceStatus.OVERDUE
    if due_date == as_of:
        return ObligationOccurrenceStatus.DUE
    return ObligationOccurrenceStatus.UPCOMING


def _category_snapshot(
    category_id: Any,
    category: dict[str, Any] | None,
) -> dict[str, Any]:
    return {
        "category_id": _optional_str(category_id),
        "category_name": _optional_str((category or {}).get("name")),
        "category_path": _optional_str((category or {}).get("full_path")),
    }


def _money(value: Any, currency: Any, source: str) -> tuple[Decimal, str]:
    normalized_currency = str(currency or "").strip().upper()
    if not normalized_currency:
        raise RuntimeError(f"{source} currency is missing")
    amount = _decimal(value)
    if amount <= 0:
        raise RuntimeError(f"{source} amount must be positive")
    validate_currency_amount_precision(amount, normalized_currency)
    return quantize_currency_amount(amount, normalized_currency), normalized_currency


def _decimal(value: Any) -> Decimal:
    if value is None or isinstance(value, bool):
        raise RuntimeError("payment obligation amount is missing")
    try:
        amount = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise RuntimeError("payment obligation amount is invalid") from exc
    if not amount.is_finite():
        raise RuntimeError("payment obligation amount must be finite")
    return amount


def _required_identity(value: Any, *, source: str) -> str:
    identity = str(value or "").strip()
    if not identity:
        raise RuntimeError(f"{source} identity is missing")
    return identity


def _optional_str(value: Any) -> str | None:
    normalized = str(value or "").strip()
    return normalized or None


def _optional_date(value: Any) -> date | None:
    if isinstance(value, date):
        return value
    raw = str(value or "").strip()
    if not raw:
        return None
    try:
        return date.fromisoformat(raw[:10])
    except ValueError:
        return None


def _required_date(value: Any, *, source: str) -> date:
    parsed = _optional_date(value)
    if parsed is None:
        raise RuntimeError(f"{source} is missing or invalid")
    return parsed


def _required_installment_count(value: Any, *, field: str, minimum: int) -> int:
    if value is None or isinstance(value, bool):
        raise RuntimeError(f"{field} is missing")
    try:
        parsed = int(value)
        exact = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise RuntimeError(f"{field} is invalid") from exc
    if exact != parsed or parsed < minimum:
        raise RuntimeError(f"{field} is invalid")
    return parsed


def _optional_decimal(value: Any) -> Decimal | None:
    if value is None:
        return None
    return _decimal(value)


def _json_safe(value: Any) -> Any:
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, dict):
        return {key: _json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]
    return value
