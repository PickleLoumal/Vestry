"""Turn approved CSV recurring hints into existing ledger proposal groups."""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from itertools import pairwise
from statistics import median
from typing import Any

from vestry.imports.contracts import CsvImportRow, CsvImportSession
from vestry.imports.matching import ExistingTransaction
from vestry.logging import get_logger

ProposalHandler = Callable[..., Awaitable[dict[str, Any]]]
logger = get_logger(__name__)

_RECURRING_CLASSIFICATIONS = frozenset({"subscription", "installment", "not_recurring"})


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
        if review is None
    )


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
) -> dict[str, Any]:
    """Validate a user's subscription/installment decision before persisting."""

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
    normalized_classification = str(classification).strip().casefold()
    if normalized_classification not in _RECURRING_CLASSIFICATIONS:
        raise ValueError("Unsupported recurring classification")
    if normalized_classification == "not_recurring":
        return {"classification": normalized_classification, "details": {}}

    normalized = dict(details)
    name = str(normalized.get("name") or "").strip()
    currency = str(normalized.get("currency") or "").strip().upper()
    frequency = _frequency(normalized.get("frequency") or normalized.get("cadence"))
    if not name:
        raise ValueError("name is required")
    if len(currency) != 3:
        raise ValueError("currency must be a three-letter code")
    if frequency is None:
        raise ValueError("frequency is required")
    normalized.update({"name": name, "currency": currency, "frequency": frequency})

    if normalized_classification == "subscription":
        normalized["amount"] = str(_positive_decimal(normalized, "amount"))
        anchor = str(normalized.get("billing_anchor_date") or "").strip()
        try:
            date.fromisoformat(anchor)
        except ValueError as exc:
            raise ValueError("billing_anchor_date must be a valid date") from exc
        normalized["billing_anchor_date"] = anchor
        return {"classification": normalized_classification, "details": normalized}

    try:
        total = int(normalized.get("installments_total"))
        paid = int(normalized.get("installments_paid"))
    except (TypeError, ValueError) as exc:
        raise ValueError("installment progress must use whole numbers") from exc
    if total < 2:
        raise ValueError("installments_total must be at least 2")
    if paid < 0 or paid >= total:
        raise ValueError("installments_paid must be between 0 and total minus 1")
    normalized["installments_total"] = total
    normalized["installments_paid"] = paid
    for field in ("installment_amount", "total_amount"):
        normalized[field] = str(_positive_decimal(normalized, field))
    for field in ("original_amount", "fee_total", "fee_per_period"):
        raw = normalized.get(field)
        if raw in {None, ""}:
            normalized.pop(field, None)
            continue
        try:
            value = Decimal(str(raw))
        except (InvalidOperation, TypeError, ValueError) as exc:
            raise ValueError(f"{field} must be a number") from exc
        if value < 0:
            raise ValueError(f"{field} cannot be negative")
        normalized[field] = str(value)
    start_date = str(normalized.get("start_date") or "").strip()
    try:
        date.fromisoformat(start_date)
    except ValueError as exc:
        raise ValueError("start_date must be a valid date") from exc
    normalized["start_date"] = start_date
    return {"classification": normalized_classification, "details": normalized}


def with_recurring_review(
    mapping: Mapping[str, Any],
    *,
    candidate_id: str,
    classification: str,
    details: Mapping[str, Any],
) -> dict[str, Any]:
    review = normalize_recurring_review(
        mapping=mapping,
        candidate_id=candidate_id,
        classification=classification,
        details=details,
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
) -> tuple[tuple[int, ...], ...]:
    """Return subscription-series row numbers in detector ranking order."""

    candidates = mapping.get("candidate_proposals")
    if not isinstance(candidates, dict):
        return ()
    groups: list[tuple[int, ...]] = []
    for candidate in candidates.get("subscriptions", []):
        if not isinstance(candidate, dict):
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
    """Reuse the canonical chat proposal handlers and approval-card contracts."""

    from vestry.agents.ledger.tools import (
        create_default_proposal_service,
        create_ledger_proposal_tools,
    )

    _tools, handlers = create_ledger_proposal_tools(create_default_proposal_service())
    return {
        "propose_subscription_change": handlers["propose_subscription_change"],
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
    """Create proposal cards only when every required financial field is known."""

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
        if (
            not isinstance(candidate, dict)
            or float(candidate.get("confidence") or 0) < 0.7
        ):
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
                    "auto_post": False,
                    "active": True,
                },
            )
        )

    subscription_handler = handlers.get("propose_subscription_change")
    if subscription_handler is not None:
        # Persist one card per candidate. A malformed item can no longer poison
        # a ten-item batch and make every recurring review card disappear.
        for name, change in subscription_changes:
            try:
                result = await subscription_handler(
                    {"changes": [change]},
                    session_id=runtime_session_id,
                    actor=session.owner_user_id,
                )
            except Exception as exc:  # Proposal persistence must not hide detection.
                logger.warning(
                    "csv_import_subscription_proposal_failed",
                    session_id=str(session.id),
                    error=str(exc),
                )
                warnings.append(
                    f"{name} was confirmed as a subscription, but its review card "
                    "could not be prepared."
                )
            else:
                reference = _group_reference(result, kind="subscription_change")
                if reference:
                    groups.append(reference)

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
        if count < 2:
            warnings.append(
                "Installment candidate "
                f"{candidate.get('merchant') or 'Unknown'} has no supported tenor."
            )
            continue
        payload = {
            "name": str(
                effective.get("name") or effective.get("merchant") or "Installment"
            ),
            "total_amount": effective.get("total_amount"),
            "original_amount": effective.get("original_amount"),
            "currency": effective.get("currency")
            or (row.normalized_data.get("currency") if row else None),
            "frequency": _frequency(
                effective.get("frequency") or effective.get("cadence") or "monthly"
            ),
            "installments_total": count,
            "installments_paid": int(effective.get("installments_paid") or 0),
            "installment_amount": effective.get("installment_amount")
            or effective.get("payment_amount"),
            "fee_total": effective.get("fee_total"),
            "fee_per_period": effective.get("fee_per_period"),
            "start_date": effective.get("start_date")
            or (row.normalized_data.get("date") if row else None),
            "account_id": account_id,
            "category_id": category_id,
            "tags": ["Fixed Expenses"],
        }
        required = (
            payload["name"],
            payload["total_amount"],
            payload["currency"],
            payload["frequency"],
            payload["installments_total"],
            payload["installment_amount"],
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
    "with_recurring_review",
]
