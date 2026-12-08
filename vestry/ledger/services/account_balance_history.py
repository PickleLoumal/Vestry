"""Bounded native-currency account history from the canonical posting basis."""

from calendar import monthrange
from datetime import date, timedelta
from decimal import Decimal

from vestry.ledger.currencies import quantize_currency_amount
from vestry.ledger.services.account_balance import compute_account_balance_series
from vestry.ledger.services.balance_coverage import account_history_starts
from vestry.ledger.services.installment_exposure import (
    compute_credit_card_current_balance,
    load_installment_exposure_series,
)


def history_dates(start: date, end: date, *, monthly: bool = False) -> list[date]:
    """Choose actual month closes or the bounded observation dates for a chart."""
    if monthly:
        dates = []
        while start <= end:
            close = min(end, start.replace(day=monthrange(start.year, start.month)[1]))
            dates.append(close)
            if close == end:
                break
            start = close + timedelta(days=1)
        return dates
    days = (end - start).days
    if days < 0:
        return []
    count = min(days, 366)
    if count == 0:
        return [start]
    return [start + timedelta(days=days * i // count) for i in range(count + 1)]


async def read_account_balance_history(*, session, account, start, end, fx, monthly=False):
    starts = await account_history_starts(session, account.ledger_id)
    covered_from = account.opening_balance_as_of or starts.get(account.id)
    dates = (
        history_dates(max(start or covered_from, covered_from), end, monthly=monthly)
        if covered_from
        else []
    )
    balances = await compute_account_balance_series(
        session=session,
        ledger_id=account.ledger_id,
        accounts=[account],
        as_of_dates=dates,
    )
    exposures = await load_installment_exposure_series(
        session=session,
        ledger_id=account.ledger_id,
        account_ids={account.id} if account.type == "credit_card" else set(),
        as_of_dates=dates,
    )
    points = []
    for day in dates:
        balance = balances[day].get(account.id)
        day_exposures = exposures.get(day, [])
        if balance is None or any(not item.history_available for item in day_exposures):
            points.append({"date": day, "balance": None})
            continue
        outstanding = Decimal("0")
        for item in day_exposures:
            amount = item.contractual_remaining_amount
            currency = item.currency or account.currency
            if currency != account.currency:
                amount *= await fx.get_rate(
                    currency,
                    account.currency,
                    as_of=day,
                    session=session,
                    ledger_id=account.ledger_id,
                )
            outstanding = quantize_currency_amount(
                outstanding + amount, account.currency
            )
        if account.type == "credit_card":
            balance = compute_credit_card_current_balance(
                ledger_balance=balance,
                installment_outstanding_amount=outstanding,
                currency=account.currency,
            )
        points.append(
            {
                "date": day,
                "balance": quantize_currency_amount(balance, account.currency),
            }
        )
    if monthly:
        previous = None
        for point in points:
            balance = point["balance"]
            point["change"] = (
                balance - previous if balance is not None and previous is not None else None
            )
            previous = balance
    return {
        "account_id": str(account.id),
        "currency": account.currency,
        "covered_from": covered_from,
        "points": points,
    }
