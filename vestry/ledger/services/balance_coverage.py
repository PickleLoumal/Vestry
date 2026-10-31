"""Coverage is a property of the posting basis, not a zero-valued position."""

from datetime import date

from sqlalchemy import func, select

from vestry.ledger.business_date import ledger_business_date
from vestry.ledger.models import JournalEntryModel, PostingModel
from vestry.query_session import read_source


async def account_history_starts(session, ledger_id):
    async def load():
        result = await session.execute(
            select(PostingModel.account_id, func.min(JournalEntryModel.occurred_at))
            .join(
                JournalEntryModel, PostingModel.journal_entry_id == JournalEntryModel.id
            )
            .where(
                PostingModel.ledger_id == ledger_id,
                JournalEntryModel.ledger_id == ledger_id,
                JournalEntryModel.status == "posted",
            )
            .group_by(PostingModel.account_id)
        )
        return tuple(result.all())

    rows, _ = await read_source(("account_history_starts", ledger_id), load)
    return dict(rows)


def position_coverage(accounts, balances, first_activity, as_of: date, exposures=()):
    relevant = [
        a
        for a in accounts
        if a.include_in_net_worth
        and (a.archived_at is None or ledger_business_date(a.archived_at) > as_of)
    ]
    missing = [
        str(a.id)
        for a in relevant
        if a.id not in balances and first_activity.get(a.id, date.max) <= as_of
    ]
    unavailable_plans = [
        str(e.installment_id) for e in exposures if not e.history_available
    ]
    present = any(a.id in balances for a in relevant)
    available = present and not missing and not unavailable_plans
    return {
        "availability": "available" if available else "unavailable",
        "reason": None
        if available
        else (
            "installment_history_incomplete"
            if unavailable_plans
            else "account_history_incomplete"
            if missing
            else "no_covered_positions"
        ),
        "as_of": as_of.isoformat(),
        "covered_from": min(
            (a.opening_balance_as_of for a in relevant if a.opening_balance_as_of),
            default=None,
        ),
        "missing_account_ids": missing,
        "missing_installment_ids": unavailable_plans,
    }
