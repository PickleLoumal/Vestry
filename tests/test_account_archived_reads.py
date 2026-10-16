"""Archive filters belong to lists, not historical account reads."""

from contextlib import asynccontextmanager
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from sqlalchemy.dialects import postgresql

from tests.support.analysis_runtime import CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
from vestry.ledger.repositories.account import LedgerAccountRepository


@pytest.mark.asyncio
@pytest.mark.parametrize("read", ["detail", "preview", "activity"])
async def test_historical_reads_keep_owner_scope_without_archive_filter(
    monkeypatch, read
):
    account_id, owner_id = str(uuid4()), str(uuid4())
    session = AsyncMock()
    result = MagicMock()
    result.scalars.return_value.first.return_value = None
    session.execute.return_value = result
    session.scalar.return_value = None

    @asynccontextmanager
    async def session_scope():
        yield session

    monkeypatch.setattr(
        "vestry.ledger.repositories.account.session_scope", session_scope
    )
    repo = LedgerAccountRepository(
        owner_user_id=owner_id,
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
    )
    if read == "detail":
        assert await repo.get_account_by_id(account_id, archived=None) is None
    elif read == "preview":
        assert await repo.get_account_preview(account_id) is None
    else:
        with pytest.raises(ValueError, match="Account not found"):
            await repo.get_activity_summary(account_id)
    call = session.scalar.call_args if read == "activity" else session.execute.call_args
    sql = str(
        call.args[0].compile(
            dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}
        )
    )
    where = sql.split("WHERE", 1)[1]
    assert f"accounts.id = '{account_id}'" in where
    assert f"ledgers.owner_user_id = '{owner_id}'" in where
    assert "accounts.archived_at IS" not in where
    assert "accounts.is_system IS false" in where
