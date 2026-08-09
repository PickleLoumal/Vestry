#!/usr/bin/env python3
"""Reset the dedicated CSV-import test account while preserving its user shell."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from contextlib import asynccontextmanager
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

from vestry.ledger.maintenance import count_ledger_contents, purge_ledger_contents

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
    SELECT 'journal_reference_crosses_ledger' AS anomaly
    WHERE EXISTS (
        SELECT 1
        FROM journal_entries journal
        JOIN transactions tx ON tx.id = journal.transaction_id
        LEFT JOIN categories category ON category.id = journal.primary_category_id
        LEFT JOIN postings posting ON posting.journal_entry_id = journal.id
        LEFT JOIN accounts account ON account.id = posting.account_id
        WHERE journal.ledger_id = :ledger_id
          AND (
              tx.ledger_id <> :ledger_id
              OR (category.id IS NOT NULL AND category.ledger_id <> :ledger_id)
              OR (posting.id IS NOT NULL AND posting.ledger_id <> :ledger_id)
              OR (account.id IS NOT NULL AND account.ledger_id <> :ledger_id)
          )
    )
) scoped_anomalies
"""


async def _resolve_target(session: Any) -> tuple[str, UUID]:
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
    """Reset the fixed CSV test account through the sole purge Module."""

    await initialize_ledger_engine()
    async with session_scope() as session:
        owner_user_id, ledger_id = await _resolve_target(session)
        params = {"owner_user_id": owner_user_id, "ledger_id": ledger_id}
        result = await session.execute(text(_ANOMALY_SQL), params)
        anomalies = [str(row["anomaly"]) for row in result.mappings().all()]
        if anomalies:
            raise RuntimeError(
                "Cross-scope dependency anomalies detected; refusing reset: "
                + ", ".join(anomalies)
            )

        counts = await count_ledger_contents(
            session,
            ledger_id=ledger_id,
            owner_user_id=owner_user_id,
        )
        if dry_run:
            return {
                "dry_run": True,
                "target_email": TARGET_EMAIL,
                "owner_user_id": owner_user_id,
                "ledger_id": str(ledger_id),
                "deleted_counts": counts,
            }

        deleted_counts = await purge_ledger_contents(
            session,
            ledger_id=ledger_id,
            owner_user_id=owner_user_id,
        )
        remaining = {
            name: count
            for name, count in (
                await count_ledger_contents(
                    session,
                    ledger_id=ledger_id,
                    owner_user_id=owner_user_id,
                )
            ).items()
            if count
        }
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
    print(json.dumps(result, indent=2, sort_keys=True, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
