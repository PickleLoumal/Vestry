#!/usr/bin/env python3
"""Copy local Vestry ledger and memory data into a Supabase project.

This is a data copy helper, not a schema bootstrapper. Run the Supabase
bootstrap SQL first so the target ``app`` and ``memory`` schemas exist.
"""

from __future__ import annotations

import argparse
import asyncio
import os
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from uuid import UUID

import asyncpg

LEDGER_TABLES: tuple[str, ...] = (
    "alembic_version",
    "user_profiles",
    "ledgers",
    "accounts",
    "credit_card_profiles",
    "categories",
    "fx_rates",
    "journal_entries",
    "postings",
    "fx_execution_contexts",
    "transactions",
    "account_reconciliations",
    "budgets",
    "subscriptions",
    "installments",
    "installment_confirmations",
    "proposal_groups",
    "proposal_items",
    "proposal_revisions",
    "credit_card_statements",
    "credit_card_statement_payments",
    "goals",
    "goal_definition_revisions",
    "goal_factor_rules",
    "goal_funding_rules",
    "goal_lifecycle_events",
    "goal_funding_bindings",
    "goal_funding_binding_events",
    "goal_funding_sources",
    "goal_assessment_snapshots",
    "goal_command_receipts",
    "landing_access_requests",
)

MEMORY_TABLES: tuple[str, ...] = (
    "rag_documents",
    "rag_knowledge",
    "rag_session_meta",
    "rag_conversations",
    "chat_run_events",
    "rag_interaction_feedback",
    "rag_memory_short",
    "rag_memory_long",
    "rag_memory_entity",
    "rag_memory_curated",
    "rag_memory_consolidation_log",
    "rag_memory_dream_runs",
    "rag_memory_dream_run_events",
    "rag_profile_signals",
    "rag_user_skill_preferences",
    "rag_user_dream_preferences",
    "rag_dream_profile_blocks",
    "rag_dream_profile_revisions",
)

SEQUENCE_RESETS: tuple[tuple[str, str, str], ...] = (
    ("memory", "chat_run_events_global_seq_seq", "chat_run_events.global_seq"),
    (
        "memory",
        "rag_memory_dream_run_events_id_seq",
        "rag_memory_dream_run_events.id",
    ),
)


@dataclass(frozen=True, slots=True)
class UserProfileSeed:
    auth_user_id: UUID
    username: str
    display_name: str | None
    is_admin: bool
    is_active: bool = True


async def _connect(dsn: str) -> asyncpg.Connection:
    return await asyncpg.connect(dsn, statement_cache_size=0)


def _env(name: str) -> str | None:
    value = os.getenv(name)
    return value or None


def _quote_ident(value: str) -> str:
    return '"' + value.replace('"', '""') + '"'


async def _set_search_path(conn: asyncpg.Connection, schema: str) -> None:
    await conn.execute(f"SET search_path TO {_quote_ident(schema)}, public")


async def _table_exists(conn: asyncpg.Connection, schema: str, table: str) -> bool:
    return bool(
        await conn.fetchval(
            """
            SELECT EXISTS (
                SELECT 1
                FROM information_schema.tables
                WHERE table_schema = $1
                  AND table_name = $2
                  AND table_type = 'BASE TABLE'
            )
            """,
            schema,
            table,
        )
    )


async def _table_columns(
    conn: asyncpg.Connection,
    schema: str,
    table: str,
) -> tuple[str, ...]:
    rows = await conn.fetch(
        """
        SELECT column_name
        FROM information_schema.columns
        WHERE table_schema = $1
          AND table_name = $2
          AND is_generated = 'NEVER'
        ORDER BY ordinal_position
        """,
        schema,
        table,
    )
    return tuple(row["column_name"] for row in rows)


async def _fetch_source_rows(
    conn: asyncpg.Connection,
    table: str,
) -> tuple[Mapping[str, object], ...]:
    if not await _table_exists(conn, "public", table):
        return ()
    rows = await conn.fetch(f"SELECT * FROM {_quote_ident(table)}")
    return _order_self_referencing_rows(table, tuple(dict(row) for row in rows))


def _order_self_referencing_rows(
    table: str,
    rows: tuple[Mapping[str, object], ...],
) -> tuple[Mapping[str, object], ...]:
    parent_columns = {
        "accounts": "linked_account_id",
        "categories": "parent_id",
        "rag_memory_curated": "superseded_by",
        "rag_memory_dream_runs": "retry_of_run_id",
    }
    parent_column = parent_columns.get(table)
    if (
        not parent_column
        or not rows
        or "id" not in rows[0]
        or parent_column not in rows[0]
    ):
        return rows

    remaining = list(rows)
    available = {row["id"] for row in rows}
    emitted: list[Mapping[str, object]] = []
    emitted_ids: set[object] = set()
    while remaining:
        next_batch = [
            row
            for row in remaining
            if row[parent_column] is None
            or row[parent_column] not in available
            or row[parent_column] in emitted_ids
        ]
        if not next_batch:
            emitted.extend(remaining)
            break
        emitted.extend(next_batch)
        next_ids = {row["id"] for row in next_batch}
        emitted_ids.update(next_ids)
        remaining = [row for row in remaining if row["id"] not in next_ids]
    return tuple(emitted)


async def _copy_table(
    *,
    source: asyncpg.Connection,
    target: asyncpg.Connection,
    target_schema: str,
    table: str,
    dry_run: bool,
) -> int:
    if not await _table_exists(target, target_schema, table):
        return 0

    rows = await _fetch_source_rows(source, table)
    if not rows:
        return 0
    target_columns = await _table_columns(target, target_schema, table)
    source_columns = tuple(rows[0].keys())
    columns = tuple(column for column in target_columns if column in source_columns)
    if not columns:
        return 0
    if dry_run:
        return len(rows)

    placeholders = ", ".join(f"${index}" for index in range(1, len(columns) + 1))
    column_sql = ", ".join(_quote_ident(column) for column in columns)
    table_sql = f"{_quote_ident(target_schema)}.{_quote_ident(table)}"
    sql = (
        f"INSERT INTO {table_sql} ({column_sql}) "
        f"VALUES ({placeholders}) ON CONFLICT DO NOTHING"
    )
    values = [tuple(row[column] for column in columns) for row in rows]
    await target.executemany(sql, values)
    return len(values)


def _parse_profile_seed(raw: str) -> UserProfileSeed:
    try:
        auth_user_id_raw, remainder = raw.split("=", 1)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(
            "--user-profile must be AUTH_UUID=username[:display_name[:is_admin]]"
        ) from exc
    parts = remainder.split(":")
    username = parts[0].strip()
    if not username:
        raise argparse.ArgumentTypeError("profile username cannot be empty")
    display_name = parts[1].strip() if len(parts) > 1 and parts[1].strip() else None
    is_admin = True
    if len(parts) > 2:
        is_admin = parts[2].strip().lower() in {"1", "true", "yes", "y", "admin"}
    return UserProfileSeed(
        auth_user_id=UUID(auth_user_id_raw),
        username=username,
        display_name=display_name,
        is_admin=is_admin,
    )


async def _seed_user_profiles(
    conn: asyncpg.Connection,
    profiles: Sequence[UserProfileSeed],
    *,
    dry_run: bool,
) -> int:
    if not profiles:
        return 0
    if dry_run:
        return len(profiles)
    await _set_search_path(conn, "app")
    for profile in profiles:
        await conn.execute(
            """
            INSERT INTO user_profiles (
                auth_user_id,
                username,
                display_name,
                is_admin,
                is_active,
                timezone
            )
            VALUES ($1, $2, $3, $4, $5, $6)
            ON CONFLICT (auth_user_id) DO UPDATE
            SET username = EXCLUDED.username,
                display_name = EXCLUDED.display_name,
                is_admin = EXCLUDED.is_admin,
                is_active = EXCLUDED.is_active,
                updated_at = now()
            """,
            profile.auth_user_id,
            profile.username,
            profile.display_name,
            profile.is_admin,
            profile.is_active,
            "Asia/Hong_Kong",
        )
    return len(profiles)


async def _reset_sequences(conn: asyncpg.Connection, *, dry_run: bool) -> int:
    if dry_run:
        return len(SEQUENCE_RESETS)
    reset_count = 0
    for schema, sequence, table_column in SEQUENCE_RESETS:
        table, column = table_column.split(".", 1)
        if not await _table_exists(conn, schema, table):
            continue
        await conn.execute(
            f"""
            SELECT setval(
                $1::regclass,
                COALESCE((SELECT MAX({_quote_ident(column)}) FROM
                    {_quote_ident(schema)}.{_quote_ident(table)}), 0) + 1,
                false
            )
            """,
            f"{schema}.{sequence}",
        )
        reset_count += 1
    return reset_count


async def _copy_group(
    *,
    source_dsn: str,
    target_dsn: str,
    target_schema: str,
    tables: Sequence[str],
    dry_run: bool,
) -> dict[str, int]:
    source = await _connect(source_dsn)
    target = await _connect(target_dsn)
    try:
        await _set_search_path(target, target_schema)
        counts: dict[str, int] = {}
        async with target.transaction():
            for table in tables:
                counts[table] = await _copy_table(
                    source=source,
                    target=target,
                    target_schema=target_schema,
                    table=table,
                    dry_run=dry_run,
                )
        return counts
    finally:
        await source.close()
        await target.close()


async def sync_data(args: argparse.Namespace) -> dict[str, dict[str, int]]:
    result: dict[str, dict[str, int]] = {}
    if args.ledger:
        result["ledger"] = await _copy_group(
            source_dsn=args.local_ledger_dsn,
            target_dsn=args.target_ledger_dsn,
            target_schema="app",
            tables=LEDGER_TABLES,
            dry_run=args.dry_run,
        )
        target = await _connect(args.target_ledger_dsn)
        try:
            seeded = await _seed_user_profiles(
                target,
                args.user_profile,
                dry_run=args.dry_run,
            )
            result.setdefault("ledger", {})["seeded_user_profiles"] = seeded
        finally:
            await target.close()
    if args.memory:
        result["memory"] = await _copy_group(
            source_dsn=args.local_memory_dsn,
            target_dsn=args.target_memory_dsn,
            target_schema="memory",
            tables=MEMORY_TABLES,
            dry_run=args.dry_run,
        )
        target = await _connect(args.target_memory_dsn)
        try:
            result.setdefault("memory", {})["reset_sequences"] = await _reset_sequences(
                target,
                dry_run=args.dry_run,
            )
        finally:
            await target.close()
    return result


def parse_args(argv: Iterable[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--local-ledger-dsn",
        default=_env("LEGACY_LEDGER_DATABASE_URL")
        or "postgresql://vestry:vestry_password@localhost:5434/vestry_ledger",
    )
    parser.add_argument(
        "--local-memory-dsn",
        default=_env("LEGACY_MEMORY_DATABASE_URL")
        or "postgresql://vestry:vestry_password@localhost:5433/vestry_rag",
    )
    parser.add_argument("--target-ledger-dsn", default=_env("TARGET_LEDGER_DSN"))
    parser.add_argument("--target-memory-dsn", default=_env("TARGET_MEMORY_DSN"))
    parser.add_argument(
        "--user-profile",
        action="append",
        type=_parse_profile_seed,
        default=[],
    )
    parser.add_argument("--ledger", action=argparse.BooleanOptionalAction, default=True)
    parser.add_argument("--memory", action=argparse.BooleanOptionalAction, default=True)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    if args.ledger and not args.target_ledger_dsn:
        raise SystemExit("TARGET_LEDGER_DSN or --target-ledger-dsn is required")
    if args.memory and not args.target_memory_dsn:
        raise SystemExit("TARGET_MEMORY_DSN or --target-memory-dsn is required")
    return args


async def amain(argv: Iterable[str] | None = None) -> None:
    result = await sync_data(parse_args(argv))
    for group, counts in result.items():
        print(f"{group}: {counts}")


if __name__ == "__main__":
    asyncio.run(amain())
