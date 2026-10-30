from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest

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
