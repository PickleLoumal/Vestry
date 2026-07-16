from __future__ import annotations

from contextlib import asynccontextmanager
from types import SimpleNamespace
from uuid import uuid4

import pytest
from typer.testing import CliRunner

from vestry.application.admin import reset_ledger
from vestry.cli import reset_ledger as cli_reset_ledger


@pytest.mark.asyncio
async def test_reset_deletes_only_rows_from_the_explicit_ledger() -> None:
    ledger_id = uuid4()

    class _Session:
        def __init__(self) -> None:
            self.statements = []

        async def execute(self, statement):
            self.statements.append(statement)
            return SimpleNamespace(rowcount=0)

    session = _Session()

    counts = await reset_ledger._delete_ledger_contents(
        session,
        ledger_id=ledger_id,
    )

    assert "ledgers" not in counts
    assert "credit_card_profiles" in counts
    assert "credit_card_statement_payments" in counts
    assert session.statements
    compiled_statements = [
        str(statement.compile(compile_kwargs={"literal_binds": True}))
        for statement in session.statements
    ]
    assert any(
        statement.startswith("UPDATE accounts SET linked_account_id")
        for statement in compiled_statements
    )
    assert any(
        statement.startswith("UPDATE categories SET parent_id")
        for statement in compiled_statements
    )
    for compiled in compiled_statements:
        assert "ledger_id" in compiled
        assert ledger_id.hex in compiled


@pytest.mark.asyncio
async def test_legacy_cli_global_nuke_is_disabled() -> None:
    class _Session:
        async def execute(self, _statement):
            raise AssertionError("disabled global nuke must not execute SQL")

    with pytest.raises(RuntimeError, match="disabled"):
        await cli_reset_ledger._nuke_all(_Session())


def test_cli_reset_forwards_explicit_tenant_scope(monkeypatch, tmp_path) -> None:
    csv_path = tmp_path / "cookie.csv"
    csv_path.write_text("header\n", encoding="utf-8")
    ledger_id = uuid4()
    captured = {}

    async def _fake_run_scoped_reset(
        path,
        *,
        apply: bool,
        owner_user_id: str,
        ledger_id: str,
    ):
        captured.update(
            {
                "path": path,
                "apply": apply,
                "owner_user_id": owner_user_id,
                "ledger_id": ledger_id,
            }
        )
        return {"dry_run": False}

    monkeypatch.setattr(
        cli_reset_ledger.settings,
        "admin_destructive_reset_enabled",
        True,
        raising=False,
    )
    monkeypatch.setattr(
        cli_reset_ledger,
        "_run_scoped_reset",
        _fake_run_scoped_reset,
        raising=False,
    )

    result = CliRunner().invoke(
        cli_reset_ledger.app,
        [
            str(csv_path),
            "--owner-user-id",
            "owner-1",
            "--ledger-id",
            str(ledger_id),
            "--apply",
            "--yes",
        ],
    )

    assert result.exit_code == 0, result.output
    assert captured == {
        "path": csv_path,
        "apply": True,
        "owner_user_id": "owner-1",
        "ledger_id": str(ledger_id),
    }


@pytest.mark.asyncio
async def test_reset_rejects_a_ledger_not_owned_by_the_explicit_user(
    monkeypatch,
    tmp_path,
) -> None:
    ledger_id = uuid4()
    csv_path = tmp_path / "cookie.csv"
    csv_path.write_text("no matching header\n", encoding="utf-8")

    async def _initialize():
        return None

    class _Session:
        async def scalar(self, statement):
            compiled = str(statement.compile(compile_kwargs={"literal_binds": True}))
            assert "ledgers.owner_user_id" in compiled
            assert ledger_id.hex in compiled
            return None

        async def execute(self, _statement):
            raise AssertionError("ownership failure must stop before deletion")

    @asynccontextmanager
    async def _session_scope():
        yield _Session()

    monkeypatch.setattr(reset_ledger, "initialize_ledger_engine", _initialize)
    monkeypatch.setattr(reset_ledger, "session_scope", _session_scope)
    monkeypatch.setattr(
        reset_ledger.settings,
        "admin_destructive_reset_enabled",
        True,
        raising=False,
    )

    with pytest.raises(ValueError, match="Ledger not found for owner"):
        await reset_ledger.reset_from_cookie_csv(
            csv_path,
            apply=True,
            owner_user_id="owner-1",
            ledger_id=str(ledger_id),
        )


@pytest.mark.asyncio
async def test_reset_service_refuses_apply_when_emergency_switch_is_off(
    monkeypatch,
    tmp_path,
) -> None:
    csv_path = tmp_path / "cookie.csv"
    csv_path.write_text("header\n", encoding="utf-8")
    monkeypatch.setattr(
        reset_ledger.settings,
        "admin_destructive_reset_enabled",
        False,
        raising=False,
    )

    async def _unexpected_initialize():
        raise AssertionError("disabled apply must stop before database access")

    monkeypatch.setattr(
        reset_ledger,
        "initialize_ledger_engine",
        _unexpected_initialize,
    )

    with pytest.raises(PermissionError, match="disabled"):
        await reset_ledger.reset_from_cookie_csv(
            csv_path,
            apply=True,
            owner_user_id="owner-1",
            ledger_id=str(uuid4()),
        )
