"""Turn approved CSV recurring hints into existing ledger proposal groups."""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from typing import Any

from vestry.imports.contracts import CsvImportRow, CsvImportSession

ProposalHandler = Callable[..., Awaitable[dict[str, Any]]]


@dataclass(frozen=True, slots=True)
class CsvRecurringProposalResult:
    proposal_groups: tuple[dict[str, Any], ...]
    warnings: tuple[str, ...]


def recurring_candidate_row_numbers(session: CsvImportSession) -> set[int]:
    candidates = session.mapping.get("candidate_proposals")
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
    try:
        row = rows_by_number.get(int(indexes[0]) + 1)
    except (TypeError, ValueError):
        return None
    if row is None or row.decision != "include" or row.transaction_id is None:
        return None
    return row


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

    subscription_changes: list[dict[str, Any]] = []
    for candidate in candidates.get("subscriptions", []):
        if (
            not isinstance(candidate, dict)
            or float(candidate.get("confidence") or 0) < 0.7
        ):
            continue
        row = _candidate_row(candidate, rows_by_number)
        frequency = _frequency(candidate.get("cadence"))
        account_id = _entity_id(row, "account") if row else None
        category_id = _entity_id(row, "category") if row else None
        amount = candidate.get("amount") or (
            row.normalized_data.get("amount") if row else None
        )
        currency = candidate.get("currency") or (
            row.normalized_data.get("currency") if row else None
        )
        anchor_date = row.normalized_data.get("date") if row else None
        if not all(
            (row, frequency, account_id, category_id, amount, currency, anchor_date)
        ):
            warnings.append(
                "Subscription candidate "
                f"{candidate.get('merchant') or 'Unknown'} needs more details."
            )
            continue
        subscription_changes.append(
            {
                "action": "create",
                "name": str(
                    candidate.get("merchant") or row.normalized_data.get("description")
                ),
                "amount": float(amount),
                "currency": str(currency),
                "frequency": frequency,
                "billing_anchor_date": str(anchor_date),
                "account_id": account_id,
                "category_id": category_id,
                "tags": ["Fixed Expenses"],
                "auto_post": False,
                "active": True,
            }
        )

    subscription_handler = handlers.get("propose_subscription_change")
    if subscription_handler is not None:
        for offset in range(0, len(subscription_changes), 10):
            batch = subscription_changes[offset : offset + 10]
            try:
                result = await subscription_handler(
                    {"changes": batch},
                    session_id=runtime_session_id,
                    actor=session.owner_user_id,
                )
            except (KeyError, TypeError, ValueError) as exc:
                warnings.append(f"Subscription proposal generation failed: {exc}")
            else:
                reference = _group_reference(result, kind="subscription_change")
                if reference:
                    groups.append(reference)

    installment_handler = handlers.get("propose_installment")
    for candidate in candidates.get("installments", []):
        if (
            installment_handler is None
            or not isinstance(candidate, dict)
            or float(candidate.get("confidence") or 0) < 0.7
        ):
            continue
        row = _candidate_row(candidate, rows_by_number)
        account_id = _entity_id(row, "account") if row else None
        category_id = _entity_id(row, "category") if row else None
        count = candidate.get("installment_count")
        if count not in {3, 6, 12, 24}:
            warnings.append(
                "Installment candidate "
                f"{candidate.get('merchant') or 'Unknown'} has no supported tenor."
            )
            continue
        payload = {
            "name": str(candidate.get("merchant") or "Installment"),
            "total_amount": candidate.get("total_amount"),
            "currency": candidate.get("currency")
            or (row.normalized_data.get("currency") if row else None),
            "frequency": "monthly",
            "installments_total": count,
            "installment_amount": candidate.get("payment_amount"),
            "start_date": row.normalized_data.get("date") if row else None,
            "account_id": account_id,
            "category_id": category_id,
            "tags": ["Fixed Expenses"],
        }
        if not all(payload.values()):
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
        except (KeyError, TypeError, ValueError) as exc:
            warnings.append(f"Installment proposal generation failed: {exc}")
        else:
            reference = _group_reference(result, kind="create_installment")
            if reference:
                groups.append(reference)

    return CsvRecurringProposalResult(tuple(groups), tuple(warnings))


__all__ = [
    "CsvRecurringProposalResult",
    "create_csv_recurring_proposals",
    "create_default_recurring_proposal_handlers",
    "recurring_candidate_row_numbers",
]
