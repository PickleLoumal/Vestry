from __future__ import annotations

import json
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from typer.testing import CliRunner

from vestry.cli import ledgers
from vestry.ledger.models import LedgerModel
from vestry.ledger.tenancy import ledger_owner_scope


@pytest.fixture
def ledger_session(monkeypatch):
    row = LedgerModel(
        id=uuid4(), name="Primary", reporting_currency="HKD", owner_user_id="owner-a"
    )
    session = SimpleNamespace(
        execute=AsyncMock(
            return_value=SimpleNamespace(
                scalars=lambda: SimpleNamespace(all=lambda: [row])
            )
        ),
        get=AsyncMock(return_value=row),
        flush=AsyncMock(),
    )

    @asynccontextmanager
    async def scope():
        yield session

    monkeypatch.setattr("vestry.ledger.repositories.ledger.session_scope", scope)
    monkeypatch.setattr("vestry.cli._runner.initialize_ledger_engine", AsyncMock())
    return row, session


@pytest.mark.parametrize("ledger_id", ["", " \t ", "not-a-uuid", str(uuid4())])
@pytest.mark.parametrize("command", ["get", "update"])
def test_explicit_invalid_ledger_never_selects_owner_default(
    ledger_session, ledger_id, command
):
    row, session = ledger_session
    args = [command, ledger_id]
    if command == "update":
        args += ["--name", "Changed", "--reporting-currency", "USD"]

    with ledger_owner_scope("owner-a"):
        result = CliRunner().invoke(ledgers.app, args)

    assert result.exit_code == 1, result.output
    assert json.loads(result.output) == {"error": "Ledger not found."}
    assert (row.name, row.reporting_currency) == ("Primary", "HKD")
    session.get.assert_not_awaited()
    session.flush.assert_not_awaited()


@pytest.mark.parametrize("command", ["get", "update"])
def test_explicit_matching_ledger_remains_accessible(ledger_session, command):
    row, session = ledger_session
    args = [command, str(row.id)]
    if command == "update":
        args += ["--name", "Changed", "--reporting-currency", "usd"]

    with ledger_owner_scope("owner-a"):
        result = CliRunner().invoke(ledgers.app, args)

    assert result.exit_code == 0, result.output
    assert json.loads(result.output)["id"] == str(row.id)
    if command == "update":
        assert (row.name, row.reporting_currency) == ("Changed", "USD")
        session.flush.assert_awaited_once()
    else:
        assert (row.name, row.reporting_currency) == ("Primary", "HKD")
        session.flush.assert_not_awaited()
