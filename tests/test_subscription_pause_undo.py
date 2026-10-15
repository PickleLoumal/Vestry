from contextlib import asynccontextmanager
from datetime import date
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest

from tests.support.analysis_runtime import CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
from vestry.ledger.repositories import subscription as module


@pytest.mark.asyncio
async def test_same_day_pause_undo_preserves_schedule_and_checks_version(monkeypatch):
    today = date(2026, 10, 15)
    row = SimpleNamespace(id=uuid4(), version=8, category_id=None)
    pause = SimpleNamespace(paused_from=today, resumed_on=None)
    session = SimpleNamespace(
        execute=AsyncMock(
            side_effect=[
                Mock(scalar_one_or_none=Mock(return_value=row)),
                Mock(scalar_one_or_none=Mock(return_value=pause)),
            ]
        ),
        flush=AsyncMock(),
    )

    @asynccontextmanager
    async def scope():
        yield session

    monkeypatch.setattr(module, "session_scope", scope)
    repo = module.LedgerSubscriptionRepository(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    repo._resolve_ledger_id = AsyncMock(return_value=uuid4())
    repo._apply_metadata_patch = AsyncMock()
    repo._replace_schedule = AsyncMock()
    repo._serialize = AsyncMock(return_value={"active": True, "version": 9})
    result = await repo.update(
        str(row.id), expected_version=8, as_of=today, active=True
    )
    assert result["active"]
    assert pause.resumed_on == today
    repo._replace_schedule.assert_not_awaited()
    assert row.version == 9
    with pytest.raises(module.StaleSubscriptionVersionError):
        repo._assert_version(row, 8)
