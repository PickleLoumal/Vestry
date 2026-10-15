from datetime import UTC, date, datetime
from decimal import Decimal
from types import SimpleNamespace

from vestry.ledger.services.balance_coverage import position_coverage


def account(aid, opening, archived=None):
    return SimpleNamespace(
        id=aid,
        include_in_net_worth=True,
        opening_balance_as_of=opening,
        archived_at=archived,
    )


def test_imported_activity_without_position_is_unknown_not_zero():
    accounts = [account("late", date(2026, 2, 1))]
    result = position_coverage(
        accounts, {}, {"late": date(2024, 5, 1)}, date(2025, 1, 31)
    )
    assert result["availability"] == "unavailable"
    assert result["missing_account_ids"] == ["late"]


def test_covered_zero_is_available_and_archived_account_does_not_create_a_gap():
    accounts = [
        account("zero", date(2024, 1, 1)),
        account("archived", date(2026, 2, 1), datetime(2025, 1, 1, tzinfo=UTC)),
    ]
    result = position_coverage(
        accounts,
        {"zero": Decimal(0)},
        {"archived": date(2024, 5, 1)},
        date(2025, 1, 31),
    )
    assert result["availability"] == "available"
