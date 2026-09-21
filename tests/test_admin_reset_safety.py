from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest
from typer.testing import CliRunner

from tests.support.analysis_runtime import CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
from vestry.application.admin import reset_ledger
from vestry.cli import reset_ledger as cli_reset_ledger
from vestry.ledger import maintenance


def test_proposal_revision_delete_gate_is_role_ledger_and_owner_scoped() -> None:
    migration = (
        Path(__file__).parents[1]
        / "alembic/versions/20260807_0085_canonical_transaction_aggregate.py"
    ).read_text(encoding="utf-8")
    function = migration.split(
        "CREATE OR REPLACE FUNCTION vestry_enforce_proposal_revision_append_only()",
        1,
    )[1].split("CREATE TRIGGER proposal_revisions_append_only", 1)[0]

    assert "session_user IN" in function
    assert "'vestry_migration'" in function
    assert "'vestry_ledger_maintenance'" in function
    assert "app.vestry_maintenance_purge_ledger_id" in function
    assert "JOIN proposal_groups AS proposal_group" in function
    assert "ledger.owner_user_id::text = proposal_group.actor" in function
    assert "count(*) = 1" in function
    assert "min(ledger.id::text) = purge_ledger_id" in function
    assert "proposal revisions are append-only; deletion is forbidden" in function


@pytest.mark.asyncio
async def test_maintenance_purge_uses_gate_and_fixed_canonical_order() -> None:
    ledger_id = uuid4()

    class _Session:
        def __init__(self) -> None:
            self.statements: list[tuple[object, object]] = []

        async def execute(self, statement, params=None):
            self.statements.append((statement, params))
            return SimpleNamespace(rowcount=0, scalar_one=lambda: 0)

    session = _Session()

    counts = await maintenance.purge_ledger_contents(
        session,
        ledger_id=ledger_id,
        owner_user_id="owner-1",
        prepare_for_rebuild=True,
    )

    assert "ledgers" not in counts
    assert "credit_card_profiles" in counts
    assert "credit_card_statement_payments" in counts
    statements = [
        " ".join(str(statement).split()) for statement, _params in session.statements
    ]
    assert statements[:4] == [
        "SELECT set_config('app.current_user_id', :owner, true)",
        "SELECT vestry_begin_ledger_purge(CAST(:ledger_id AS uuid))",
        "SET CONSTRAINTS ALL DEFERRED",
        (
            "LOCK TABLE proposal_groups, proposal_items, proposal_revisions "
            "IN SHARE ROW EXCLUSIVE MODE"
        ),
    ]
    proposal_group_delete = next(
        statement
        for statement in statements
        if statement.startswith("DELETE FROM proposal_groups ")
    )
    assert "proposal_groups.actor" in proposal_group_delete
    assert "csv_import_sessions" not in proposal_group_delete
    canonical = [
        "transaction_source_identities",
        "fx_execution_contexts",
        "postings",
        "journal_entries",
        "transactions",
    ]
    delete_positions = {
        table: next(
            index
            for index, statement in enumerate(statements)
            if statement.startswith(f"DELETE FROM {table} ")
        )
        for table in canonical
    }
    assert [delete_positions[table] for table in canonical] == sorted(
        delete_positions.values()
    )
    assert not any(
        statement.startswith("DELETE FROM ledgers") for statement in statements
    )
    assert statements[-2:] == [
        "SET CONSTRAINTS ALL IMMEDIATE",
        "SET CONSTRAINTS ALL DEFERRED",
    ]


@pytest.mark.asyncio
async def test_maintenance_purge_requires_actor_scope_before_database_access() -> None:
    class _Session:
        async def execute(self, _statement, _params=None):
            raise AssertionError("missing actor scope must fail before SQL")

    with pytest.raises(ValueError, match="owner_user_id is required"):
        await maintenance.purge_ledger_contents(
            _Session(),
            ledger_id=uuid4(),
            owner_user_id="",
        )


@pytest.mark.asyncio
def test_global_nuke_implementation_is_absent() -> None:
    assert not hasattr(cli_reset_ledger, "_nuke_all")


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
        market_data_provider: object,
    ):
        assert market_data_provider is not None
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
        "reset_from_cookie_csv",
        _fake_run_scoped_reset,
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
            market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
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
            market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
        )
