"""Balance changes, not investment returns, from canonical account snapshots."""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal


@dataclass(frozen=True, slots=True)
class AccountBalanceChanges:
    as_of: date
    currency: str
    since: date | None
    today_amount: Decimal | None
    today_percent: Decimal | None
    all_time_amount: Decimal
    all_time_percent: Decimal | None


def account_balance_changes(
    *,
    current: Decimal,
    previous: Decimal | None,
    opening: Decimal,
    currency: str,
    as_of: date,
    since: date | None,
) -> AccountBalanceChanges:
    """Percent = signed balance change / absolute baseline * 100.

    A missing prior-day snapshot is unknown, not zero. All-time means since
    the recorded opening balance, not a fabricated pre-import account history.
    """
    today = None if previous is None else current - previous
    total = current - opening
    return AccountBalanceChanges(
        as_of=as_of,
        currency=currency,
        since=since,
        today_amount=today,
        today_percent=(
            today / abs(previous) * 100 if previous and today is not None else None
        ),
        all_time_amount=total,
        all_time_percent=total / abs(opening) * 100 if opening else None,
    )
