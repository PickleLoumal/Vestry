from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest

from vestry.ledger.models import AccountModel
from vestry.ledger.repositories.piggy_bank import LedgerPiggyBankRepository


@pytest.mark.asyncio
async def test_ensure_accounts_not_used_raises_with_other_goal() -> None:
    ledger_id = uuid4()
    acc = AccountModel(
        id=uuid4(),
        ledger_id=ledger_id,
        name="Checking",
        type="asset",
        currency="HKD",
    )
    session = AsyncMock()
    result = MagicMock()
    result.all = MagicMock(return_value=[("Checking", "Vacation")])
    session.execute = AsyncMock(return_value=result)

    repo = LedgerPiggyBankRepository()
    with pytest.raises(ValueError, match="one savings goal"):
        await repo._ensure_accounts_not_used_by_other_goals(
            session,
            ledger_id,
            [acc],
            exclude_piggy_bank_id=None,
        )


@pytest.mark.asyncio
async def test_ensure_accounts_ignores_current_goal_when_excluded() -> None:
    ledger_id = uuid4()
    pid = uuid4()
    acc = AccountModel(
        id=uuid4(),
        ledger_id=ledger_id,
        name="Checking",
        type="asset",
        currency="HKD",
    )
    session = AsyncMock()
    result = MagicMock()
    result.all = MagicMock(return_value=[])
    session.execute = AsyncMock(return_value=result)

    repo = LedgerPiggyBankRepository()
    await repo._ensure_accounts_not_used_by_other_goals(
        session,
        ledger_id,
        [acc],
        exclude_piggy_bank_id=pid,
    )
    session.execute.assert_awaited_once()
