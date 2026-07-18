#!/usr/bin/env python3
"""Reset the dedicated CSV-import test account while preserving its user shell."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from uuid import UUID

from sqlalchemy import URL, text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

TARGET_EMAIL = "vestry.csv.import.20260717.1107.4f2d9c8a@gmail.com"
TARGET_AUTH_USER_ID = UUID("714e05af-0159-44ea-a093-c22a4e964cef")
DEFAULT_PG_PORT = 5842
LEDGER_DATABASE = "vestry_ledger"

_engine: AsyncEngine | None = None
_session_factory: async_sessionmaker[AsyncSession] | None = None
_desktop_home: Path
_pg_port = DEFAULT_PG_PORT
_ledger_dsn: str | None = None


def default_home() -> Path:
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "Vestry-Dev"
    return Path.home() / ".vestry-dev"


_desktop_home = default_home()


def configure_database(
    *,
    home: Path,
    pg_port: int,
    ledger_dsn: str | None,
) -> None:
    global _desktop_home, _pg_port, _ledger_dsn
    _desktop_home = home.expanduser()
    _pg_port = pg_port
    _ledger_dsn = ledger_dsn.strip() if ledger_dsn else None


def _desktop_database_url() -> URL | str:
    if _ledger_dsn:
        if _ledger_dsn.startswith("postgresql://"):
            return _ledger_dsn.replace("postgresql://", "postgresql+asyncpg://", 1)
        if _ledger_dsn.startswith("postgres://"):
            return _ledger_dsn.replace("postgres://", "postgresql+asyncpg://", 1)
        return _ledger_dsn

    password_file = _desktop_home / "pg_password"
    if not password_file.is_file():
        raise RuntimeError(
            f"Desktop PostgreSQL password file not found: {password_file}"
        )
    password = password_file.read_text(encoding="utf-8").strip()
    if not password:
        raise RuntimeError(
            f"Desktop PostgreSQL password file is empty: {password_file}"
        )
    return URL.create(
        "postgresql+asyncpg",
        username="postgres",
        password=password,
        host="127.0.0.1",
        port=_pg_port,
        database=LEDGER_DATABASE,
    )


async def initialize_ledger_engine() -> None:
    global _engine, _session_factory
    if _engine is not None and _session_factory is not None:
        return
    _engine = create_async_engine(
        _desktop_database_url(),
        pool_pre_ping=True,
        connect_args={"statement_cache_size": 0},
    )
    _session_factory = async_sessionmaker(
        bind=_engine,
        class_=AsyncSession,
        expire_on_commit=False,
        autoflush=False,
    )


@asynccontextmanager
async def session_scope():
    await initialize_ledger_engine()
    if _session_factory is None:
        raise RuntimeError("Desktop ledger session factory was not initialized")
    async with _session_factory() as session, session.begin():
        yield session


async def close_ledger_engine() -> None:
    global _engine, _session_factory
    if _engine is not None:
        await _engine.dispose()
    _engine = None
    _session_factory = None


@dataclass(frozen=True, slots=True)
class _ScopedTable:
    name: str
    from_sql: str
    where_sql: str
    delete_sql: str

    @property
    def count_sql(self) -> str:
        return f"SELECT COUNT(*) FROM {self.from_sql} WHERE {self.where_sql}"


_CSV_SESSION_MATCH = """
EXISTS (
    SELECT 1
    FROM csv_import_sessions cis
    WHERE cis.ledger_id = :ledger_id
      AND cis.owner_user_id = :owner_user_id
      AND pg.session_id = 'csv-import:' || cis.id::text
)
"""

_SCOPED_TABLES = (
    _ScopedTable(
        "proposal_revisions",
        (
            "proposal_revisions pr "
            "JOIN proposal_items pi ON pi.item_id = pr.item_id "
            "JOIN proposal_groups pg ON pg.group_id = pi.group_id"
        ),
        f"pg.actor = :owner_user_id AND {_CSV_SESSION_MATCH}",
        """
        DELETE FROM proposal_revisions pr
        USING proposal_items pi, proposal_groups pg
        WHERE pi.item_id = pr.item_id
          AND pg.group_id = pi.group_id
          AND pg.actor = :owner_user_id
          AND EXISTS (
              SELECT 1
              FROM csv_import_sessions cis
              WHERE cis.ledger_id = :ledger_id
                AND cis.owner_user_id = :owner_user_id
                AND pg.session_id = 'csv-import:' || cis.id::text
          )
        """,
    ),
    _ScopedTable(
        "proposal_items",
        "proposal_items pi JOIN proposal_groups pg ON pg.group_id = pi.group_id",
        f"pg.actor = :owner_user_id AND {_CSV_SESSION_MATCH}",
        """
        DELETE FROM proposal_items pi
        USING proposal_groups pg
        WHERE pg.group_id = pi.group_id
          AND pg.actor = :owner_user_id
          AND EXISTS (
              SELECT 1
              FROM csv_import_sessions cis
              WHERE cis.ledger_id = :ledger_id
                AND cis.owner_user_id = :owner_user_id
                AND pg.session_id = 'csv-import:' || cis.id::text
          )
        """,
    ),
    _ScopedTable(
        "proposal_legacy_records",
        "proposal_legacy_records pg",
        f"pg.actor = :owner_user_id AND {_CSV_SESSION_MATCH}",
        """
        DELETE FROM proposal_legacy_records pg
        WHERE pg.actor = :owner_user_id
          AND EXISTS (
              SELECT 1
              FROM csv_import_sessions cis
              WHERE cis.ledger_id = :ledger_id
                AND cis.owner_user_id = :owner_user_id
                AND pg.session_id = 'csv-import:' || cis.id::text
          )
        """,
    ),
    _ScopedTable(
        "proposal_groups",
        "proposal_groups pg",
        f"pg.actor = :owner_user_id AND {_CSV_SESSION_MATCH}",
        """
        DELETE FROM proposal_groups pg
        WHERE pg.actor = :owner_user_id
          AND EXISTS (
              SELECT 1
              FROM csv_import_sessions cis
              WHERE cis.ledger_id = :ledger_id
                AND cis.owner_user_id = :owner_user_id
                AND pg.session_id = 'csv-import:' || cis.id::text
          )
        """,
    ),
    *(
        _ScopedTable(
            table,
            f"{table} child JOIN csv_import_sessions cis ON cis.id = child.session_id",
            ("cis.ledger_id = :ledger_id AND cis.owner_user_id = :owner_user_id"),
            f"""
            DELETE FROM {table} child
            USING csv_import_sessions cis
            WHERE cis.id = child.session_id
              AND cis.ledger_id = :ledger_id
              AND cis.owner_user_id = :owner_user_id
            """,
        )
        for table in ("csv_import_audit", "csv_import_rows", "csv_import_blobs")
    ),
    _ScopedTable(
        "csv_import_profiles",
        "csv_import_profiles",
        "ledger_id = :ledger_id AND owner_user_id = :owner_user_id",
        """
        DELETE FROM csv_import_profiles
        WHERE ledger_id = :ledger_id AND owner_user_id = :owner_user_id
        """,
    ),
    _ScopedTable(
        "csv_import_sessions",
        "csv_import_sessions",
        "ledger_id = :ledger_id AND owner_user_id = :owner_user_id",
        """
        DELETE FROM csv_import_sessions
        WHERE ledger_id = :ledger_id AND owner_user_id = :owner_user_id
        """,
    ),
    _ScopedTable(
        "credit_card_statement_payments",
        (
            "credit_card_statement_payments child "
            "JOIN credit_card_statements parent ON parent.id = child.statement_id"
        ),
        "parent.ledger_id = :ledger_id",
        """
        DELETE FROM credit_card_statement_payments child
        USING credit_card_statements parent
        WHERE parent.id = child.statement_id
          AND parent.ledger_id = :ledger_id
        """,
    ),
    _ScopedTable(
        "credit_card_profiles",
        (
            "credit_card_profiles child "
            "JOIN accounts parent ON parent.id = child.account_id"
        ),
        "parent.ledger_id = :ledger_id",
        """
        DELETE FROM credit_card_profiles child
        USING accounts parent
        WHERE parent.id = child.account_id
          AND parent.ledger_id = :ledger_id
        """,
    ),
    *(
        _ScopedTable(
            table,
            table,
            "ledger_id = :ledger_id",
            f"DELETE FROM {table} WHERE ledger_id = :ledger_id",
        )
        for table in (
            "installment_confirmations",
            "goal_evaluation_snapshots",
            "goal_funding_sources",
            "goal_savings_profiles",
            "account_reconciliations",
            "credit_card_statements",
            "installments",
            "subscriptions",
            "budgets",
            "goals",
            "transactions",
        )
    ),
    _ScopedTable(
        "fx_execution_contexts",
        (
            "fx_execution_contexts child "
            "JOIN journal_entries parent ON parent.id = child.journal_entry_id"
        ),
        "parent.ledger_id = :ledger_id",
        """
        DELETE FROM fx_execution_contexts child
        USING journal_entries parent
        WHERE parent.id = child.journal_entry_id
          AND parent.ledger_id = :ledger_id
        """,
    ),
    _ScopedTable(
        "postings",
        (
            "postings child "
            "JOIN journal_entries parent ON parent.id = child.journal_entry_id"
        ),
        "parent.ledger_id = :ledger_id",
        """
        DELETE FROM postings child
        USING journal_entries parent
        WHERE parent.id = child.journal_entry_id
          AND parent.ledger_id = :ledger_id
        """,
    ),
    *(
        _ScopedTable(
            table,
            table,
            "ledger_id = :ledger_id",
            f"DELETE FROM {table} WHERE ledger_id = :ledger_id",
        )
        for table in (
            "journal_entries",
            "fx_rates",
            "categories",
            "accounts",
        )
    ),
    _ScopedTable(
        "automation_event_outbox",
        "automation_event_outbox",
        "ledger_id = :ledger_id AND user_id = :owner_user_id",
        """
        DELETE FROM automation_event_outbox
        WHERE ledger_id = :ledger_id AND user_id = :owner_user_id
        """,
    ),
)

_ANOMALY_SQL = """
SELECT anomaly
FROM (
    SELECT 'csv_import_owner_mismatch' AS anomaly
    WHERE EXISTS (
        SELECT 1 FROM csv_import_sessions
        WHERE ledger_id = :ledger_id AND owner_user_id <> :owner_user_id
    )
    UNION ALL
    SELECT 'csv_import_profile_owner_mismatch' AS anomaly
    WHERE EXISTS (
        SELECT 1 FROM csv_import_profiles
        WHERE ledger_id = :ledger_id AND owner_user_id <> :owner_user_id
    )
    UNION ALL
    SELECT 'automation_outbox_owner_mismatch' AS anomaly
    WHERE EXISTS (
        SELECT 1 FROM automation_event_outbox
        WHERE ledger_id = :ledger_id AND user_id <> :owner_user_id
    )
    UNION ALL
    SELECT 'account_link_crosses_ledger' AS anomaly
    WHERE EXISTS (
        SELECT 1
        FROM accounts source
        JOIN accounts target ON target.id = source.linked_account_id
        WHERE source.ledger_id = :ledger_id AND target.ledger_id <> :ledger_id
    )
    UNION ALL
    SELECT 'category_parent_crosses_ledger' AS anomaly
    WHERE EXISTS (
        SELECT 1
        FROM categories child
        JOIN categories parent ON parent.id = child.parent_id
        WHERE child.ledger_id = :ledger_id AND parent.ledger_id <> :ledger_id
    )
    UNION ALL
    SELECT 'transaction_reference_crosses_ledger' AS anomaly
    WHERE EXISTS (
        SELECT 1
        FROM transactions tx
        LEFT JOIN accounts account ON account.id = tx.account_id
        LEFT JOIN accounts counter ON counter.id = tx.counter_account_id
        LEFT JOIN categories category ON category.id = tx.category_id
        LEFT JOIN journal_entries journal ON journal.id = tx.journal_entry_id
        WHERE tx.ledger_id = :ledger_id
          AND (
              account.ledger_id <> :ledger_id
              OR (counter.id IS NOT NULL AND counter.ledger_id <> :ledger_id)
              OR (category.id IS NOT NULL AND category.ledger_id <> :ledger_id)
              OR (journal.id IS NOT NULL AND journal.ledger_id <> :ledger_id)
          )
    )
) scoped_anomalies
"""


async def _resolve_target(session) -> tuple[str, UUID]:
    result = await session.execute(
        text(
            """
            SELECT auth_user_id
            FROM user_profiles
            WHERE auth_user_id = :target_auth_user_id
            FOR UPDATE
            """
        ),
        {"target_auth_user_id": TARGET_AUTH_USER_ID},
    )
    profiles = result.mappings().all()
    if len(profiles) != 1:
        raise RuntimeError(
            "Expected exactly one user profile for the fixed CSV test auth user; "
            f"found {len(profiles)}."
        )

    owner_user_id = str(profiles[0]["auth_user_id"])
    result = await session.execute(
        text(
            """
            SELECT id
            FROM ledgers
            WHERE owner_user_id = :owner_user_id
            FOR UPDATE
            """
        ),
        {"owner_user_id": owner_user_id},
    )
    ledgers = result.mappings().all()
    if len(ledgers) != 1:
        raise RuntimeError(
            "Expected exactly one ledger owned by the fixed CSV test account; "
            f"found {len(ledgers)}."
        )
    return owner_user_id, UUID(str(ledgers[0]["id"]))


async def reset_csv_account(*, dry_run: bool) -> dict[str, Any]:
    """Reset the fixed CSV test account."""
    await initialize_ledger_engine()
    async with session_scope() as session:
        owner_user_id, ledger_id = await _resolve_target(session)
        params = {
            "owner_user_id": owner_user_id,
            "ledger_id": ledger_id,
        }
        result = await session.execute(text(_ANOMALY_SQL), params)
        anomalies = [str(row["anomaly"]) for row in result.mappings().all()]
        if anomalies:
            raise RuntimeError(
                "Cross-scope dependency anomalies detected; refusing reset: "
                + ", ".join(anomalies)
            )

        counts: dict[str, int] = {}
        for scoped_table in _SCOPED_TABLES:
            result = await session.execute(text(scoped_table.count_sql), params)
            counts[scoped_table.name] = int(result.scalar_one())

        if dry_run:
            return {
                "dry_run": True,
                "target_email": TARGET_EMAIL,
                "owner_user_id": owner_user_id,
                "ledger_id": str(ledger_id),
                "deleted_counts": counts,
            }

        await session.execute(
            text(
                """
                UPDATE accounts
                SET linked_account_id = NULL
                WHERE ledger_id = :ledger_id
                """
            ),
            params,
        )
        await session.execute(
            text(
                """
                UPDATE categories
                SET name = '__csv_reset__' || id::text,
                    parent_id = NULL
                WHERE ledger_id = :ledger_id
                """
            ),
            params,
        )

        deleted_counts: dict[str, int] = {}
        for scoped_table in _SCOPED_TABLES:
            result = await session.execute(text(scoped_table.delete_sql), params)
            deleted_counts[scoped_table.name] = int(result.rowcount or 0)

        remaining: dict[str, int] = {}
        for scoped_table in _SCOPED_TABLES:
            result = await session.execute(text(scoped_table.count_sql), params)
            count = int(result.scalar_one())
            if count:
                remaining[scoped_table.name] = count
        if remaining:
            raise RuntimeError(
                "Reset postcondition failed; transaction will roll back: "
                + json.dumps(remaining, sort_keys=True)
            )

        post_owner_user_id, post_ledger_id = await _resolve_target(session)
        if post_owner_user_id != owner_user_id or post_ledger_id != ledger_id:
            raise RuntimeError(
                "Profile or ledger shell changed during reset; "
                "transaction will roll back."
            )

        return {
            "dry_run": False,
            "target_email": TARGET_EMAIL,
            "owner_user_id": owner_user_id,
            "ledger_id": str(ledger_id),
            "deleted_counts": deleted_counts,
        }


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--home",
        type=Path,
        default=default_home(),
        help="Desktop data home containing pg_password (default: Vestry-Dev).",
    )
    parser.add_argument(
        "--pg-port",
        type=int,
        default=DEFAULT_PG_PORT,
        help=f"Desktop embedded PostgreSQL port (default: {DEFAULT_PG_PORT}).",
    )
    parser.add_argument(
        "--ledger-dsn",
        help="Explicit desktop ledger DSN; overrides --home and --pg-port.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Show the exact target and row counts without deleting anything.",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    configure_database(
        home=args.home,
        pg_port=args.pg_port,
        ledger_dsn=args.ledger_dsn,
    )

    async def _run() -> dict[str, Any]:
        try:
            return await reset_csv_account(dry_run=args.dry_run)
        finally:
            await close_ledger_engine()

    try:
        result = asyncio.run(_run())
    except RuntimeError as exc:
        print(f"reset-csv refused: {exc}", file=sys.stderr)
        return 1
    else:
        print(json.dumps(result, indent=2, sort_keys=True, default=str))
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
