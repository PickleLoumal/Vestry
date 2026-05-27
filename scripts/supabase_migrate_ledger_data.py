#!/usr/bin/env python3
"""Copy one legacy ledger into the Supabase app schema.

This is intentionally ledger-scoped. It avoids restoring demo/test ledgers into
the production project and keeps the source UUID graph intact for related rows.
"""

from __future__ import annotations

import argparse
import asyncio
import os
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from uuid import UUID

import asyncpg

DIRECT_LEDGER_TABLES: tuple[str, ...] = (
    "accounts",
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
    "piggy_banks",
    "piggy_bank_linked_accounts",
    "piggy_bank_events",
)

COPY_PLAN: tuple[str, ...] = (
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
    "piggy_banks",
    "piggy_bank_linked_accounts",
    "piggy_bank_events",
)


@dataclass(frozen=True, slots=True)
class TableRows:
    table: str
    rows: tuple[Mapping[str, object], ...]


def _env(name: str, *, required: bool = False) -> str | None:
    value = os.getenv(name)
    if required and not value:
        raise SystemExit(f"{name} is required")
    return value


def _quote_ident(value: str) -> str:
    return '"' + value.replace('"', '""') + '"'


async def _set_search_path(conn: asyncpg.Connection, schema: str | None) -> None:
    if schema:
        await conn.execute(f"SET search_path TO {_quote_ident(schema)}, public")


async def _table_columns(conn: asyncpg.Connection, table: str) -> tuple[str, ...]:
    rows = await conn.fetch(
        """
        SELECT column_name
        FROM information_schema.columns
        WHERE table_schema = current_schema()
          AND table_name = $1
          AND is_generated = 'NEVER'
        ORDER BY ordinal_position
        """,
        table,
    )
    return tuple(row["column_name"] for row in rows)


async def _fetch_ids(
    conn: asyncpg.Connection,
    table: str,
    where_sql: str,
    *args: object,
) -> set[object]:
    rows = await conn.fetch(f"SELECT id FROM {table} WHERE {where_sql}", *args)
    return {row["id"] for row in rows}


async def _fetch_rows(
    conn: asyncpg.Connection,
    table: str,
    where_sql: str,
    *args: object,
    order_sql: str = "",
) -> TableRows:
    order_clause = f" ORDER BY {order_sql}" if order_sql else ""
    rows = await conn.fetch(
        f"SELECT * FROM {table} WHERE {where_sql}{order_clause}",
        *args,
    )
    return TableRows(table=table, rows=tuple(dict(row) for row in rows))


def _toposort_self_fk(
    rows: Sequence[Mapping[str, object]],
    *,
    id_column: str,
    parent_column: str,
) -> tuple[Mapping[str, object], ...]:
    remaining = list(rows)
    available = {row[id_column] for row in rows}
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
            # Cycles should not exist in these tables. Preserve source order so
            # the database raises the real FK error instead of hiding it.
            emitted.extend(remaining)
            break
        emitted.extend(next_batch)
        emitted_ids.update(row[id_column] for row in next_batch)
        next_ids = {row[id_column] for row in next_batch}
        remaining = [row for row in remaining if row[id_column] not in next_ids]
    return tuple(emitted)


async def fetch_ledger_graph(
    conn: asyncpg.Connection,
    source_ledger_id: UUID,
    *,
    target_owner_user_id: str,
) -> tuple[TableRows, ...]:
    ledger_rows = await conn.fetch(
        "SELECT * FROM ledgers WHERE id = $1",
        source_ledger_id,
    )
    if not ledger_rows:
        raise RuntimeError(f"source ledger not found: {source_ledger_id}")
    ledger = dict(ledger_rows[0])
    ledger["owner_user_id"] = target_owner_user_id

    account_ids = await _fetch_ids(conn, "accounts", "ledger_id = $1", source_ledger_id)
    journal_entry_ids = await _fetch_ids(
        conn, "journal_entries", "ledger_id = $1", source_ledger_id
    )
    piggy_bank_ids = await _fetch_ids(
        conn,
        "piggy_banks",
        "ledger_id = $1",
        source_ledger_id,
    )

    accounts = await _fetch_rows(
        conn, "accounts", "ledger_id = $1", source_ledger_id, order_sql="created_at, id"
    )
    categories = await _fetch_rows(
        conn,
        "categories",
        "ledger_id = $1",
        source_ledger_id,
        order_sql="created_at, id",
    )

    graph: dict[str, TableRows] = {
        "ledgers": TableRows(table="ledgers", rows=(ledger,)),
        "accounts": TableRows(
            table="accounts",
            rows=_toposort_self_fk(
                accounts.rows,
                id_column="id",
                parent_column="linked_account_id",
            ),
        ),
        "credit_card_profiles": await _fetch_rows(
            conn,
            "credit_card_profiles",
            "account_id = ANY($1::uuid[])",
            list(account_ids),
        ),
        "categories": TableRows(
            table="categories",
            rows=_toposort_self_fk(
                categories.rows,
                id_column="id",
                parent_column="parent_id",
            ),
        ),
        "fx_rates": await _fetch_rows(
            conn,
            "fx_rates",
            "ledger_id = $1",
            source_ledger_id,
        ),
        "journal_entries": await _fetch_rows(
            conn,
            "journal_entries",
            "ledger_id = $1",
            source_ledger_id,
            order_sql="occurred_at, created_at, id",
        ),
        "postings": await _fetch_rows(
            conn,
            "postings",
            "journal_entry_id = ANY($1::uuid[])",
            list(journal_entry_ids),
        ),
        "fx_execution_contexts": await _fetch_rows(
            conn,
            "fx_execution_contexts",
            "journal_entry_id = ANY($1::uuid[])",
            list(journal_entry_ids),
        ),
        "transactions": await _fetch_rows(
            conn,
            "transactions",
            "ledger_id = $1",
            source_ledger_id,
            order_sql="date, created_at, id",
        ),
        "account_reconciliations": await _fetch_rows(
            conn, "account_reconciliations", "ledger_id = $1", source_ledger_id
        ),
        "budgets": await _fetch_rows(
            conn,
            "budgets",
            "ledger_id = $1",
            source_ledger_id,
        ),
        "subscriptions": await _fetch_rows(
            conn, "subscriptions", "ledger_id = $1", source_ledger_id
        ),
        "installments": await _fetch_rows(
            conn, "installments", "ledger_id = $1", source_ledger_id
        ),
        "installment_confirmations": await _fetch_rows(
            conn, "installment_confirmations", "ledger_id = $1", source_ledger_id
        ),
        "piggy_banks": await _fetch_rows(
            conn,
            "piggy_banks",
            "ledger_id = $1",
            source_ledger_id,
        ),
        "piggy_bank_linked_accounts": await _fetch_rows(
            conn,
            "piggy_bank_linked_accounts",
            "piggy_bank_id = ANY($1::uuid[])",
            list(piggy_bank_ids),
        ),
        "piggy_bank_events": await _fetch_rows(
            conn,
            "piggy_bank_events",
            "piggy_bank_id = ANY($1::uuid[])",
            list(piggy_bank_ids),
        ),
    }
    return tuple(graph[table] for table in COPY_PLAN)


async def _delete_empty_owned_ledgers(
    conn: asyncpg.Connection,
    *,
    owner_user_id: str,
    keep_ledger_id: UUID,
) -> int:
    await conn.execute(
        "SELECT set_config('app.current_user_id', $1, true)",
        owner_user_id,
    )
    predicates = [
        f"NOT EXISTS (SELECT 1 FROM {table} child WHERE child.ledger_id = ledgers.id)"
        for table in DIRECT_LEDGER_TABLES
        if table
        not in {
            "postings",
            "fx_execution_contexts",
            "piggy_bank_linked_accounts",
            "piggy_bank_events",
        }
    ]
    result = await conn.execute(
        f"""
        DELETE FROM ledgers
        WHERE owner_user_id = $1
          AND id <> $2
          AND {' AND '.join(predicates)}
        """,
        owner_user_id,
        keep_ledger_id,
    )
    return int(result.rsplit(" ", 1)[-1])


async def _insert_table_rows(
    conn: asyncpg.Connection,
    source_rows: TableRows,
    *,
    target_columns: tuple[str, ...],
) -> int:
    if not source_rows.rows:
        return 0

    source_columns = tuple(source_rows.rows[0].keys())
    columns = tuple(column for column in target_columns if column in source_columns)
    if not columns:
        return 0

    placeholders = ", ".join(f"${index}" for index in range(1, len(columns) + 1))
    column_sql = ", ".join(_quote_ident(column) for column in columns)
    sql = (
        f"INSERT INTO {_quote_ident(source_rows.table)} ({column_sql}) "
        f"VALUES ({placeholders}) ON CONFLICT DO NOTHING"
    )
    values = [tuple(row[column] for column in columns) for row in source_rows.rows]
    await conn.executemany(sql, values)
    return len(values)


async def copy_ledger_data(
    *,
    source_dsn: str,
    target_dsn: str,
    source_ledger_id: UUID,
    target_owner_user_id: str,
    target_schema: str,
    replace_empty_owned_ledgers: bool,
    dry_run: bool,
) -> dict[str, int]:
    source = await asyncpg.connect(source_dsn)
    target = await asyncpg.connect(target_dsn)
    try:
        await _set_search_path(target, target_schema)
        graph = await fetch_ledger_graph(
            source,
            source_ledger_id,
            target_owner_user_id=target_owner_user_id,
        )
        counts = {table_rows.table: len(table_rows.rows) for table_rows in graph}
        if dry_run:
            return counts

        async with target.transaction():
            if replace_empty_owned_ledgers:
                counts["deleted_empty_ledgers"] = await _delete_empty_owned_ledgers(
                    target,
                    owner_user_id=target_owner_user_id,
                    keep_ledger_id=source_ledger_id,
                )
            for table_rows in graph:
                target_columns = await _table_columns(target, table_rows.table)
                counts[table_rows.table] = await _insert_table_rows(
                    target,
                    table_rows,
                    target_columns=target_columns,
                )
        return counts
    finally:
        await target.close()
        await source.close()


def parse_args(argv: Iterable[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-dsn", default=_env("LEGACY_LEDGER_DATABASE_URL"))
    parser.add_argument("--target-dsn", default=_env("SUPABASE_MIGRATION_DATABASE_URL"))
    parser.add_argument("--source-ledger-id", type=UUID, required=True)
    parser.add_argument("--target-owner-user-id", required=True)
    parser.add_argument(
        "--target-schema",
        default=os.getenv("SUPABASE_LEDGER_SCHEMA", "app"),
    )
    parser.add_argument("--replace-empty-owned-ledgers", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    return parser.parse_args(argv)


async def amain(argv: Iterable[str] | None = None) -> None:
    args = parse_args(argv)
    if not args.source_dsn:
        raise SystemExit("LEGACY_LEDGER_DATABASE_URL or --source-dsn is required")
    if not args.target_dsn:
        raise SystemExit("SUPABASE_MIGRATION_DATABASE_URL or --target-dsn is required")
    counts = await copy_ledger_data(
        source_dsn=args.source_dsn,
        target_dsn=args.target_dsn,
        source_ledger_id=args.source_ledger_id,
        target_owner_user_id=args.target_owner_user_id,
        target_schema=args.target_schema,
        replace_empty_owned_ledgers=args.replace_empty_owned_ledgers,
        dry_run=args.dry_run,
    )
    mode = "dry-run" if args.dry_run else "copied"
    print(f"{mode}: {counts}")


if __name__ == "__main__":
    asyncio.run(amain())
