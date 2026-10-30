from __future__ import annotations

import importlib.util
from io import StringIO
from pathlib import Path
from uuid import uuid4

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations

from vestry.ledger.maintenance import (
    _PRESERVED_LEDGER_TABLE_NAMES,
    _peripheral_ledger_tables,
)
from vestry.ledger.models import (
    LedgerMutationFrontierModel,
    MissionLedgerEventOutboxModel,
)
from vestry.ledger.revision import LedgerRevisionOwnerError, LedgerRevisionService
from vestry.ledger.tenancy import ledger_owner_scope

ROOT = Path(__file__).resolve().parents[1]
MIGRATION = ROOT / "alembic/versions/20260827_0093_ledger_mutation_frontier.py"


def _load_migration():
    spec = importlib.util.spec_from_file_location(
        "ledger_mutation_frontier_migration", MIGRATION
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_frontier_and_outbox_keep_revision_and_lease_fence_distinct() -> None:
    frontier = LedgerMutationFrontierModel.__table__.c
    outbox = MissionLedgerEventOutboxModel.__table__.c

    assert set(frontier.keys()) == {"ledger_id", "revision", "updated_at"}
    assert not frontier.ledger_id.foreign_keys
    assert not outbox.ledger_id.foreign_keys
    assert {
        "user_id",
        "ledger_id",
        "frontier_revision",
        "origin_xid",
        "lease_owner",
        "lease_id",
        "lease_expires_at",
    } <= set(outbox.keys())
    # The frontier survives a Ledger wipe: staleness must outlive the data it
    # describes, otherwise a reset silently revives stale Mission nodes.
    assert "mission_ledger_event_outbox" in _PRESERVED_LEDGER_TABLE_NAMES
    assert _PRESERVED_LEDGER_TABLE_NAMES.isdisjoint(
        table.name for table in _peripheral_ledger_tables()
    )


@pytest.mark.parametrize("direction", ["upgrade", "downgrade"])
def test_no_frozen_ledger_copy_survives_the_frontier_migration(direction: str) -> None:
    migration = _load_migration()
    output = StringIO()
    migration.op = Operations(
        MigrationContext.configure(
            dialect_name="postgresql",
            opts={"as_sql": True, "output_buffer": output},
        )
    )

    getattr(migration, direction)()

    sql = output.getvalue()
    # Cleanup must mention the retired table; no other emitted statement may
    # recreate it or retain a trigger-function reference to frozen copies.
    cleanup = "DROP TABLE IF EXISTS ledger_snapshot_manifests CASCADE;"
    assert cleanup in sql
    assert "ledger_snapshot_manifests" not in sql.replace(cleanup, "")
    assert "snapshot_payload" not in sql
    assert "snapshot_digest" not in sql


def test_migration_records_every_financial_mutation_family() -> None:
    migration = _load_migration()

    assert migration.revision == "20260827_0093"
    assert migration.down_revision == "20260821_0092"
    migration_text = MIGRATION.read_text()
    assert "pg_current_xact_id()::text" in migration_text
    assert "SET revision = revision + 1" in migration_text
    assert "changed_sources" in migration_text
    assert "'ledger_deleted', ledger_deleted" in migration_text
    assert ") OR ledger_deleted" in migration_text
    assert "Ledger owner is immutable once assigned" in migration_text
    assert "current_user_owns_ledger(ledger_id)" in migration_text
    assert "lease_id" in migration_text
    assert "no Ledger FK" in migration_text
    covered = {
        table
        for table, _family, _resolver in migration.FINANCIAL_MUTATION_TRIGGER_SPECS
    }
    assert {"ledgers", "accounts", "transactions", "postings", "budgets"} <= covered


@pytest.mark.asyncio
async def test_revision_reads_require_an_explicit_owner_scope() -> None:
    with (
        ledger_owner_scope(None),
        pytest.raises(
            LedgerRevisionOwnerError,
            match="active Ledger owner scope",
        ),
    ):
        await LedgerRevisionService().current(ledger_id=uuid4())
