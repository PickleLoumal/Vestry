"""Posted journal facts at an explicit recorded-time coordinate.

Immutable revisions and postings already own history. This relation selects
their active revision directly; it never reconstructs amounts from current rows.
"""

from sqlalchemy import String, and_, case, cast, func, or_, select, true
from sqlalchemy.orm import aliased

from vestry.ledger.models import (
    JournalEntryModel,
    PostingModel,
    TransactionAggregateModel,
    TransactionSourceIdentityModel,
)


def journal_transaction_relation(*, known_at=None):
    journal, transaction = JournalEntryModel, TransactionAggregateModel
    successor = aliased(journal, name="successor_revision")
    identity = TransactionSourceIdentityModel
    primary = (
        select(
            PostingModel.account_id,
            PostingModel.amount_signed,
            PostingModel.currency,
            PostingModel.category_snapshot,
        )
        .where(
            PostingModel.journal_entry_id == journal.id,
            PostingModel.ledger_id == journal.ledger_id,
            PostingModel.posting_role.in_(("source", "settlement", "primary")),
        )
        .order_by(
            case(
                (PostingModel.posting_role == "source", 0),
                (PostingModel.posting_role == "settlement", 1),
                else_=2,
            )
        )
        .limit(1)
        .lateral("source_posting")
    )
    destination = aliased(PostingModel, name="destination_posting")
    active = journal.status == "posted"
    if known_at is not None:
        active = and_(
            journal.created_at <= known_at,
            # A superseded version remains active until its successor exists,
            # including older revisions written with two separate timestamps.
            or_(journal.status != "voided", journal.status_changed_at > known_at),
            ~select(successor.id)
            .where(
                successor.ledger_id == journal.ledger_id,
                successor.supersedes_journal_entry_id == journal.id,
                successor.created_at <= known_at,
            )
            .correlate(journal)
            .exists(),
        )
    identity_join = and_(
        identity.ledger_id == transaction.ledger_id,
        identity.transaction_id == transaction.id,
        identity.is_primary.is_(True),
    )
    return (
        select(
            transaction.id,
            transaction.ledger_id,
            primary.c.account_id,
            destination.account_id.label("counter_account_id"),
            journal.primary_category_id.label("category_id"),
            primary.c.category_snapshot,
            journal.id.label("journal_entry_id"),
            journal.entry_kind,
            func.abs(primary.c.amount_signed, type_=primary.c.amount_signed.type).label(
                "amount"
            ),
            primary.c.currency,
            case(
                (journal.entry_kind == "income", "income"),
                (
                    journal.entry_kind.in_(
                        ("transfer", "fx_exchange", "reconciliation")
                    ),
                    "transfer",
                ),
                else_="expense",
            ).label("type"),
            journal.occurred_at.label("date"),
            journal.description,
            journal.notes,
            journal.tags,
            journal.external_ref,
            func.coalesce(identity.provider, "transaction", type_=String).label(
                "source_type"
            ),
            func.coalesce(
                identity.entity_id, cast(transaction.id, String), type_=String
            ).label("source_id"),
            transaction.idempotency_key,
            journal.exclude_from_budget,
            journal.exclude_from_ei,
            transaction.created_at,
            journal.created_at.label("recorded_at"),
        )
        .select_from(transaction)
        .join(
            journal,
            and_(
                journal.transaction_id == transaction.id,
                journal.ledger_id == transaction.ledger_id,
                active,
            ),
        )
        .join(primary, onclause=true())
        .outerjoin(
            destination,
            and_(
                destination.journal_entry_id == journal.id,
                destination.ledger_id == journal.ledger_id,
                destination.posting_role == "destination",
            ),
        )
        .outerjoin(identity, identity_join)
        .subquery("recorded_transactions")
    )
