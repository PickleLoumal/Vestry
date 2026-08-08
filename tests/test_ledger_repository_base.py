from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from vestry.ledger.repositories.base import (
    AmbiguousLedgerStateError,
    LedgerRepositoryBase,
)


def _result(rows: list[object]) -> SimpleNamespace:
    return SimpleNamespace(
        scalars=lambda: SimpleNamespace(all=lambda: rows),
    )


@pytest.mark.asyncio
async def test_explicit_missing_ledger_does_not_fall_back_to_another_ledger() -> None:
    requested_ledger_id = uuid4()
    session = SimpleNamespace(execute=AsyncMock(return_value=_result([])))
    repo = LedgerRepositoryBase(
        ledger_id=str(requested_ledger_id),
        owner_user_id="owner-a",
    )

    with pytest.raises(ValueError, match=r"^Ledger not found$"):
        await repo._resolve_ledger_id(session)

    session.execute.assert_awaited_once()


@pytest.mark.asyncio
async def test_implicit_ledger_resolution_keeps_singleton_fallback() -> None:
    existing_ledger_id = uuid4()
    session = SimpleNamespace(
        execute=AsyncMock(
            return_value=_result([SimpleNamespace(id=existing_ledger_id)])
        )
    )
    repo = LedgerRepositoryBase(owner_user_id="owner-a")

    resolved = await repo._resolve_ledger_id(session)

    assert resolved == existing_ledger_id
    session.execute.assert_awaited_once()


@pytest.mark.asyncio
async def test_implicit_ledger_resolution_rejects_owner_multiplicity() -> None:
    session = SimpleNamespace(
        execute=AsyncMock(
            return_value=_result(
                [SimpleNamespace(id=uuid4()), SimpleNamespace(id=uuid4())]
            )
        )
    )

    with pytest.raises(AmbiguousLedgerStateError, match="multiple ledgers"):
        await LedgerRepositoryBase(owner_user_id="owner-a")._resolve_ledger_id(session)


@pytest.mark.asyncio
async def test_all_sentinel_is_not_a_ledger_identity() -> None:
    session = SimpleNamespace(execute=AsyncMock())

    with pytest.raises(ValueError, match="not a ledger identity"):
        await LedgerRepositoryBase(
            ledger_id="all", owner_user_id="owner-a"
        )._resolve_ledger_id(session)

    session.execute.assert_not_awaited()


@pytest.mark.asyncio
async def test_concurrent_singleton_creation_reloads_winning_ledger() -> None:
    winning_ledger_id = uuid4()
    session = SimpleNamespace(
        execute=AsyncMock(
            side_effect=[
                _result([]),
                _result([SimpleNamespace(id=winning_ledger_id)]),
            ]
        ),
        scalar=AsyncMock(return_value=None),
    )

    resolved = await LedgerRepositoryBase(
        owner_user_id="owner-a"
    )._resolve_ledger_id(session)

    assert resolved == winning_ledger_id
    session.scalar.assert_awaited_once()
    assert session.execute.await_count == 2
