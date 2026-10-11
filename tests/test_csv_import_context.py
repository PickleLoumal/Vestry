from __future__ import annotations

from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from vestry.imports import context as context_module


def _install_session(monkeypatch, ledger, *, accounts=()):
    session = SimpleNamespace(
        execute=AsyncMock(
            side_effect=[
                SimpleNamespace(one_or_none=lambda: ledger),
                SimpleNamespace(all=lambda: accounts),
                SimpleNamespace(all=lambda: []),
                SimpleNamespace(all=lambda: []),
            ]
        )
    )

    @asynccontextmanager
    async def session_scope():
        yield session

    monkeypatch.setattr(context_module, "session_scope", session_scope)
    return session


@pytest.mark.parametrize(
    "ledger",
    [
        None,
        SimpleNamespace(owner_user_id="another-owner", reporting_currency="HKD"),
        SimpleNamespace(owner_user_id=None, reporting_currency="HKD"),
    ],
    ids=["missing", "another-owner", "unowned"],
)
async def test_context_rejects_unowned_or_foreign_ledger_before_loading_data(
    monkeypatch, ledger
) -> None:
    ledger_id = uuid4()
    session = _install_session(monkeypatch, ledger)

    with pytest.raises(KeyError) as exc_info:
        await context_module.load_csv_import_analysis_context("owner-a", ledger_id)

    assert exc_info.value.args == (ledger_id,)
    session.execute.assert_awaited_once()


async def test_context_loads_matching_owners_account_identity(monkeypatch) -> None:
    account_id = uuid4()
    session = _install_session(
        monkeypatch,
        SimpleNamespace(owner_user_id="owner-a", reporting_currency="hkd"),
        accounts=[
            SimpleNamespace(
                id=account_id,
                name="Savings",
                currency="HKD",
                type="asset",
                card_last4="0123",
            )
        ],
    )

    context = await context_module.load_csv_import_analysis_context("owner-a", uuid4())

    assert context.default_currency == "HKD"
    assert len(context.accounts) == 1
    assert context.accounts[0].account_id == str(account_id)
    assert context.accounts[0].name == "Savings"
    assert context.accounts[0].card_last4 == "0123"
    assert context.categories == context.transactions == ()
    assert session.execute.await_count == 4
