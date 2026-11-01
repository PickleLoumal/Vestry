"""Canonical read Interface for economic activity owned by posted Postings."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Literal

from sqlalchemy import Boolean, and_, case, func, or_, select, type_coerce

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


def posted_flow_type(entry_kind, posting_role, amount_signed):
    """Canonical economic classification of validated journal postings."""
    return case(
        (and_(posting_role == "transfer_fee", amount_signed < 0), "expense"),
        (
            and_(entry_kind == "income", posting_role == "primary", amount_signed > 0),
            "income",
        ),
        (
            and_(
                entry_kind.in_(_EXPENSE_ENTRY_KINDS),
                posting_role.in_(("settlement", "fx_fee")),
                amount_signed < 0,
            ),
            "expense",
        ),
    )


def posted_flow_relation(
    *,
    ledger_id: uuid.UUID,
    start_date: date | None = None,
    end_date: date | None = None,
    account_id: uuid.UUID | None = None,
    flow_type: FlowType | None = None,
    economic_only: bool = False,
    tags: tuple[str, ...] = (),
    tag_operator: Literal["any", "not"] = "any",
    respect_budget_exclusion: bool = False,
    respect_ei_exclusion: bool = False,
):
    """Prepare current economic effects without transferring posting rows.

    Financial, budget and goal callers compose this same SELECT. Selection is
    part of the source expression, before currency projection or aggregation.
    """
    classification = posted_flow_type(
        JournalEntryModel.entry_kind,
        PostingModel.posting_role,
        PostingModel.amount_signed,
    )
    statement = (
        select(
            JournalEntryModel.transaction_id,
            JournalEntryModel.id.label("journal_entry_id"),
            JournalEntryModel.occurred_at,
            JournalEntryModel.description,
            JournalEntryModel.entry_kind,
            JournalEntryModel.tags,
            JournalEntryModel.exclude_from_budget,
            JournalEntryModel.exclude_from_ei,
            PostingModel.posting_role,
            PostingModel.account_id,
            PostingModel.amount_signed,
            PostingModel.currency,
            func.coalesce(
                PostingModel.category_id, JournalEntryModel.primary_category_id
            ).label("category_id"),
            PostingModel.category_snapshot,
            classification.label("flow_type"),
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
    if flow_type is not None:
        statement = statement.where(classification == flow_type)
    elif economic_only:
        statement = statement.where(classification.is_not(None))
    if tags:
        matches = posted_tags_match(JournalEntryModel.tags, tags)
        statement = statement.where(~matches if tag_operator == "not" else matches)
    if respect_budget_exclusion:
        statement = statement.where(JournalEntryModel.exclude_from_budget.is_(False))
    if respect_ei_exclusion:
        statement = statement.where(JournalEntryModel.exclude_from_ei.is_(False))
    return statement


def posted_tags_match(column, tags):
    """One tag predicate for source selection and grouped financial projections."""
    from vestry.ledger.tag_query import (
        CANONICAL_LEDGER_TAGS,
        TAG_QUERY_UNTAGGED,
        business_tag_literals_for_filter,
    )

    selected = []
    for tag in tags:
        labels = (
            CANONICAL_LEDGER_TAGS
            if tag.casefold() == TAG_QUERY_UNTAGGED.casefold()
            else business_tag_literals_for_filter(tag)
        )
        match = or_(False, *(column.contains([label]) for label in labels))
        selected.append(
            ~match if tag.casefold() == TAG_QUERY_UNTAGGED.casefold() else match
        )
    return type_coerce(or_(*selected), Boolean)


async def load_posted_flows(*, session, **parameters) -> list[PostedFlow]:
    """Materialize only the canonical selected relation for row consumers."""
    rows = (await session.execute(posted_flow_relation(**parameters))).mappings()
    return [PostedFlow(**{**row, "tags": tuple(row["tags"] or ())}) for row in rows]
