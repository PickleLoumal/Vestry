from datetime import date
from decimal import Decimal
from types import SimpleNamespace

from vestry.ledger.services.transaction_balances import balances_from_day_closes


def test_balances_use_all_same_day_postings_including_transfers_and_fees():
    account = SimpleNamespace(id="a", opening_balance_as_of=None)
    day = date(2026, 10, 15)
    # Newest first; debit values are native-account postings, not display amounts.
    rows = [
        ("fee", day, Decimal("-2")),
        ("transfer", day, Decimal("100")),
        ("expense", day, Decimal("-20")),
    ]
    result = balances_from_day_closes(account, {day: {"a": Decimal("1078")}}, rows)
    assert result == {
        "fee": Decimal("1078"),
        "transfer": Decimal("1080"),
        "expense": Decimal("980"),
    }


def test_unavailable_history_and_opening_day_do_not_invent_balances():
    opening = date(2026, 10, 15)
    before = date(2026, 10, 14)
    account = SimpleNamespace(id="a", opening_balance_as_of=opening)
    result = balances_from_day_closes(
        account,
        {opening: {"a": Decimal("100")}, before: {}},
        [("opening", opening, Decimal("20")), ("old", before, Decimal("-3"))],
    )
    assert result == {"opening": None, "old": None}


async def test_page_subset_uses_complete_native_postings_and_actor_ledger():
    from uuid import uuid4

    from vestry.ledger.services.transaction_balances import transaction_balances_after

    day = date(2026, 10, 15)
    account = SimpleNamespace(
        id=uuid4(),
        ledger_id=uuid4(),
        opening_balance=Decimal("1000"),
        opening_balance_as_of=None,
        opening_balance_recorded_at=None,
    )

    class Result:
        def __init__(self, rows):
            self.rows = rows

        def all(self):
            return self.rows

    class Session:
        def __init__(self):
            self.statements = []

        async def execute(self, statement):
            self.statements.append(statement)
            if len(self.statements) == 1:
                return Result(
                    [
                        (account.id, day, Decimal("-20")),
                        (account.id, day, Decimal("100")),
                    ]
                )
            return Result(
                [("later", day, Decimal("100")), ("page-row", day, Decimal("-20"))]
            )

    session = Session()
    result = await transaction_balances_after(
        session=session,
        account=account,
        transactions=[SimpleNamespace(date=day, journal_entry_id="page-row")],
    )
    assert result["page-row"] == Decimal("980")
    assert result["later"] == Decimal("1080")
    for statement in session.statements:
        values = statement.compile().params.values()
        assert account.ledger_id in values
        assert "posted" in values
