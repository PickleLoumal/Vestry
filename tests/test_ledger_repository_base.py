from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from vestry.ledger.repositories.base import LedgerRepositoryBase


@pytest.mark.asyncio
async def test_explicit_missing_ledger_does_not_fall_back_to_another_ledger() -> None:
    requested_ledger_id = uuid4()
    session = SimpleNamespace(scalar=AsyncMock(return_value=None))
    repo = LedgerRepositoryBase(
        ledger_id=str(requested_ledger_id),
        owner_user_id="owner-a",
    )

    with pytest.raises(ValueError, match=r"^Ledger not found$"):
        await repo._resolve_ledger_id(session)

    session.scalar.assert_awaited_once()


@pytest.mark.asyncio
async def test_implicit_ledger_resolution_keeps_singleton_fallback() -> None:
    existing_ledger_id = uuid4()
    session = SimpleNamespace(
        scalar=AsyncMock(return_value=SimpleNamespace(id=existing_ledger_id))
    )
    repo = LedgerRepositoryBase(owner_user_id="owner-a")

    resolved = await repo._resolve_ledger_id(session)

    assert resolved == existing_ledger_id
    session.scalar.assert_awaited_once()
