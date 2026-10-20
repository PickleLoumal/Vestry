from contextlib import asynccontextmanager
from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from vestry.ledger.repositories import account as module
from vestry.ledger.repositories.fx import MissingFxRatesError


@pytest.mark.parametrize('missing', [False, True])
async def test_account_list_releases_read_connection_before_fx(monkeypatch, missing):
    ledger_id = uuid4()
    accounts = [SimpleNamespace(id=uuid4(), currency='JPY') for _ in range(2)]
    session = SimpleNamespace(execute=AsyncMock(return_value=SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: accounts))))
    active = False

    @asynccontextmanager
    async def scope():
        nonlocal active
        active = True
        try:
            yield session
        finally:
            active = False

    monkeypatch.setattr(module, 'session_scope', scope)
    monkeypatch.setattr(module, 'load_reporting_currency', AsyncMock(return_value='HKD'))
    monkeypatch.setattr(module, 'ledger_business_date', lambda: date(2026, 10, 19))
    repo = module.LedgerAccountRepository(ledger_id=str(ledger_id), owner_user_id='owner', market_data_provider=object())
    monkeypatch.setattr(repo, '_resolve_ledger_id', AsyncMock(return_value=ledger_id))
    for name in ('_purchase_counts_for_accounts_batch', '_statement_summary_for_accounts_batch', '_last_activity_date_by_account_ids', '_managed_goal_ids_by_account_ids'):
        monkeypatch.setattr(repo, name, AsyncMock(return_value={}))
    monkeypatch.setattr(repo, '_balance_views_for_accounts_batch', AsyncMock(return_value={account.id: object() for account in accounts}))
    monkeypatch.setattr(repo, '_to_account_dict', lambda account, _view, **kwargs: {'id': str(account.id), 'currency_code': account.currency, 'current_balance': Decimal('100')})

    async def get_rate(_self, base, quote, **kwargs):
        assert not active, 'external FX must not retain the account read connection'
        assert (base, quote) == ('JPY', 'HKD')
        assert kwargs == {'as_of': date(2026, 10, 19), 'ledger_id': ledger_id}
        if missing:
            raise MissingFxRatesError([{'from': base, 'to': quote}])
        return Decimal('0.05')

    monkeypatch.setattr(module.LedgerFxService, 'get_rate', get_rate)
    if missing:
        with pytest.raises(MissingFxRatesError):
            await repo.list_accounts()
    else:
        result = await repo.list_accounts()
        assert [row['current_balance_reporting'] for row in result] == [Decimal('5.00'), Decimal('5.00')]
        assert all(row['reporting_currency'] == 'HKD' for row in result)
