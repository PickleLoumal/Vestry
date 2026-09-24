"""Canonical read Interface for economic activity owned by posted Postings."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Literal

from sqlalchemy import select

from vestry.ledger.models import JournalEntryModel, PostingModel

FlowType = Literal["income", "expense"]

_EXPENSE_ENTRY_KINDS = frozenset(
    {
        "expense",
        "foreign_purchase",
        "subscription_charge",
        "installment_charge",
        "adjustment",
    }
)


@dataclass(frozen=True, slots=True)
class PostedFlow:
    """One immutable account effect from the current posted revision."""

    transaction_id: uuid.UUID
    journal_entry_id: uuid.UUID
    occurred_at: date
    description: str
    entry_kind: str
    posting_role: str
    account_id: uuid.UUID
    amount_signed: Decimal
    currency: str
    category_id: uuid.UUID | None
    tags: tuple[str, ...]
    exclude_from_budget: bool
    exclude_from_ei: bool
    flow_type: FlowType | None
    category_snapshot: dict[str, object] | None = None


def classify_posted_flow(
    *,
    entry_kind: str,
    posting_role: str,
    amount_signed: Decimal,
) -> FlowType | None:
    """Map a validated Posting to cash-flow semantics in exactly one place."""
    kind = (entry_kind or "").strip().lower()
    role = (posting_role or "").strip().lower()
    if role == "transfer_fee":
        return "expense" if amount_signed < 0 else None
    if kind == "income" and role == "primary":
        return "income" if amount_signed > 0 else None
    if kind in _EXPENSE_ENTRY_KINDS and role in {"settlement", "fx_fee"}:
        return "expense" if amount_signed < 0 else None
    return None


async def load_posted_flows(
    *,
    session,
    ledger_id: uuid.UUID,
    start_date: date | None = None,
    end_date: date | None = None,
    account_id: uuid.UUID | None = None,
) -> list[PostedFlow]:
    """Load current posted effects; no aggregate or compatibility projection reads."""
    statement = (
        select(
            JournalEntryModel.transaction_id,
            JournalEntryModel.id.label("journal_entry_id"),
            JournalEntryModel.occurred_at,
            JournalEntryModel.description,
            JournalEntryModel.entry_kind,
            JournalEntryModel.primary_category_id,
            JournalEntryModel.tags,
            JournalEntryModel.exclude_from_budget,
            JournalEntryModel.exclude_from_ei,
            PostingModel.posting_role,
            PostingModel.account_id,
            PostingModel.amount_signed,
            PostingModel.currency,
            PostingModel.category_id.label("posting_category_id"),
            PostingModel.category_snapshot,
        )
        .select_from(PostingModel)
        .join(
            JournalEntryModel,
            (PostingModel.ledger_id == JournalEntryModel.ledger_id)
            & (PostingModel.journal_entry_id == JournalEntryModel.id),
        )
        .where(
            PostingModel.ledger_id == ledger_id,
            JournalEntryModel.ledger_id == ledger_id,
            JournalEntryModel.status == "posted",
        )
    )
    if start_date is not None:
        statement = statement.where(JournalEntryModel.occurred_at >= start_date)
    if end_date is not None:
        statement = statement.where(JournalEntryModel.occurred_at <= end_date)
    if account_id is not None:
        statement = statement.where(PostingModel.account_id == account_id)

    rows = (await session.execute(statement)).all()
    flows: list[PostedFlow] = []
    for row in rows:
        amount_signed = Decimal(str(row.amount_signed))
        flows.append(
            PostedFlow(
                transaction_id=row.transaction_id,
                journal_entry_id=row.journal_entry_id,
                occurred_at=row.occurred_at,
                description=str(row.description or ""),
                entry_kind=str(row.entry_kind),
                posting_role=str(row.posting_role),
                account_id=row.account_id,
                amount_signed=amount_signed,
                currency=str(row.currency),
                category_id=row.posting_category_id or row.primary_category_id,
                category_snapshot=row.category_snapshot,
                tags=tuple(row.tags or ()),
                exclude_from_budget=bool(row.exclude_from_budget),
                exclude_from_ei=bool(row.exclude_from_ei),
                flow_type=classify_posted_flow(
                    entry_kind=str(row.entry_kind),
                    posting_role=str(row.posting_role),
                    amount_signed=amount_signed,
                ),
            )
        )
    return flows
