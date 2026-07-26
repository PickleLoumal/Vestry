"""Turn approved CSV recurring hints into existing ledger proposal groups."""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from collections.abc import Awaitable, Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from itertools import pairwise
from statistics import median
from typing import Any

from vestry.application.services.installment_policy import validate_installment_tenor
from vestry.imports.contracts import CsvImportRow, CsvImportSession
from vestry.imports.matching import ExistingTransaction
from vestry.logging import get_logger

ProposalHandler = Callable[..., Awaitable[dict[str, Any]]]
logger = get_logger(__name__)

_RECURRING_CLASSIFICATIONS = frozenset({"subscription", "installment", "not_recurring"})
_RECURRING_COMMON_REVIEW_FIELDS = (
    "recurring_type",
    "frequency",
    "billing_anchor_date",
)
_RECURRING_INSTALLMENT_REVIEW_FIELDS = (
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
    return _RECURRING_COMMON_REVIEW_FIELDS


def recurring_review_confirmed_fields(
    review: Mapping[str, Any] | None,
) -> tuple[str, ...]:
    if not isinstance(review, Mapping):
        return ()
    values = review.get("confirmed_fields")
    if not isinstance(values, (list, tuple, set, frozenset)):
        # Reviews written before field-level confirmation were atomic and are
        # therefore fully confirmed by definition.
        return recurring_review_required_fields(str(review.get("classification") or ""))
    allowed = {
        *_RECURRING_COMMON_REVIEW_FIELDS,
        *_RECURRING_INSTALLMENT_REVIEW_FIELDS,
    }
    return tuple(
        field
        for field in dict.fromkeys(str(value).strip() for value in values)
        if field in allowed
    )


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
) -> dict[str, Any]:
    """Confirm every detector prefill that is already concrete and valid.

    Intelligence Resolve is explicitly user-triggered, so a detected recurring
    candidate does not need a second AI-confidence gate. Fields the detector
    cannot supply (notably installment total repayment) remain unconfirmed.
    """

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
    _entry_id, detected_kind, _candidate, previous_review = entry
    classification = (
        str(previous_review.get("classification") or "").strip().casefold()
        if isinstance(previous_review, Mapping)
        else ""
    ) or detected_kind
    previous_details = (
        previous_review.get("details") if isinstance(previous_review, Mapping) else None
    )
    draft = normalize_recurring_review(
        mapping=mapping,
        candidate_id=candidate_id,
        classification=classification,
        details=previous_details if isinstance(previous_details, Mapping) else {},
        confirmed_fields=recurring_review_confirmed_fields(previous_review),
    )
    confirmed = set(recurring_review_confirmed_fields(draft))
    confirmed.add("recurring_type")
    details = draft.get("details")
    details = details if isinstance(details, Mapping) else {}
    for field in recurring_review_required_fields(classification):
        if field == "recurring_type":
            continue
        value = details.get(field)
        if value is not None and value != "":
            confirmed.add(field)
    return normalize_recurring_review(
        mapping=mapping,
        candidate_id=candidate_id,
        classification=classification,
        details=details,
        confirmed_fields=confirmed,
    )


def _candidate_review_defaults(
    kind: str,
    candidate: Mapping[str, Any],
) -> dict[str, Any]:
    evidence = candidate.get("evidence")
    evidence = evidence if isinstance(evidence, Mapping) else {}
    cadence = (
        _frequency(candidate.get("frequency") or candidate.get("cadence")) or "monthly"
    )
    occurrences = int(
        evidence.get("occurrences") or len(candidate.get("row_indexes") or [])
    )
    currency = str(candidate.get("currency") or "").strip().upper()
    amount = candidate.get("payment_amount") or candidate.get("amount")
    defaults: dict[str, Any] = {
        # These values belong to the transaction itself, not to a second
        # recurring editor. They remain available for proposal generation.
        "name": str(candidate.get("merchant") or "").strip(),
        "currency": currency,
        "frequency": cadence,
        "billing_anchor_date": str(evidence.get("latest_date") or "").strip(),
    }
    if kind == "subscription":
        defaults["amount"] = str(amount or "")
        return defaults

    raw_total = candidate.get("installment_count")
    try:
        installments_total = max(2, int(raw_total))
    except (TypeError, ValueError):
        # The previous review UI used a twelve-period preselection when the
        # detector could identify a monthly plan but not its tenor. Preserve
        # that useful inference as an editable suggestion, not a silent fact.
        installments_total = 12
    raw_paid = candidate.get("installments_paid")
    try:
        installments_paid = int(raw_paid)
    except (TypeError, ValueError):
        installments_paid = min(max(0, occurrences), installments_total - 1)
    defaults.update(
        {
            "installment_amount": str(amount or ""),
            "installments_total": installments_total,
            "installments_paid": installments_paid,
            # Total repayment cannot be derived safely from a partial series.
            # It intentionally stays blank until the user supplies it.
            "total_amount": "",
            "start_date": str(evidence.get("first_date") or "").strip(),
        }
    )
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
    confirmed_fields: Iterable[str] | None = None,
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
    if normalized_classification == "not_recurring":
        return {
            "classification": normalized_classification,
            "details": {},
            "confirmed_fields": ["recurring_type"],
        }

    previous_details = (
        previous_review.get("details") if isinstance(previous_review, Mapping) else None
    )
    normalized = _candidate_review_defaults(normalized_classification, candidate)
    if isinstance(previous_details, Mapping):
        normalized.update(previous_details)
    normalized.update(details)

    previous_classification = (
        str(previous_review.get("classification") or "").strip().casefold()
        if isinstance(previous_review, Mapping)
        else ""
    )
    if confirmed_fields is None:
        # Backwards compatibility for the old atomic review request.
        confirmed = set(recurring_review_required_fields(normalized_classification))
    else:
        confirmed = {
            str(field).strip() for field in confirmed_fields if str(field).strip()
        }
        if previous_classification == normalized_classification:
            confirmed.update(recurring_review_confirmed_fields(previous_review))
        elif previous_classification:
            # A type change keeps only common confirmations; installment-only
            # flags must be reviewed in the newly revealed branch.
            confirmed.intersection_update(_RECURRING_COMMON_REVIEW_FIELDS)
            confirmed.add("recurring_type")

    allowed_confirmed = set(recurring_review_required_fields(normalized_classification))
    confirmed.intersection_update(allowed_confirmed)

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
        anchor = str(normalized.get("billing_anchor_date") or "").strip()
        if anchor or "billing_anchor_date" in confirmed:
            try:
                date.fromisoformat(anchor)
            except ValueError as exc:
                raise ValueError("billing_anchor_date must be a valid date") from exc
            normalized["billing_anchor_date"] = anchor
        return {
            "classification": normalized_classification,
            "details": normalized,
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
    if normalized.get("amount_basis") is None:
        if normalized.get("total_amount") not in {None, ""}:
            normalized["amount_basis"] = "repayment_total"
            normalized["amount"] = normalized["total_amount"]
        elif normalized.get("installment_amount") not in {None, ""}:
            normalized["amount_basis"] = "repayment_per_period"
            normalized["amount"] = normalized["installment_amount"]
    if normalized.get("fee_basis") is None:
        if normalized.get("fee_per_period") not in {None, ""}:
            normalized["fee_basis"] = "per_period"
            normalized["fee_amount"] = normalized["fee_per_period"]
        elif normalized.get("fee_total") not in {None, ""}:
            normalized["fee_basis"] = "total"
            normalized["fee_amount"] = normalized["fee_total"]
        else:
            normalized["fee_basis"] = "none"
    if normalized.get("amount_basis") not in {
        "repayment_total",
        "repayment_per_period",
        "principal_total",
        "principal_per_period",
    }:
        raise ValueError("amount_basis is required")
    normalized["amount"] = str(_positive_decimal(normalized, "amount"))
    if normalized.get("fee_basis") not in {"none", "total", "per_period"}:
        raise ValueError("fee_basis is required")
    if normalized["fee_basis"] == "none":
        normalized.pop("fee_amount", None)
    else:
        fee_amount = _positive_decimal(normalized, "fee_amount")
        normalized["fee_amount"] = str(fee_amount)
    for legacy_field in (
        "installment_amount",
        "total_amount",
        "original_amount",
        "fee_total",
        "fee_per_period",
    ):
        normalized.pop(legacy_field, None)
    for field in ("start_date", "billing_anchor_date"):
        raw_date = str(normalized.get(field) or "").strip()
        if not raw_date:
            if field == "billing_anchor_date" and field in confirmed:
                raise ValueError("billing_anchor_date is required")
            normalized.pop(field, None)
            continue
        try:
            date.fromisoformat(raw_date)
        except ValueError as exc:
            raise ValueError(f"{field} must be a valid date") from exc
        normalized[field] = raw_date
    return {
        "classification": normalized_classification,
        "details": normalized,
        "confirmed_fields": sorted(confirmed),
    }


def with_recurring_review(
    mapping: Mapping[str, Any],
    *,
    candidate_id: str,
    classification: str,
    details: Mapping[str, Any],
    confirmed_fields: Iterable[str] | None = None,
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


_GENERIC_MERCHANT_KEYS = {
    "card payment",
    "expense",
    "payment",
    "purchase",
    "transaction",
    "付款",
    "消费",
    "消費",
    "支出",
}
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


def _merchant_key(value: object) -> str:
    text = unicodedata.normalize("NFKC", str(value or "")).casefold()
    text = re.sub(r"\b(?:[a-f0-9]{8,}|\d{4,})\b", " ", text)
    text = re.sub(r"[^\w]+", " ", text, flags=re.UNICODE)
    return " ".join(text.split())


def _account_key(value: object) -> str:
    if not isinstance(value, Mapping):
        return ""
    return (
        str(value.get("id") or value.get("proposal_key") or value.get("name") or "")
        .strip()
        .casefold()
    )


def _has_subscription_semantics(*values: object) -> bool:
    text = _merchant_key(" ".join(str(value or "") for value in values))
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
    merchant_key = _merchant_key(merchant)
    account_key = _account_key(data.get("account"))
    try:
        booked_on = date.fromisoformat(str(data.get("date") or ""))
        amount = abs(Decimal(str(data.get("amount"))))
    except (InvalidOperation, ValueError):
        return None
    currency = str(data.get("currency") or "").strip().upper()
    if (
        not merchant_key
        or merchant_key in _GENERIC_MERCHANT_KEYS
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
    merchant_key = _merchant_key(merchant)
    account_key = str(transaction.account_id or "").strip().casefold()
    currency = str(transaction.currency or "").strip().upper()
    amount = abs(Decimal(str(transaction.amount)))
    if (
        not merchant_key
        or merchant_key in _GENERIC_MERCHANT_KEYS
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


def create_default_recurring_proposal_handlers() -> dict[str, ProposalHandler]:
    """Create confirmed subscriptions directly; keep editable cards as fallback."""

    from vestry.agents.ledger.tools import (
        create_default_proposal_service,
        create_ledger_proposal_tools,
    )
    from vestry.application.services.proposal_models import grouped_tool_result
    from vestry.application.services.subscription_icons import (
        resolve_subscription_icon,
    )
    from vestry.ledger.repositories.subscription import LedgerSubscriptionRepository

    proposal_service = create_default_proposal_service()
    _tools, handlers = create_ledger_proposal_tools(proposal_service)

    async def create_subscription(
        arguments: dict[str, Any],
        *,
        session_id: str,
        actor: str,
    ) -> dict[str, Any]:
        del session_id
        payload = dict(arguments)
        repo = LedgerSubscriptionRepository(owner_user_id=actor)
        amount = Decimal(str(payload["amount"]))
        anchor = date.fromisoformat(str(payload["billing_anchor_date"]))

        # Commit recovery may rerun after the subscription was created but before
        # the CSV completion marker was saved. Reuse the exact imported item.
        for existing in await repo.list(active_only=False):
            if (
                str(existing.get("name") or "").strip().casefold()
                == str(payload.get("name") or "").strip().casefold()
                and Decimal(str(existing.get("amount"))) == amount
                and str(existing.get("currency") or "").upper()
                == str(payload.get("currency") or "").upper()
                and str(existing.get("frequency") or "")
                == str(payload.get("frequency") or "")
                and str(existing.get("billing_anchor_date") or "") == anchor.isoformat()
                and str(existing.get("account_id") or "")
                == str(payload.get("account_id") or "")
                and str(existing.get("category_id") or "")
                == str(payload.get("category_id") or "")
            ):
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
            frequency=str(payload["frequency"]),
            billing_anchor_date=anchor,
            category_id=str(payload["category_id"]),
            account_id=str(payload["account_id"]),
            tags=list(payload.get("tags") or []),
            auto_post=bool(payload.get("auto_post", False)),
            active=bool(payload.get("active", True)),
        )
        return {"subscription": subscription, "created": True}

    async def prepare_subscription_repair(
        arguments: dict[str, Any],
        *,
        session_id: str,
        actor: str,
    ) -> dict[str, Any]:
        """Persist the failed payload without pre-validating away its edit surface."""

        payload = {
            key: value for key, value in dict(arguments).items() if key != "action"
        }
        name = str(payload.get("name") or "Subscription").strip() or "Subscription"
        document = await proposal_service.create_group(
            session_id=session_id,
            actor=actor,
            kind="subscription_change",
            title=f"Fix {name}",
            summary=(
                "Edit the failed subscription fields, then approve to retry creation."
            ),
            entries=[
                {
                    "action_type": "create_subscription",
                    "payload": payload,
                    "impact_snapshot": {"monthly_commitment": payload.get("amount")},
                    "summary": name,
                    "details": {
                        "name": name,
                        "currency": payload.get("currency"),
                        "frequency": payload.get("frequency"),
                        "billing_anchor_date": payload.get("billing_anchor_date"),
                        "account_id": payload.get("account_id"),
                        "category_id": payload.get("category_id"),
                    },
                }
            ],
        )
        return grouped_tool_result(
            document=document,
            summary=f"Fix {name} before creating the subscription",
        )

    return {
        "create_subscription": create_subscription,
        "prepare_subscription_repair": prepare_subscription_repair,
        "propose_installment": handlers["propose_installment"],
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
        frequency = _frequency(effective.get("frequency") or effective.get("cadence"))
        account_id = _entity_id(row, "account") if row else None
        category_id = _entity_id(row, "category") if row else None
        amount = effective.get("amount") or (
            row.normalized_data.get("amount") if row else None
        )
        currency = effective.get("currency") or (
            row.normalized_data.get("currency") if row else None
        )
        anchor_date = effective.get("billing_anchor_date") or (
            row.normalized_data.get("date") if row else None
        )
        if not all(
            (row, frequency, account_id, category_id, amount, currency, anchor_date)
        ):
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
                    "amount": float(amount),
                    "currency": str(currency),
                    "frequency": frequency,
                    "billing_anchor_date": str(anchor_date),
                    "account_id": account_id,
                    "category_id": category_id,
                    "tags": ["Fixed Expenses"],
                    # Confirmed imported subscriptions should start posting on their
                    # detected cadence without requiring a second settings edit.
                    "auto_post": True,
                    "active": True,
                },
            )
        )

    create_subscription_handler = handlers.get("create_subscription")
    repair_handler = handlers.get("prepare_subscription_repair")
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
                if repair_handler is None:
                    warnings.append(
                        f"{name} could not be imported as a subscription: {exc}"
                    )
                    continue
                try:
                    result = await repair_handler(
                        change,
                        session_id=runtime_session_id,
                        actor=session.owner_user_id,
                    )
                except Exception as repair_exc:
                    logger.warning(
                        "csv_import_subscription_repair_card_failed",
                        session_id=str(session.id),
                        subscription=name,
                        error=str(repair_exc),
                    )
                    warnings.append(
                        f"{name} could not be imported as a subscription: {exc}"
                    )
                else:
                    reference = _group_reference(result, kind="subscription_change")
                    if reference:
                        groups.append(reference)
                        warnings.append(
                            f"{name} could not be imported automatically. "
                            "Edit its review card and retry."
                        )

    installment_handler = handlers.get("propose_installment")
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
    "recurring_candidate_row_groups_from_mapping",
    "recurring_candidate_row_numbers",
    "recurring_candidate_row_numbers_from_mapping",
    "recurring_review_confirmed_fields",
    "recurring_review_is_complete",
    "recurring_review_required_fields",
    "suggested_recurring_review",
    "with_recurring_review",
]
