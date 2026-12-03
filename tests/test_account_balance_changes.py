from contextlib import asynccontextmanager
from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from vestry.ledger.services.account_balance_changes import account_balance_changes
from vestry.presentation.routers.accounts import _account_response_from_dict


@pytest.mark.parametrize(
    "current,previous,opening,today,total,today_pct,total_pct",
    [
        ("120", "100", "80", "20", "40", "20", "50"),
        ("-120", "-100", "-80", "-20", "-40", "-20", "-50"),
        ("0", "0", "0", "0", "0", None, None),
        ("1.2345", None, "1.2000", None, "0.0345", None, "2.875"),
    ],
)
def test_changes_keep_exact_values_and_unknown_baselines(
    current, previous, opening, today, total, today_pct, total_pct
):
    changes = account_balance_changes(
        current=Decimal(current),
        previous=None if previous is None else Decimal(previous),
        opening=Decimal(opening),
        currency="CLF",
        as_of=date(2026, 9, 5),
        since=date(2026, 8, 1),
    )
    assert changes.today_amount == (None if today is None else Decimal(today))
    assert changes.all_time_amount == Decimal(total)
    assert changes.today_percent == (None if today_pct is None else Decimal(today_pct))
    assert changes.all_time_percent == (
        None if total_pct is None else Decimal(total_pct)
    )


def test_account_wire_keeps_change_scope_and_decimal_values():
    response = _account_response_from_dict(
        {
            "id": "cash",
            "name": "Cash",
            "type": "asset",
            "is_liquid": True,
            "currency_code": "HKD",
            "current_balance": Decimal("120.25"),
            "balance_changes": {
                "as_of": date(2026, 9, 5),
                "currency": "HKD",
                "since": date(2026, 8, 1),
                "today_amount": Decimal("-1.25"),
                "today_percent": Decimal("-1.03"),
                "all_time_amount": Decimal("20.25"),
                "all_time_percent": Decimal("20.25"),
            },
        }
    ).model_dump(mode="json")
    assert response["balance_changes"] == {
        "as_of": "2026-09-05",
        "currency": "HKD",
        "since": "2026-08-01",
        "today_amount": -1.25,
        "today_percent": -1.03,
        "all_time_amount": 20.25,
        "all_time_percent": 20.25,
    }


@pytest.mark.asyncio
@pytest.mark.parametrize("opening_day", [1, 5])
async def test_list_changes_use_two_batched_canonical_snapshots(
    monkeypatch, opening_day
):
    from vestry.ledger.models import AccountModel
    from vestry.ledger.repositories.account import LedgerAccountRepository
    from vestry.ledger.services.account_balance_view import AccountBalanceView

    ledger_id = uuid4()
    account = AccountModel(
        id=uuid4(),
        ledger_id=ledger_id,
        name="Card",
        type="credit_card",
        currency="HKD",
        opening_balance=Decimal("-80"),
        opening_balance_as_of=date(2026, 9, opening_day),
        include_in_net_worth=True,
        is_system=False,
        card_network="visa",
    )
    account.credit_card_profile = None
    session = SimpleNamespace(
        execute=AsyncMock(
            return_value=SimpleNamespace(
                scalars=lambda: SimpleNamespace(all=lambda: [account])
            )
        )
    )

    @asynccontextmanager
    async def fake_session():
        yield session

    from tests.support.analysis_runtime import CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER

    repo = LedgerAccountRepository(
        ledger_id=str(ledger_id),
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
    )
    monkeypatch.setattr(
        "vestry.ledger.repositories.account.session_scope", fake_session
    )
    monkeypatch.setattr(
        "vestry.ledger.repositories.account.ledger_business_date",
        lambda: date(2026, 9, 5),
    )
    monkeypatch.setattr(
        "vestry.ledger.repositories.account.load_reporting_currency",
        AsyncMock(return_value="HKD"),
    )
    monkeypatch.setattr(repo, "_resolve_ledger_id", AsyncMock(return_value=ledger_id))
    for name in (
        "_purchase_counts_for_accounts_batch",
        "_statement_summary_for_accounts_batch",
        "_last_activity_date_by_account_ids",
        "_managed_goal_ids_by_account_ids",
    ):
        monkeypatch.setattr(repo, name, AsyncMock(return_value={}))
    snapshots = AsyncMock(
        side_effect=[
            {
                account.id: AccountBalanceView(
                    Decimal("-100"), Decimal("20"), Decimal("-120")
                )
            },
            {
                account.id: AccountBalanceView(
                    Decimal("-90"), Decimal("10"), Decimal("-100")
                )
            },
        ]
    )
    monkeypatch.setattr(repo, "_balance_views_for_accounts_batch", snapshots)

    rows = await repo.list_accounts(include_balance_changes=True)

    assert [call.kwargs["as_of"] for call in snapshots.await_args_list] == [
        date(2026, 9, 5),
        date(2026, 9, 4),
    ]
    assert all(call.args[1] == [account] for call in snapshots.await_args_list)
    assert rows[0]["current_balance"] == Decimal("-120")
    changes = rows[0]["balance_changes"]
    assert changes["all_time_amount"] == Decimal("-40")
    assert changes["today_amount"] == (Decimal("-20") if opening_day == 1 else None)
    assert changes["today_percent"] == (Decimal("-20") if opening_day == 1 else None)
