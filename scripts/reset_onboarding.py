#!/usr/bin/env python3
"""Reset one explicitly identified user's recoverable onboarding state.

By default this targets the desktop development databases under
``~/Library/Application Support/Vestry-Dev``. The script removes only:

- the exact user's ``user_onboarding`` row; and
- chat/runtime/memory rows tied to that row's onboarding ``session_id``.

It does not delete accounts, transactions, categories, budgets, goals, or any
other formal ledger data. The explicit ``--user-id`` argument is mandatory so
this cannot become a bulk reset by accident.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from pathlib import Path
from typing import Any

import asyncpg


def default_home() -> Path:
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "Vestry-Dev"
    return Path.home() / ".vestry-dev"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--user-id",
        required=True,
        help="Exact owner_user_id to reset. There is deliberately no all-users mode.",
    )
    parser.add_argument(
        "--session-id",
        help=(
            "Optional exact onboarding session to clean after the state row was "
            "already removed. If the row still exists, the IDs must match."
        ),
    )
    parser.add_argument(
        "--home",
        type=Path,
        default=default_home(),
        help="Desktop data home used to read pg_password.",
    )
    parser.add_argument(
        "--pg-port",
        type=int,
        default=5842,
        help="Embedded PostgreSQL port (default: 5842).",
    )
    parser.add_argument(
        "--ledger-dsn",
        default=os.getenv("LEDGER_DB_LOCAL_DSN"),
        help="Optional ledger DSN; defaults to the desktop embedded database.",
    )
    parser.add_argument(
        "--rag-dsn",
        default=os.getenv("RAG_DB_LOCAL_DSN"),
        help="Optional RAG DSN; defaults to the desktop embedded database.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Show the matched onboarding row and session counts without deleting.",
    )
    return parser.parse_args()


async def _connect(
    *,
    dsn: str | None,
    database: str,
    home: Path,
    port: int,
) -> asyncpg.Connection[Any]:
    if dsn:
        return await asyncpg.connect(dsn, statement_cache_size=0)

    password_file = home.expanduser() / "pg_password"
    if not password_file.is_file():
        raise RuntimeError(
            f"Desktop PostgreSQL password file not found: {password_file}"
        )
    password = password_file.read_text(encoding="utf-8").strip()
    return await asyncpg.connect(
        host="127.0.0.1",
        port=port,
        user="postgres",
        password=password,
        database=database,
        statement_cache_size=0,
    )


async def _session_counts(
    connection: asyncpg.Connection[Any],
    session_id: str,
) -> dict[str, int]:
    table_filters = {
        "chat_run_events": "session_id = $1",
        "rag_conversations": "session_id = $1",
        "rag_interaction_feedback": (
            "session_id = $1 OR interaction_id IN "
            "(SELECT id FROM rag_conversations WHERE session_id = $1)"
        ),
        "rag_memory_long": "session_id = $1",
        "rag_memory_short": "session_id = $1",
        "rag_session_meta": "session_id = $1",
    }
    counts: dict[str, int] = {}
    for table, where_clause in table_filters.items():
        counts[table] = int(
            await connection.fetchval(
                f"SELECT COUNT(*) FROM {table} WHERE {where_clause}",
                session_id,
            )
        )
    return counts


async def _assert_session_owner(
    connection: asyncpg.Connection[Any],
    *,
    session_id: str,
    user_id: str,
) -> None:
    owners = await connection.fetch(
        """
        SELECT DISTINCT user_id
        FROM (
            SELECT user_id FROM chat_run_events WHERE session_id = $1
            UNION ALL
            SELECT user_id FROM rag_conversations WHERE session_id = $1
            UNION ALL
            SELECT user_id FROM rag_session_meta WHERE session_id = $1
        ) AS session_owners
        WHERE user_id IS NOT NULL
        """,
        session_id,
    )
    mismatched = {str(row["user_id"]) for row in owners if row["user_id"] != user_id}
    if mismatched:
        raise RuntimeError(
            "The requested session belongs to a different user; refusing cleanup"
        )


async def _delete_session_rows(
    connection: asyncpg.Connection[Any],
    session_id: str,
) -> dict[str, int]:
    statements = (
        (
            "rag_interaction_feedback",
            """
            DELETE FROM rag_interaction_feedback
            WHERE session_id = $1
               OR interaction_id IN (
                    SELECT id FROM rag_conversations WHERE session_id = $1
               )
            """,
        ),
        ("chat_run_events", "DELETE FROM chat_run_events WHERE session_id = $1"),
        ("rag_memory_long", "DELETE FROM rag_memory_long WHERE session_id = $1"),
        ("rag_memory_short", "DELETE FROM rag_memory_short WHERE session_id = $1"),
        ("rag_session_meta", "DELETE FROM rag_session_meta WHERE session_id = $1"),
        ("rag_conversations", "DELETE FROM rag_conversations WHERE session_id = $1"),
    )
    deleted: dict[str, int] = {}
    async with connection.transaction():
        for table, statement in statements:
            result = await connection.execute(statement, session_id)
            deleted[table] = int(result.rsplit(" ", 1)[-1])
    return deleted


async def reset_onboarding(args: argparse.Namespace) -> int:
    user_id = args.user_id.strip()
    if not user_id:
        raise RuntimeError("--user-id must not be blank")

    ledger = await _connect(
        dsn=args.ledger_dsn,
        database="vestry_ledger",
        home=args.home,
        port=args.pg_port,
    )
    rag: asyncpg.Connection[Any] | None = None
    try:
        row = await ledger.fetchrow(
            """
            SELECT owner_user_id, status, current_step, session_id
            FROM user_onboarding
            WHERE owner_user_id = $1
            """,
            user_id,
        )
        explicit_session_id = (args.session_id or "").strip() or None
        stored_session_id = row["session_id"] if row is not None else None
        if (
            explicit_session_id is not None
            and stored_session_id is not None
            and explicit_session_id != stored_session_id
        ):
            raise RuntimeError(
                "--session-id does not match the user's stored onboarding session"
            )
        session_id = stored_session_id or explicit_session_id
        if row is None and session_id is None:
            print(f"No onboarding state found for user {user_id}; nothing changed.")
            return 0

        if row is not None:
            print(
                "Matched onboarding state: "
                f"user={user_id} status={row['status']} "
                f"current_step={row['current_step']} session_id={session_id}"
            )
        else:
            print(
                "Onboarding state is already absent; cleaning explicit session: "
                f"user={user_id} session_id={session_id}"
            )

        rag = await _connect(
            dsn=args.rag_dsn,
            database="vestry_rag",
            home=args.home,
            port=args.pg_port,
        )
        if isinstance(session_id, str) and session_id:
            await _assert_session_owner(
                rag,
                session_id=session_id,
                user_id=user_id,
            )
        counts = (
            await _session_counts(rag, session_id)
            if isinstance(session_id, str) and session_id
            else {}
        )
        if args.dry_run:
            print(f"Dry run only. Session rows that would be deleted: {counts}")
            return 0

        deleted = (
            await _delete_session_rows(rag, session_id)
            if isinstance(session_id, str) and session_id
            else {}
        )
        if row is not None:
            result = await ledger.execute(
                "DELETE FROM user_onboarding WHERE owner_user_id = $1",
                user_id,
            )
            onboarding_rows = int(result.rsplit(" ", 1)[-1])
        else:
            onboarding_rows = 0
        print(f"Deleted onboarding rows: {onboarding_rows}")
        print(f"Deleted onboarding-session rows: {deleted}")
        print("Reset complete. Reload /onboarding to start a fresh session.")
        return 0
    finally:
        if rag is not None:
            await rag.close()
        await ledger.close()


def main() -> int:
    return asyncio.run(reset_onboarding(parse_args()))


if __name__ == "__main__":
    raise SystemExit(main())
