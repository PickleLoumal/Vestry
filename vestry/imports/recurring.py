"""Turn approved CSV recurring hints into existing ledger proposal groups."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Awaitable, Callable, Iterable, Mapping
from contextlib import suppress
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from itertools import pairwise
from statistics import median
from typing import Any

from vestry.application.services.installment_policy import validate_installment_tenor
from vestry.application.services.subscription_schedule_contract import (
    SubscriptionScheduleInput,
)
from vestry.imports.contracts import CsvImportRow, CsvImportSession
from vestry.imports.matching import ExistingTransaction
from vestry.imports.review_actions import (
    CANONICAL_RECURRING_REVIEW_FIELDS,
    RecurringClassification,
    RecurringReviewField,
    parse_recurring_review_details,
    validate_recurring_confirmed_fields,
)
from vestry.ledger.business_date import (
    get_actor_timezone,
    ledger_business_date,
    normalize_timezone_name,
)
from vestry.ledger.merchant_normalization import (
    is_generic_merchant_key,
    normalize_merchant_key,
)
from vestry.ledger.subscription_recurrence import (
    advance_occurrence,
    next_occurrence_on_or_after,
)
from vestry.logging import get_logger
from vestry.market.tools import MarketDataProvider

ProposalHandler = Callable[..., Awaitable[dict[str, Any]]]
logger = get_logger(__name__)

_RECURRING_CLASSIFICATIONS = frozenset({"subscription", "installment", "not_recurring"})
_RECURRING_COMMON_REVIEW_FIELDS = ("recurring_type",)
_RECURRING_SUBSCRIPTION_REVIEW_FIELDS = ("schedule",)
_RECURRING_INSTALLMENT_REVIEW_FIELDS = (
    "frequency",
    "amount_basis",
    "amount",
    "fee_basis",
    "fee_amount",
    "installments_total",
    "installments_paid",
)


@dataclass(frozen=True, slots=True)
class CsvRecurringProposalResult:
    proposal_groups: tuple[dict[str, Any], ...]
    warnings: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class _RecurringOccurrence:
    booked_on: date
    amount: Decimal
    currency: str
    merchant: str
    merchant_key: str
    account_key: str
    row_number: int | None
    semantic_signal: bool


def recurring_candidate_id(kind: str, candidate: Mapping[str, Any]) -> str:
    """Return a stable id that survives response pagination and refreshes."""

    identity = {
        "kind": kind,
        "merchant": str(candidate.get("merchant") or "").strip().casefold(),
        "currency": str(candidate.get("currency") or "").strip().upper(),
        "row_indexes": sorted(
            {
                int(value)
                for value in candidate.get("row_indexes", [])
                if str(value).lstrip("-").isdigit()
            }
        ),
    }
    digest = hashlib.sha256(
        json.dumps(identity, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()[:20]
    return f"recurring-{digest}"


def recurring_candidate_entries(
    mapping: Mapping[str, Any],
) -> tuple[tuple[str, str, Mapping[str, Any], Mapping[str, Any] | None], ...]:
    """Enumerate detector candidates with their persisted user review."""

    proposals = mapping.get("candidate_proposals")
    if not isinstance(proposals, Mapping):
        return ()
    reviews = mapping.get("recurring_reviews")
    reviews = reviews if isinstance(reviews, Mapping) else {}
    entries: list[tuple[str, str, Mapping[str, Any], Mapping[str, Any] | None]] = []
    for collection, kind in (
        ("subscriptions", "subscription"),
        ("installments", "installment"),
    ):
        for candidate in proposals.get(collection, []):
            if not isinstance(candidate, Mapping):
                continue
            candidate_id = recurring_candidate_id(kind, candidate)
            review = reviews.get(candidate_id)
            entries.append(
                (
                    candidate_id,
                    kind,
                    candidate,
                    review if isinstance(review, Mapping) else None,
                )
            )
    return tuple(entries)


def pending_recurring_review_count(mapping: Mapping[str, Any]) -> int:
    return sum(
        1
        for _id, _kind, _candidate, review in recurring_candidate_entries(mapping)
        if not recurring_review_is_complete(review)
    )


def recurring_review_required_fields(
    classification: str | None,
) -> tuple[str, ...]:
    """Return the recurring flags that must be confirmed for one candidate."""

    normalized = str(classification or "").strip().casefold()
    if normalized == "not_recurring":
        return ("recurring_type",)
    if normalized == "installment":
        return (
            *_RECURRING_COMMON_REVIEW_FIELDS,
            *_RECURRING_INSTALLMENT_REVIEW_FIELDS,
        )
    return (*_RECURRING_COMMON_REVIEW_FIELDS, *_RECURRING_SUBSCRIPTION_REVIEW_FIELDS)


def recurring_review_confirmed_fields(
    review: Mapping[str, Any] | None,
) -> tuple[str, ...]:
    if not isinstance(review, Mapping):
        return ()
    values = review.get("confirmed_fields")
    if not isinstance(values, (list, tuple, set, frozenset)):
        return ()
    fields = tuple(str(value).strip() for value in values)
    if len(fields) != len(set(fields)) or any(
        field not in CANONICAL_RECURRING_REVIEW_FIELDS for field in fields
    ):
        return ()
    classification = str(review.get("classification") or "").strip().casefold()
    if classification not in _RECURRING_CLASSIFICATIONS:
        return ()
    try:
        validate_recurring_confirmed_fields(
            fields,  # type: ignore[arg-type]
            classification=classification,  # type: ignore[arg-type]
        )
    except ValueError:
        return ()
    return fields


def recurring_review_is_complete(review: Mapping[str, Any] | None) -> bool:
    if not isinstance(review, Mapping):
        return False
    classification = str(review.get("classification") or "").strip().casefold()
    if classification not in _RECURRING_CLASSIFICATIONS:
        return False
    required = set(recurring_review_required_fields(classification))
    return required.issubset(recurring_review_confirmed_fields(review))


def suggested_recurring_review(
    mapping: Mapping[str, Any],
    *,
    candidate_id: str,
    classification: RecurringClassification | None = None,
) -> dict[str, Any]:
    """Project every concrete detector fact for one proposed classification."""

    entry = next(
        (
            value
            for value in recurring_candidate_entries(mapping)
            if value[0] == candidate_id
        ),
        None,
    )
    if entry is None:
        raise ValueError("Recurring candidate was not found")
    _entry_id, detected_kind, candidate, previous_review = entry
    requested_classification = str(classification or "").strip().casefold()
    if requested_classification and requested_classification not in (
        _RECURRING_CLASSIFICATIONS
    ):
        raise ValueError("Unsupported recurring classification")
    normalized_classification = (
        requested_classification
        or (
            str(previous_review.get("classification") or "").strip().casefold()
            if isinstance(previous_review, Mapping)
            else ""
        )
        or detected_kind
    )
    previous_classification = (
        str(previous_review.get("classification") or "").strip().casefold()
        if isinstance(previous_review, Mapping)
        else ""
    )
    reuse_previous = previous_classification == normalized_classification
    previous_details = (
        previous_review.get("details")
        if reuse_previous and isinstance(previous_review, Mapping)
        else None
    )
    draft = normalize_recurring_review(
        mapping=mapping,
        candidate_id=candidate_id,
        classification=normalized_classification,
        details=previous_details if isinstance(previous_details, Mapping) else {},
        confirmed_fields=(
            recurring_review_confirmed_fields(previous_review) if reuse_previous else ()
        ),
    )
    confirmed = set(recurring_review_confirmed_fields(draft))
    confirmed.add("recurring_type")
    details = draft.get("details")
    details = details if isinstance(details, Mapping) else {}
    evidence = candidate.get("evidence")
    evidence = evidence if isinstance(evidence, Mapping) else {}
    if normalized_classification == "subscription":
        if (
            (candidate.get("frequency") or candidate.get("cadence"))
            and evidence.get("first_import_date")
            and details.get("schedule")
        ):
            confirmed.add("schedule")
    elif normalized_classification == "installment":
        if candidate.get("frequency") or candidate.get("cadence"):
            confirmed.add("frequency")
        if (
            candidate.get("payment_amount")
            not in (
                None,
                "",
            )
            or candidate.get("amount") not in (None, "")
            or candidate.get("total_amount") not in (None, "")
        ):
            confirmed.update({"amount_basis", "amount"})
        if candidate.get("fee_basis") in {"none", "total", "per_period"}:
            confirmed.add("fee_basis")
            if candidate.get("fee_basis") != "none" and candidate.get(
                "fee_amount"
            ) not in (None, ""):
                confirmed.add("fee_amount")
        if candidate.get("installment_count") not in (None, ""):
            confirmed.add("installments_total")
        if candidate.get("installments_paid") not in (None, ""):
            confirmed.add("installments_paid")
    return normalize_recurring_review(
        mapping=mapping,
        candidate_id=candidate_id,
        classification=normalized_classification,
        details=details,
        confirmed_fields=confirmed,
    )


def recurring_candidate_review_defaults(
    kind: str,
    candidate: Mapping[str, Any],
) -> dict[str, Any]:
    """Project only detector-backed facts into the editable review draft."""

    if kind == "not_recurring":
        return {}
    evidence = candidate.get("evidence")
    evidence = evidence if isinstance(evidence, Mapping) else {}
    cadence = _frequency(candidate.get("frequency") or candidate.get("cadence"))
    currency = str(candidate.get("currency") or "").strip().upper()
    amount = candidate.get("payment_amount") or candidate.get("amount")
    defaults: dict[str, Any] = {}
    name = str(candidate.get("merchant") or "").strip()
    if name:
        defaults["name"] = name
    if currency:
        defaults["currency"] = currency
    if kind == "subscription":
        if amount not in (None, ""):
            defaults["amount"] = str(amount)
        first_import_date = str(evidence.get("first_import_date") or "").strip()
        if first_import_date and cadence is not None:
            defaults["schedule"] = SubscriptionScheduleInput(
                frequency=cadence,  # type: ignore[arg-type]
                subscription_date=date.fromisoformat(first_import_date),
                timezone=normalize_timezone_name(get_actor_timezone()),
            ).model_dump(mode="json")
        return defaults
    if cadence in {"weekly", "monthly", "yearly"}:
        defaults["frequency"] = cadence

    raw_total = candidate.get("installment_count")
    if raw_total not in (None, ""):
        with suppress(TypeError, ValueError):
            defaults["installments_total"] = validate_installment_tenor(int(raw_total))
    raw_paid = candidate.get("installments_paid")
    if raw_paid not in (None, ""):
        with suppress(TypeError, ValueError):
            defaults["installments_paid"] = int(raw_paid)
    per_period_amount = candidate.get("payment_amount")
    if per_period_amount in (None, ""):
        per_period_amount = candidate.get("amount")
    if per_period_amount not in (None, ""):
        defaults.update(
            {
                "amount_basis": "repayment_per_period",
                "amount": str(per_period_amount),
            }
        )
    elif candidate.get("total_amount") not in (None, ""):
        # total_amount is detector evidence only; the review write contract is
        # always the canonical amount_basis + amount pair.
        defaults.update(
            {
                "amount_basis": "repayment_total",
                "amount": str(candidate["total_amount"]),
            }
        )
    fee_basis = candidate.get("fee_basis")
    if fee_basis in {"none", "total", "per_period"}:
        defaults["fee_basis"] = fee_basis
        if fee_basis != "none" and candidate.get("fee_amount") not in (None, ""):
            defaults["fee_amount"] = str(candidate["fee_amount"])
    start_date = str(evidence.get("first_date") or "").strip()
    if start_date:
        defaults["start_date"] = start_date
    return defaults


def _positive_decimal(details: Mapping[str, Any], field: str) -> Decimal:
    try:
        value = Decimal(str(details.get(field)))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ValueError(f"{field} must be a number") from exc
    if value <= 0:
        raise ValueError(f"{field} must be greater than zero")
    return value


def normalize_recurring_review(
    *,
    mapping: Mapping[str, Any],
    candidate_id: str,
    classification: str,
    details: Mapping[str, Any],
    confirmed_fields: Iterable[RecurringReviewField],
) -> dict[str, Any]:
    """Validate and persist a field-level recurring review draft."""

    entry = next(
        (
            entry
            for entry in recurring_candidate_entries(mapping)
            if entry[0] == candidate_id
        ),
        None,
    )
    if entry is None:
        raise ValueError("Recurring candidate was not found")
    _entry_id, _detected_kind, candidate, previous_review = entry
    normalized_classification = str(classification).strip().casefold()
    if normalized_classification not in _RECURRING_CLASSIFICATIONS:
        raise ValueError("Unsupported recurring classification")
    raw_confirmed = tuple(str(field).strip() for field in confirmed_fields)
    noncanonical = tuple(
        field
        for field in raw_confirmed
        if field not in CANONICAL_RECURRING_REVIEW_FIELDS
    )
    if noncanonical:
        raise ValueError(
            "confirmed_fields must use canonical recurring fields: "
            + ", ".join(noncanonical)
        )
    confirmed = set(
        validate_recurring_confirmed_fields(
            raw_confirmed,  # type: ignore[arg-type]
            classification=normalized_classification,  # type: ignore[arg-type]
        )
    )
    if normalized_classification == "not_recurring":
        return {
            "classification": normalized_classification,
            "details": {},
            "confirmed_fields": sorted(confirmed),
        }

    parsed_details = parse_recurring_review_details(
        normalized_classification,  # type: ignore[arg-type]
        dict(details),
    )
    previous_details = (
        previous_review.get("details") if isinstance(previous_review, Mapping) else None
    )
    normalized = recurring_candidate_review_defaults(
        normalized_classification,
        candidate,
    )
    previous_classification = (
        str(previous_review.get("classification") or "").strip().casefold()
        if isinstance(previous_review, Mapping)
        else ""
    )
    if previous_classification == normalized_classification and isinstance(
        previous_details, Mapping
    ):
        parsed_previous = parse_recurring_review_details(
            normalized_classification,  # type: ignore[arg-type]
            dict(previous_details),
        )
        normalized.update(parsed_previous.model_dump(mode="json", exclude_none=True))
    normalized.update(parsed_details.model_dump(mode="json", exclude_none=True))

    name = str(normalized.get("name") or candidate.get("merchant") or "").strip()
    currency = (
        str(normalized.get("currency") or candidate.get("currency") or "")
        .strip()
        .upper()
    )
    frequency = _frequency(normalized.get("frequency") or normalized.get("cadence"))
    if not name:
        raise ValueError("Recurring candidate name is missing")
    if len(currency) != 3:
        raise ValueError("Recurring candidate currency is missing")
    if "frequency" in confirmed and frequency is None:
        raise ValueError("frequency is required")
    normalized.update({"name": name, "currency": currency})
    if frequency is not None:
        normalized["frequency"] = frequency

    if normalized_classification == "subscription":
        normalized["amount"] = str(_positive_decimal(normalized, "amount"))
        schedule = normalized.get("schedule")
        if schedule is not None:
            normalized["schedule"] = SubscriptionScheduleInput.model_validate(
                schedule
            ).model_dump(mode="json")
        elif "schedule" in confirmed:
            raise ValueError("schedule is required")
        canonical_details = parse_recurring_review_details(
            "subscription",
            normalized,
        ).model_dump(mode="json", exclude_none=True)
        return {
            "classification": normalized_classification,
            "details": canonical_details,
            "confirmed_fields": sorted(confirmed),
        }

    total: int | None = None
    paid: int | None = None
    raw_total = normalized.get("installments_total")
    raw_paid = normalized.get("installments_paid")
    if raw_total not in {None, ""}:
        try:
            total = int(raw_total)
        except (TypeError, ValueError) as exc:
            raise ValueError("installments_total must use a whole number") from exc
        validate_installment_tenor(total)
        normalized["installments_total"] = total
    elif "installments_total" in confirmed:
        raise ValueError("installments_total is required")
    if raw_paid not in {None, ""}:
        try:
            paid = int(raw_paid)
        except (TypeError, ValueError) as exc:
            raise ValueError("installments_paid must use a whole number") from exc
        if paid < 0 or (total is not None and paid >= total):
            raise ValueError("installments_paid must be between 0 and total minus 1")
        normalized["installments_paid"] = paid
    elif "installments_paid" in confirmed:
        raise ValueError("installments_paid is required")
    amount_basis = normalized.get("amount_basis")
    if amount_basis is None:
        if "amount_basis" in confirmed:
            raise ValueError("amount_basis is required")
    elif amount_basis not in {
        "repayment_total",
        "repayment_per_period",
        "principal_total",
        "principal_per_period",
    }:
        raise ValueError("amount_basis is required")
    if normalized.get("amount") in {None, ""}:
        if "amount" in confirmed:
            raise ValueError("amount is required")
        normalized.pop("amount", None)
    else:
        normalized["amount"] = str(_positive_decimal(normalized, "amount"))
    fee_basis = normalized.get("fee_basis")
    if fee_basis is None:
        if "fee_basis" in confirmed:
            raise ValueError("fee_basis is required")
        normalized.pop("fee_amount", None)
    elif fee_basis not in {"none", "total", "per_period"}:
        raise ValueError("fee_basis is required")
    elif fee_basis == "none":
        normalized.pop("fee_amount", None)
    else:
        if normalized.get("fee_amount") in {None, ""}:
            if "fee_amount" in confirmed:
                raise ValueError("fee_amount is required")
            normalized.pop("fee_amount", None)
        else:
            fee_amount = _positive_decimal(normalized, "fee_amount")
            normalized["fee_amount"] = str(fee_amount)
    for field in ("start_date",):
        raw_date = str(normalized.get(field) or "").strip()
        if not raw_date:
            normalized.pop(field, None)
            continue
        try:
            date.fromisoformat(raw_date)
        except ValueError as exc:
            raise ValueError(f"{field} must be a valid date") from exc
        normalized[field] = raw_date
    canonical_details = parse_recurring_review_details(
        "installment",
        normalized,
    ).model_dump(mode="json", exclude_none=True)
    return {
        "classification": normalized_classification,
        "details": canonical_details,
        "confirmed_fields": sorted(confirmed),
    }


def with_recurring_review(
    mapping: Mapping[str, Any],
    *,
    candidate_id: str,
    classification: str,
    details: Mapping[str, Any],
    confirmed_fields: Iterable[RecurringReviewField],
) -> dict[str, Any]:
    review = normalize_recurring_review(
        mapping=mapping,
        candidate_id=candidate_id,
        classification=classification,
        details=details,
        confirmed_fields=confirmed_fields,
    )
    updated = dict(mapping)
    reviews = dict(mapping.get("recurring_reviews") or {})
    reviews[candidate_id] = review
    updated["recurring_reviews"] = reviews
    return updated


_SUBSCRIPTION_SEMANTIC_TOKENS = (
    "subscription",
    "membership",
    "premium",
    "monthly",
    "annual",
    "订阅",
    "訂閱",
    "会员",
    "會員",
    "月费",
    "月費",
    "年费",
    "年費",
)
_CADENCE_WINDOWS = (
    ("weekly", 5, 9, 7),
    ("monthly", 24, 38, 30),
    ("quarterly", 75, 105, 91),
    ("yearly", 330, 400, 365),
)


def _account_key(value: object) -> str:
    if not isinstance(value, Mapping):
        return ""
    return (
        str(value.get("id") or value.get("proposal_key") or value.get("name") or "")
        .strip()
        .casefold()
    )


def _has_subscription_semantics(*values: object) -> bool:
    text = normalize_merchant_key(" ".join(str(value or "") for value in values))
    return any(token in text for token in _SUBSCRIPTION_SEMANTIC_TOKENS)


def _row_subscription_semantic_signal(row: CsvImportRow, merchant: str) -> bool:
    category = row.normalized_data.get("category")
    category_values: list[object] = []
    if isinstance(category, Mapping):
        category_values.extend(
            (
                category.get("name"),
                category.get("source_value"),
                *(category.get("path") or []),
            )
        )
    return _has_subscription_semantics(
        merchant,
        *category_values,
        *row.raw_data.values(),
    )


def _row_occurrence(row: CsvImportRow) -> _RecurringOccurrence | None:
    data = row.normalized_data
    if (
        row.decision == "exclude"
        or str(data.get("transaction_type") or "expense") != "expense"
    ):
        return None
    merchant = str(data.get("description") or "").strip()
    merchant_key = normalize_merchant_key(
        merchant,
        ignore_reference_tokens=True,
    )
    account_key = _account_key(data.get("account"))
    try:
        booked_on = date.fromisoformat(str(data.get("date") or ""))
        amount = abs(Decimal(str(data.get("amount"))))
    except (InvalidOperation, ValueError):
        return None
    currency = str(data.get("currency") or "").strip().upper()
    if (
        not merchant_key
        or is_generic_merchant_key(merchant_key)
        or not account_key
        or not currency
        or amount <= 0
    ):
        return None
    return _RecurringOccurrence(
        booked_on=booked_on,
        amount=amount,
        currency=currency,
        merchant=merchant,
        merchant_key=merchant_key,
        account_key=account_key,
        row_number=row.row_number,
        semantic_signal=_row_subscription_semantic_signal(row, merchant),
    )


def _historical_occurrence(
    transaction: ExistingTransaction,
) -> _RecurringOccurrence | None:
    transaction_type = getattr(transaction, "transaction_type", None)
    if transaction_type not in {None, "expense"}:
        return None
    merchant = str(transaction.description or "").strip()
    merchant_key = normalize_merchant_key(
        merchant,
        ignore_reference_tokens=True,
    )
    account_key = str(transaction.account_id or "").strip().casefold()
    currency = str(transaction.currency or "").strip().upper()
    amount = abs(Decimal(str(transaction.amount)))
    if (
        not merchant_key
        or is_generic_merchant_key(merchant_key)
        or not account_key
        or not currency
        or amount <= 0
    ):
        return None
    return _RecurringOccurrence(
        booked_on=transaction.booked_on,
        amount=amount,
        currency=currency,
        merchant=merchant,
        merchant_key=merchant_key,
        account_key=account_key,
        row_number=None,
        semantic_signal=_has_subscription_semantics(merchant),
    )


def _cadence(intervals: list[int]) -> tuple[str, float] | None:
    if not intervals:
        return None
    candidates: list[tuple[float, float, str]] = []
    for name, lower, upper, target in _CADENCE_WINDOWS:
        in_window = [value for value in intervals if lower <= value <= upper]
        coverage = len(in_window) / len(intervals)
        if coverage < 0.75:
            continue
        distance = sum(abs(value - target) for value in in_window) / len(in_window)
        candidates.append((coverage, -distance, name))
    if not candidates:
        return None
    coverage, _distance, name = max(candidates)
    return name, coverage


def detect_deterministic_subscription_candidates(
    rows: tuple[CsvImportRow, ...],
    *,
    historical_transactions: tuple[ExistingTransaction, ...] = (),
) -> tuple[dict[str, Any], ...]:
    """Find reviewable recurring expenses without using a model.

    A candidate needs the same normalized merchant, ledger account, and currency,
    a supported calendar cadence, stable amounts, and at least two distinct
    occurrences. At least one occurrence must belong to this import so the
    eventual proposal can reference the committed ledger row.
    """

    imported = [value for row in rows if (value := _row_occurrence(row)) is not None]
    historical = [
        value
        for transaction in historical_transactions
        if (value := _historical_occurrence(transaction)) is not None
    ]
    grouped: dict[tuple[str, str, str], list[_RecurringOccurrence]] = {}
    for occurrence in (*historical, *imported):
        grouped.setdefault(
            (
                occurrence.merchant_key,
                occurrence.account_key,
                occurrence.currency,
            ),
            [],
        ).append(occurrence)

    candidates: list[dict[str, Any]] = []
    for (
        _merchant_key_value,
        _account_key_value,
        currency,
    ), occurrences in grouped.items():
        import_rows = [item for item in occurrences if item.row_number is not None]
        if not import_rows:
            continue
        unique = {
            (item.booked_on, item.amount): item
            for item in sorted(
                occurrences,
                key=lambda item: (item.booked_on, item.row_number or 0),
            )
        }
        ordered = sorted(unique.values(), key=lambda item: item.booked_on)
        if len(ordered) < 2:
            continue
        intervals = [
            (current.booked_on - previous.booked_on).days
            for previous, current in pairwise(ordered)
        ]
        cadence = _cadence(intervals)
        if cadence is None:
            continue
        cadence_name, cadence_coverage = cadence
        amounts = [item.amount for item in ordered]
        typical_amount = Decimal(str(median(amounts)))
        if typical_amount <= 0:
            continue
        amount_variation = (
            max(abs(value - typical_amount) for value in amounts) / typical_amount
        )
        if amount_variation > Decimal("0.05"):
            continue

        semantic_signal = any(item.semantic_signal for item in ordered)
        # Two coincidental weekly/monthly purchases are common. Accept a
        # two-occurrence series only when the merchant/category/source carries
        # an explicit subscription or membership signal; three or more stable
        # cycles remain deterministic evidence on their own.
        if len(ordered) == 2 and not semantic_signal:
            continue
        confidence = 0.76 if len(ordered) == 2 else 0.86 if len(ordered) == 3 else 0.92
        if amount_variation <= Decimal("0.01"):
            confidence += 0.02
        if cadence_coverage == 1:
            confidence += 0.02
        if semantic_signal:
            confidence += 0.02
        representative = max(import_rows, key=lambda item: item.booked_on)
        row_indexes = [
            int(item.row_number) - 1
            for item in sorted(
                {
                    int(item.row_number): item
                    for item in import_rows
                    if item.row_number is not None
                }.values(),
                key=lambda item: (item.booked_on, int(item.row_number or 0)),
                reverse=True,
            )
        ]
        candidates.append(
            {
                "merchant": representative.merchant,
                "cadence": cadence_name,
                "amount": str(representative.amount),
                "currency": currency,
                "row_indexes": row_indexes,
                "confidence": round(min(confidence, 0.97), 4),
                "evidence": {
                    "deterministic": True,
                    "occurrences": len(ordered),
                    "first_date": ordered[0].booked_on.isoformat(),
                    "first_import_date": min(
                        item.booked_on for item in import_rows
                    ).isoformat(),
                    "latest_date": ordered[-1].booked_on.isoformat(),
                    "interval_days": intervals,
                    "amount_variation": round(float(amount_variation), 4),
                    "semantic_signal": semantic_signal,
                },
            }
        )
    candidates.sort(
        key=lambda candidate: (
            -float(candidate["confidence"]),
            str(candidate["merchant"]).casefold(),
        )
    )
    return tuple(candidates)


def recurring_candidate_row_groups_from_mapping(
    mapping: Mapping[str, Any],
    *,
    review_status: str | None = None,
) -> tuple[tuple[int, ...], ...]:
    """Return recurring-series row numbers in detector ranking order."""

    groups: list[tuple[int, ...]] = []
    for _candidate_id, _kind, candidate, review in recurring_candidate_entries(mapping):
        candidate_status = (
            "confirmed" if recurring_review_is_complete(review) else "pending"
        )
        if review_status is not None and candidate_status != review_status:
            continue
        row_numbers: list[int] = []
        for index in candidate.get("row_indexes", []):
            try:
                row_number = int(index) + 1
            except (TypeError, ValueError):
                continue
            if row_number > 0 and row_number not in row_numbers:
                row_numbers.append(row_number)
        if row_numbers:
            groups.append(tuple(row_numbers))
    return tuple(groups)


def recurring_candidate_row_numbers_from_mapping(
    mapping: Mapping[str, Any],
) -> set[int]:
    candidates = mapping.get("candidate_proposals")
    if not isinstance(candidates, dict):
        return set()
    row_numbers: set[int] = set()
    for kind in ("subscriptions", "installments"):
        for candidate in candidates.get(kind, []):
            if not isinstance(candidate, dict):
                continue
            for index in candidate.get("row_indexes", []):
                try:
                    row_numbers.add(int(index) + 1)
                except (TypeError, ValueError):
                    continue
    return row_numbers


def recurring_candidate_row_numbers(session: CsvImportSession) -> set[int]:
    return recurring_candidate_row_numbers_from_mapping(session.mapping)


def create_default_recurring_proposal_handlers(
    *,
    market_data_provider: MarketDataProvider,
) -> dict[str, ProposalHandler]:
    """Create reviewed recurring records through their canonical write paths."""

    from vestry.application.services.ledger_commands.service import (
        build_proposal_service,
        LedgerCommandService,
    )
    from vestry.application.services.subscription_icons import (
        resolve_subscription_icon,
    )
    from vestry.ledger.repositories.subscription import LedgerSubscriptionRepository

    proposal_service = build_proposal_service(market_data_provider=market_data_provider)
    commands = LedgerCommandService(market_data_provider)

    async def prepare_installment(arguments, *, session_id, actor):
        return await commands.propose(
            {"domain": "installment", "action": "create", "parameters": arguments},
            proposal_service=proposal_service,
            session_id=session_id,
            actor=actor,
        )

    async def create_subscription(
        arguments: dict[str, Any],
        *,
        session_id: str,
        actor: str,
    ) -> dict[str, Any]:
        del session_id
        payload = dict(arguments)
        repo = LedgerSubscriptionRepository(
            market_data_provider=market_data_provider,
            owner_user_id=actor,
        )
        amount = Decimal(str(payload["amount"]))
        as_of = date.fromisoformat(str(payload["as_of"]))
        schedule = dict(payload["schedule"])
        occurrence_bindings = tuple(payload.get("occurrence_bindings") or ())
        existing = await repo.get_by_occurrence_transactions(
            [str(item["transaction_id"]) for item in occurrence_bindings],
            as_of=as_of,
        )
        if existing is not None:
            return {"subscription": existing, "created": False}

        source_url = (
            str(payload["source_url"])
            if payload.get("source_url") is not None
            else None
        )
        icon = await resolve_subscription_icon(str(payload["name"]), source_url)
        subscription = await repo.create(
            name=str(payload["name"]),
            source_url=source_url,
            icon_source=icon.icon_source,
            icon_key=icon.icon_key,
            icon_url=icon.icon_url,
            amount=amount,
            currency=str(payload["currency"]),
            schedule=schedule,
            category_id=str(payload["category_id"]),
            account_id=str(payload["account_id"]),
            tags=list(payload.get("tags") or []),
            auto_post=bool(payload.get("auto_post", False)),
            as_of=as_of,
            occurrence_bindings=occurrence_bindings,
        )
        return {"subscription": subscription, "created": True}

    return {
        "create_subscription": create_subscription,
        "prepare_installment": prepare_installment,
    }


def _candidate_row(
    candidate: Mapping[str, Any],
    rows_by_number: Mapping[int, CsvImportRow],
) -> CsvImportRow | None:
    indexes = candidate.get("row_indexes")
    if not isinstance(indexes, list | tuple) or not indexes:
        return None
    for index in indexes:
        try:
            row = rows_by_number.get(int(index) + 1)
        except (TypeError, ValueError):
            continue
        if (
            row is not None
            and row.decision == "include"
            and row.transaction_id is not None
            and str(row.normalized_data.get("transaction_type") or "expense")
            == "expense"
        ):
            return row
    return None


def _candidate_occurrence_bindings(
    candidate: Mapping[str, Any],
    rows_by_number: Mapping[int, CsvImportRow],
    schedule: Mapping[str, Any],
) -> list[dict[str, str]]:
    raw_subscription_date = schedule.get("subscription_date")
    if raw_subscription_date is None:
        raise ValueError("subscription schedule requires subscription_date")
    subscription_date = date.fromisoformat(str(raw_subscription_date))
    frequency = SubscriptionScheduleInput.model_validate(schedule).frequency
    imported: list[tuple[date, str]] = []
    for raw_index in candidate.get("row_indexes") or ():
        try:
            row = rows_by_number.get(int(raw_index) + 1)
        except (TypeError, ValueError):
            continue
        if (
            row is None
            or row.decision != "include"
            or row.transaction_id is None
            or str(row.normalized_data.get("transaction_type") or "expense")
            != "expense"
        ):
            continue
        booked_on = date.fromisoformat(str(row.normalized_data.get("date") or ""))
        if booked_on >= subscription_date:
            imported.append((booked_on, str(row.transaction_id)))
    imported.sort()
    if not imported:
        return []

    due_date = next_occurrence_on_or_after(
        frequency,
        subscription_date,
        anchor_date=subscription_date,
    )
    bindings: list[dict[str, str]] = []
    for _booked_on, transaction_id in imported:
        bindings.append(
            {"due_date": due_date.isoformat(), "transaction_id": transaction_id}
        )
        due_date = advance_occurrence(
            frequency, due_date, anchor_date=subscription_date
        )
    return bindings


def _entity_id(row: CsvImportRow, key: str) -> str | None:
    entity = row.normalized_data.get(key)
    if not isinstance(entity, dict) or not entity.get("id"):
        return None
    return str(entity["id"])


def _frequency(value: Any) -> str | None:
    normalized = str(value or "").strip().casefold()
    aliases = {
        "weekly": "weekly",
        "week": "weekly",
        "每周": "weekly",
        "每週": "weekly",
        "monthly": "monthly",
        "month": "monthly",
        "每月": "monthly",
        "quarterly": "quarterly",
        "quarter": "quarterly",
        "每季": "quarterly",
        "yearly": "yearly",
        "annual": "yearly",
        "annually": "yearly",
        "每年": "yearly",
    }
    return aliases.get(normalized)


def _group_reference(result: Mapping[str, Any], *, kind: str) -> dict[str, Any] | None:
    group = result.get("proposal_group")
    if not isinstance(group, dict) or not group.get("group_id"):
        return None
    return {
        "group_id": str(group["group_id"]),
        "kind": kind,
        "title": str(group.get("title") or "Review recurring proposal"),
        "status": str(group.get("status") or "pending"),
        "item_count": len(group.get("items") or []),
    }


async def create_csv_recurring_proposals(
    *,
    session: CsvImportSession,
    rows_by_number: Mapping[int, CsvImportRow],
    handlers: Mapping[str, ProposalHandler],
) -> CsvRecurringProposalResult:
    """Create confirmed subscriptions and prepare repair/installment cards as needed."""

    candidates = session.mapping.get("candidate_proposals")
    if not isinstance(candidates, dict):
        return CsvRecurringProposalResult((), ())
    runtime_session_id = f"csv-import:{session.id}"
    groups: list[dict[str, Any]] = []
    warnings: list[str] = []

    entries = recurring_candidate_entries(session.mapping)
    subscription_changes: list[tuple[str, dict[str, Any]]] = []
    for _candidate_id, detected_kind, candidate, review in entries:
        classification = (
            str(review.get("classification"))
            if isinstance(review, Mapping)
            else detected_kind
        )
        if classification != "subscription":
            continue
        if not isinstance(candidate, dict) or not recurring_review_is_complete(review):
            continue
        details = review.get("details") if isinstance(review, Mapping) else None
        effective = dict(candidate)
        if isinstance(details, Mapping):
            effective.update(details)
        row = _candidate_row(candidate, rows_by_number)
        schedule = effective.get("schedule")
        account_id = _entity_id(row, "account") if row else None
        category_id = _entity_id(row, "category") if row else None
        amount = effective.get("amount") or (
            row.normalized_data.get("amount") if row else None
        )
        currency = effective.get("currency") or (
            row.normalized_data.get("currency") if row else None
        )
        if not all((row, schedule, account_id, category_id, amount, currency)):
            warnings.append(
                "Subscription candidate "
                f"{candidate.get('merchant') or 'Unknown'} needs more details."
            )
            continue
        name = str(
            effective.get("name")
            or effective.get("merchant")
            or row.normalized_data.get("description")
        )
        subscription_changes.append(
            (
                name,
                {
                    "action": "create",
                    "name": name,
                    "amount": str(Decimal(str(amount))),
                    "currency": str(currency),
                    "schedule": dict(schedule),
                    "occurrence_bindings": _candidate_occurrence_bindings(
                        candidate, rows_by_number, schedule
                    ),
                    "as_of": ledger_business_date(tz=get_actor_timezone()).isoformat(),
                    "account_id": account_id,
                    "category_id": category_id,
                    "tags": ["Fixed Expenses"],
                    # Confirmed imported subscriptions should start posting on their
                    # detected cadence without requiring a second settings edit.
                    "auto_post": True,
                },
            )
        )

    create_subscription_handler = handlers.get("create_subscription")
    if create_subscription_handler is not None:
        # The CSV review is the approval surface. Once confirmed, subscriptions
        # are ledger data and should not be routed through a second approval.
        for name, change in subscription_changes:
            try:
                await create_subscription_handler(
                    change,
                    session_id=runtime_session_id,
                    actor=session.owner_user_id,
                )
            except Exception as exc:
                logger.warning(
                    "csv_import_subscription_create_failed",
                    session_id=str(session.id),
                    subscription=name,
                    error=str(exc),
                )
                warnings.append(
                    f"{name} could not be imported as a subscription: {exc}"
                )

    installment_handler = handlers.get("prepare_installment")
    for _candidate_id, detected_kind, candidate, review in entries:
        classification = (
            str(review.get("classification"))
            if isinstance(review, Mapping)
            else detected_kind
        )
        if classification != "installment":
            continue
        if (
            installment_handler is None
            or not isinstance(candidate, dict)
            or not recurring_review_is_complete(review)
            or float(candidate.get("confidence") or 0) < 0.7
        ):
            continue
        details = review.get("details") if isinstance(review, Mapping) else None
        effective = dict(candidate)
        if isinstance(details, Mapping):
            effective.update(details)
        row = _candidate_row(candidate, rows_by_number)
        account_id = _entity_id(row, "account") if row else None
        category_id = _entity_id(row, "category") if row else None
        count = effective.get("installments_total") or effective.get(
            "installment_count"
        )
        try:
            count = int(count)
        except (TypeError, ValueError):
            count = 0
        try:
            count = validate_installment_tenor(count)
        except ValueError:
            warnings.append(
                "Installment candidate "
                f"{candidate.get('merchant') or 'Unknown'} has no supported tenor."
            )
            continue
        payload = {
            "name": str(
                effective.get("name") or effective.get("merchant") or "Installment"
            ),
            "amount_basis": effective.get("amount_basis"),
            "amount": effective.get("amount"),
            "fee_basis": effective.get("fee_basis"),
            "fee_amount": effective.get("fee_amount"),
            "currency": effective.get("currency")
            or (row.normalized_data.get("currency") if row else None),
            "frequency": _frequency(
                effective.get("frequency") or effective.get("cadence") or "monthly"
            ),
            "installments_total": count,
            "installments_paid": int(effective.get("installments_paid") or 0),
            "start_date": effective.get("start_date")
            or (row.normalized_data.get("date") if row else None),
            "account_id": account_id,
            "category_id": category_id,
            "tags": ["Fixed Expenses"],
        }
        required = (
            payload["name"],
            payload["amount_basis"],
            payload["amount"],
            payload["fee_basis"],
            payload["currency"],
            payload["frequency"],
            payload["installments_total"],
            payload["start_date"],
            payload["account_id"],
            payload["category_id"],
        )
        if not all(required):
            warnings.append(
                "Installment candidate "
                f"{candidate.get('merchant') or 'Unknown'} needs more details."
            )
            continue
        try:
            result = await installment_handler(
                payload,
                session_id=runtime_session_id,
                actor=session.owner_user_id,
            )
        except Exception as exc:  # Proposal persistence must not hide detection.
            logger.warning(
                "csv_import_installment_proposal_failed",
                session_id=str(session.id),
                error=str(exc),
            )
            warnings.append(
                f"{payload['name']} was confirmed as an installment, but its "
                "review card could not be prepared."
            )
        else:
            reference = _group_reference(result, kind="create_installment")
            if reference:
                groups.append(reference)

    return CsvRecurringProposalResult(tuple(groups), tuple(warnings))


__all__ = [
    "CsvRecurringProposalResult",
    "create_csv_recurring_proposals",
    "create_default_recurring_proposal_handlers",
    "detect_deterministic_subscription_candidates",
    "normalize_recurring_review",
    "pending_recurring_review_count",
    "recurring_candidate_entries",
    "recurring_candidate_id",
    "recurring_candidate_review_defaults",
    "recurring_candidate_row_groups_from_mapping",
    "recurring_candidate_row_numbers",
    "recurring_candidate_row_numbers_from_mapping",
    "recurring_review_confirmed_fields",
    "recurring_review_is_complete",
    "recurring_review_required_fields",
    "suggested_recurring_review",
    "with_recurring_review",
]
