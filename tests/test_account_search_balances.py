"""Search uses the canonical balance calculation for only the selected accounts."""

from contextlib import asynccontextmanager
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

from sqlalchemy.dialects import postgresql

from vestry.ledger.repositories import account as module
from vestry.ledger.services.account_balance_view import AccountBalanceView


async def test_selected_balance_read_is_scoped_and_skips_overview_analytics(
    monkeypatch,
):
    ledger_id, account_id = uuid4(), uuid4()
    account = SimpleNamespace(id=account_id, currency="HKD")
    session = SimpleNamespace(
        execute=AsyncMock(return_value=SimpleNamespace(scalars=lambda: [account]))
    )

    @asynccontextmanager
    async def scope():
        yield session

    monkeypatch.setattr(module, "session_scope", scope)
    repository = module.LedgerAccountRepository(
        ledger_id=str(ledger_id), owner_user_id="owner", market_data_provider=object()
    )
    monkeypatch.setattr(
        repository, "_resolve_ledger_id", AsyncMock(return_value=ledger_id)
    )
    balances = AsyncMock(
        return_value={
            account_id: AccountBalanceView(
                ledger_balance=Decimal("-100"),
                installment_outstanding_amount=Decimal("20"),
                current_balance=Decimal("-120"),
            )
        }
    )
    monkeypatch.setattr(repository, "_balance_views_for_accounts_batch", balances)
    for name in (
        "list_accounts",
        "_statement_summary_for_accounts_batch",
        "_purchase_counts_for_accounts_batch",
    ):
        monkeypatch.setattr(
            repository, name, AsyncMock(side_effect=AssertionError("overview read"))
        )

    assert await repository.get_account_balances(
        [str(account_id), str(account_id)]
    ) == [
        {
            "id": str(account_id),
            "current_balance": Decimal("-120"),
            "currency_code": "HKD",
        }
    ]
    balances.assert_awaited_once_with(session, [account])
    statement = session.execute.call_args.args[0].compile(dialect=postgresql.dialect())
    sql = str(statement)
    assert "accounts.ledger_id =" in sql and "ledgers.owner_user_id =" in sql
    assert "accounts.id IN" in sql and "accounts.archived_at IS NULL" in sql
    assert [account_id] in statement.params.values()
    assert "owner" in statement.params.values()
    session.execute.reset_mock()
    assert await repository.get_account_balances([]) == []
    session.execute.assert_not_awaited()
