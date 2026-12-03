"""Upgrade the stored CSV review projection without replaying ledger validation."""

import runpy
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import text

from tests.support.vql_database import relational_session
from vestry.imports.models import CsvImportRowModel, CsvImportSessionModel


async def test_upgrade_retains_factual_errors_and_updates_only_changed_reviews():
    revision = runpy.run_path(
        str(
            Path(__file__).parents[1]
            / "alembic/versions/20261203_0138_refresh_staged_classification.py"
        )
    )

    def upgrade(connection):
        with Operations.context(MigrationContext.configure(connection)):
            revision["upgrade"]()

    async with relational_session() as db:
        for table in ("csv_import_sessions", "csv_import_rows"):
            await db.execute(
                text(f"CREATE TEMP TABLE {table} (LIKE public.{table} INCLUDING ALL)")
            )
        draft = CsvImportSessionModel(
            owner_user_id="example",
            ledger_id=uuid4(),
            status="ready",
            filename="rows.csv",
            file_size_bytes=0,
            file_sha256="0" * 64,
            raw_expires_at=datetime.now(UTC),
            mapping={},
            counts={},
            allowed_actions=["approve"],
            version=3,
        )
        db.add(draft)
        await db.flush()
        genuine = {
            "code": "ledger_rejected",
            "message": "Fee exceeds amount",
            "field": "fee",
        }
        old_code = {"code": "source_parent_category_requires_leaf"}
        old_reason = {"code": "ledger_rejected", "reason_code": "category_not_leaf"}
        old_message = {
            "code": "ledger_rejected",
            "message": "Choose a leaf category under Dining.",
        }
        values = [
            ("expense", [], [old_code], True),
            ("expense", ["Daily Expenses"], [old_reason, genuine, old_message], False),
            ("income", [], [], True),
            ("expense", ["Daily Expenses"], [old_code], False),
        ]
        rows = []
        for number, (kind, tags, issues, ready) in enumerate(values, 1):
            row = CsvImportRowModel(
                session_id=draft.id,
                row_number=number,
                decision="include",
                normalized_data={
                    "date": "2026-11-27",
                    "amount": "49",
                    "currency": "HKD",
                    "transaction_type": kind,
                    "tags": tags,
                    "account": {"id": "a", "name": "Card"},
                    "category": {"id": "c", "name": "Parent", "type": kind},
                },
                issues=issues,
                review_complete=ready,
            )
            rows.append(row)
            db.add(row)
        await db.flush()
        connection = await db.connection()
        for _ in range(2):
            await connection.run_sync(upgrade)
            await db.refresh(draft)
            for row in rows:
                await db.refresh(row)
            assert [row.issues for row in rows] == [[], [genuine], [], []]
            assert [row.review_complete for row in rows] == [False, False, True, True]
            assert draft.version == 4
            assert draft.status == "needs_input"
            assert draft.counts["to_review"] == 2
            assert "approve" not in draft.allowed_actions
