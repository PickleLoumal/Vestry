#!/usr/bin/env python3
"""Completely reset the fixed local onboarding test account.

The remote Supabase login is never touched. The local profile and Ledger rows are
preserved so the same credentials can sign in again, while every user-owned
Ledger, onboarding, chat, memory, mission, and Automation record is removed.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import shutil
import sys
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from uuid import UUID

import asyncpg
from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from vestry.desktop.embedded_pg import EmbeddedPostgres
from vestry.infrastructure.rag.memory import MemoryService
from vestry.ledger.maintenance import count_ledger_contents, purge_ledger_contents

TARGET_EMAIL = "onboarding-test-20260713011523@example.com"
TARGET_USERNAME = "onboarding-test-20260713011523"
TARGET_AUTH_USER_ID = UUID("c119c043-2f16-45a2-886c-4d8d6cf48f6d")
DEFAULT_TIMEZONE = "Asia/Hong_Kong"
DEFAULT_PG_PORT = 5842
LEDGER_DATABASE = "vestry_ledger"
RAG_DATABASE = "vestry_rag"


@dataclass(frozen=True, slots=True)
class ResetTarget:
    owner_user_id: str
    profile_id: UUID
    ledger_id: UUID
    username: str
    avatar_url: str | None


@dataclass(frozen=True, slots=True)
class RagInventory:
    session_ids: tuple[str, ...]
    automation_ids: tuple[UUID, ...]
    owned_counts: dict[str, int]


_engine: AsyncEngine | None = None
_session_factory: async_sessionmaker[AsyncSession] | None = None
_ledger_dsn: str | None = None


def default_home() -> Path:
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "Vestry-Dev"
    return Path.home() / ".vestry-dev"


def _sqlalchemy_dsn(dsn: str) -> str:
    if dsn.startswith("postgresql://"):
        return dsn.replace("postgresql://", "postgresql+asyncpg://", 1)
    if dsn.startswith("postgres://"):
        return dsn.replace("postgres://", "postgresql+asyncpg://", 1)
    return dsn


async def initialize_ledger_engine(dsn: str) -> None:
    global _engine, _session_factory, _ledger_dsn
    normalized = _sqlalchemy_dsn(dsn)
    if _engine is not None and _session_factory is not None:
        if normalized != _ledger_dsn:
            raise RuntimeError("Ledger engine is already configured for another DSN")
        return
    _ledger_dsn = normalized
    _engine = create_async_engine(
        normalized,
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
async def ledger_session():
    if _session_factory is None:
        raise RuntimeError("Ledger engine was not initialized")
    async with _session_factory() as session, session.begin():
        yield session


async def close_ledger_engine() -> None:
    global _engine, _session_factory, _ledger_dsn
    if _engine is not None:
        await _engine.dispose()
    _engine = None
    _session_factory = None
    _ledger_dsn = None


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


_LEDGER_AUXILIARY_TABLES: tuple[tuple[str, str], ...] = (
    ("ai_usage_events", "user_id"),
    ("beta_feedback", "owner_user_id"),
    ("credit_cost_receipts", "user_id"),
    ("mission_ledger_event_outbox", "user_id"),
    ("onboarding_memory_outbox", "owner_user_id"),
    ("provider_credentials", "owner_user_id"),
    ("provider_usage_attempts", "user_id"),
    ("user_financial_baselines", "owner_user_id"),
    ("user_financial_profiles", "owner_user_id"),
    ("user_onboarding", "owner_user_id"),
)


async def _resolve_target(session: AsyncSession) -> ResetTarget:
    result = await session.execute(
        text(
            """
            SELECT
                profile.id AS profile_id,
                profile.auth_user_id,
                profile.username,
                profile.avatar_url,
                ledger.id AS ledger_id
            FROM user_profiles profile
            JOIN ledgers ledger
              ON ledger.owner_user_id = CAST(profile.auth_user_id AS text)
            WHERE profile.auth_user_id = :auth_user_id
              AND profile.username = :username
            FOR UPDATE OF profile, ledger
            """
        ),
        {"auth_user_id": TARGET_AUTH_USER_ID, "username": TARGET_USERNAME},
    )
    rows = result.mappings().all()
    if len(rows) != 1:
        raise RuntimeError(
            "Expected exactly one profile/Ledger shell for the fixed onboarding "
            f"account {TARGET_EMAIL}; found {len(rows)}."
        )
    row = rows[0]
    owner = str(row["auth_user_id"])
    if owner != str(TARGET_AUTH_USER_ID):
        raise RuntimeError("Resolved onboarding owner does not match the fixed auth ID")
    return ResetTarget(
        owner_user_id=owner,
        profile_id=UUID(str(row["profile_id"])),
        ledger_id=UUID(str(row["ledger_id"])),
        username=str(row["username"]),
        avatar_url=str(row["avatar_url"]) if row["avatar_url"] else None,
    )


async def _ledger_auxiliary_counts(
    session: AsyncSession, owner_user_id: str
) -> dict[str, int]:
    counts: dict[str, int] = {}
    for table_name, owner_column in _LEDGER_AUXILIARY_TABLES:
        result = await session.execute(
            text(
                f'SELECT COUNT(*) FROM "{table_name}" '
                f'WHERE "{owner_column}" = :owner_user_id'
            ),
            {"owner_user_id": owner_user_id},
        )
        counts[table_name] = int(result.scalar_one())
    return counts


async def inspect_ledger() -> tuple[ResetTarget, dict[str, int], dict[str, int]]:
    async with ledger_session() as session:
        target = await _resolve_target(session)
        params = {
            "owner_user_id": target.owner_user_id,
            "ledger_id": target.ledger_id,
        }
        result = await session.execute(text(_ANOMALY_SQL), params)
        anomalies = [str(row["anomaly"]) for row in result.mappings().all()]
        if anomalies:
            raise RuntimeError(
                "Cross-scope dependency anomalies detected; refusing reset: "
                + ", ".join(anomalies)
            )
        ledger_counts = await count_ledger_contents(
            session,
            ledger_id=target.ledger_id,
            owner_user_id=target.owner_user_id,
        )
        auxiliary_counts = await _ledger_auxiliary_counts(session, target.owner_user_id)
    return target, ledger_counts, auxiliary_counts


async def reset_ledger(target: ResetTarget) -> dict[str, int]:
    async with ledger_session() as session:
        current = await _resolve_target(session)
        if (
            current.profile_id != target.profile_id
            or current.ledger_id != target.ledger_id
        ):
            raise RuntimeError("Profile or Ledger shell changed before reset")

        params = {"owner_user_id": target.owner_user_id}
        await session.execute(
            text(
                """
                UPDATE provider_usage_attempts
                SET finalized_receipt_id = NULL
                WHERE user_id = :owner_user_id
                """
            ),
            params,
        )
        deleted_counts: dict[str, int] = {}
        for table_name, owner_column in (
            ("credit_cost_receipts", "user_id"),
            ("provider_usage_attempts", "user_id"),
            ("ai_usage_events", "user_id"),
            ("beta_feedback", "owner_user_id"),
            ("onboarding_memory_outbox", "owner_user_id"),
            ("user_financial_baselines", "owner_user_id"),
            ("user_financial_profiles", "owner_user_id"),
            ("user_onboarding", "owner_user_id"),
            ("provider_credentials", "owner_user_id"),
        ):
            result = await session.execute(
                text(
                    f'DELETE FROM "{table_name}" '
                    f'WHERE "{owner_column}" = :owner_user_id'
                ),
                params,
            )
            deleted_counts[table_name] = int(result.rowcount or 0)

        deleted_counts.update(
            await purge_ledger_contents(
                session,
                ledger_id=target.ledger_id,
                owner_user_id=target.owner_user_id,
            )
        )
        # Purging Ledger resources advances the mutation frontier and therefore
        # emits a fresh Mission invalidation. Remove the outbox only after the
        # canonical purge has finished.
        result = await session.execute(
            text(
                "DELETE FROM mission_ledger_event_outbox WHERE user_id = :owner_user_id"
            ),
            params,
        )
        deleted_counts["mission_ledger_event_outbox"] = int(result.rowcount or 0)
        await session.execute(
            text(
                """
                UPDATE user_profiles
                SET display_name = username,
                    avatar_url = NULL,
                    timezone = :timezone,
                    starter_experts_initialized = FALSE,
                    updated_at = NOW()
                WHERE id = :profile_id
                  AND auth_user_id = :auth_user_id
                """
            ),
            {
                "profile_id": target.profile_id,
                "auth_user_id": TARGET_AUTH_USER_ID,
                "timezone": DEFAULT_TIMEZONE,
            },
        )

        remaining_ledger = {
            name: count
            for name, count in (
                await count_ledger_contents(
                    session,
                    ledger_id=target.ledger_id,
                    owner_user_id=target.owner_user_id,
                )
            ).items()
            if count
        }
        remaining_auxiliary = {
            name: count
            for name, count in (
                await _ledger_auxiliary_counts(session, target.owner_user_id)
            ).items()
            if count
        }
        if remaining_ledger or remaining_auxiliary:
            raise RuntimeError(
                "Ledger reset postcondition failed; transaction will roll back: "
                + json.dumps(
                    {"ledger": remaining_ledger, "auxiliary": remaining_auxiliary},
                    sort_keys=True,
                )
            )

        result = await session.execute(
            text(
                """
                SELECT display_name, avatar_url, timezone, starter_experts_initialized
                FROM user_profiles
                WHERE id = :profile_id AND auth_user_id = :auth_user_id
                """
            ),
            {"profile_id": target.profile_id, "auth_user_id": TARGET_AUTH_USER_ID},
        )
        profile = result.mappings().one()
        if (
            profile["display_name"] != target.username
            or profile["avatar_url"] is not None
            or profile["timezone"] != DEFAULT_TIMEZONE
            or profile["starter_experts_initialized"] is not False
        ):
            raise RuntimeError(
                "Profile reset postcondition failed; transaction rolled back"
            )
        shell = await _resolve_target(session)
        if shell.profile_id != target.profile_id or shell.ledger_id != target.ledger_id:
            raise RuntimeError("Profile or Ledger shell was not preserved")
    return deleted_counts


def _quote_identifier(value: str) -> str:
    return '"' + value.replace('"', '""') + '"'


async def _owned_columns(
    connection: asyncpg.Connection[Any],
) -> tuple[tuple[str, str, str], ...]:
    rows = await connection.fetch(
        """
        SELECT table_schema, table_name, column_name
        FROM information_schema.columns
        WHERE table_schema IN ('public', 'memory')
          AND column_name IN ('user_id', 'owner_user_id', 'actor')
        ORDER BY table_schema, table_name, column_name
        """
    )
    return tuple(
        (str(row["table_schema"]), str(row["table_name"]), str(row["column_name"]))
        for row in rows
    )


async def _rag_owned_counts(
    connection: asyncpg.Connection[Any], owner_user_id: str
) -> dict[str, int]:
    counts: dict[str, int] = {}
    for schema, table, column in await _owned_columns(connection):
        qualified = f"{_quote_identifier(schema)}.{_quote_identifier(table)}"
        count = int(
            await connection.fetchval(
                f"SELECT COUNT(*) FROM {qualified} "
                f"WHERE {_quote_identifier(column)} = $1",
                owner_user_id,
            )
            or 0
        )
        if count:
            counts[f"{schema}.{table}.{column}"] = count
    return counts


async def _rag_session_ids(
    connection: asyncpg.Connection[Any], owner_user_id: str
) -> tuple[str, ...]:
    columns = await connection.fetch(
        """
        SELECT owner.table_schema, owner.table_name, owner.column_name AS owner_column,
               session.column_name AS session_column
        FROM information_schema.columns owner
        JOIN information_schema.columns session
          ON session.table_schema = owner.table_schema
         AND session.table_name = owner.table_name
         AND session.column_name IN ('session_id', 'thread_id')
        WHERE owner.table_schema IN ('public', 'memory')
          AND owner.column_name IN ('user_id', 'owner_user_id')
        ORDER BY owner.table_schema, owner.table_name, session.column_name
        """
    )
    session_ids: set[str] = set()
    for row in columns:
        qualified = (
            f"{_quote_identifier(str(row['table_schema']))}."
            f"{_quote_identifier(str(row['table_name']))}"
        )
        values = await connection.fetch(
            f"SELECT DISTINCT {_quote_identifier(str(row['session_column']))} AS id "
            f"FROM {qualified} "
            f"WHERE {_quote_identifier(str(row['owner_column']))} = $1 "
            f"AND {_quote_identifier(str(row['session_column']))} IS NOT NULL",
            owner_user_id,
        )
        session_ids.update(str(value["id"]) for value in values)
    return tuple(sorted(session_ids))


async def inspect_rag(rag_dsn: str, owner_user_id: str) -> RagInventory:
    connection = await asyncpg.connect(rag_dsn, statement_cache_size=0)
    try:
        session_ids = await _rag_session_ids(connection, owner_user_id)
        automation_rows = await connection.fetch(
            "SELECT id FROM memory.automations WHERE user_id = $1 ORDER BY id",
            owner_user_id,
        )
        return RagInventory(
            session_ids=session_ids,
            automation_ids=tuple(UUID(str(row["id"])) for row in automation_rows),
            owned_counts=await _rag_owned_counts(connection, owner_user_id),
        )
    finally:
        await connection.close()


async def _delete_owned(
    connection: asyncpg.Connection[Any],
    owner_user_id: str,
    *tables: tuple[str, str, str],
) -> dict[str, int]:
    deleted: dict[str, int] = {}
    available = set(await _owned_columns(connection))
    for schema, table, column in tables:
        if (schema, table, column) not in available:
            continue
        qualified = f"{_quote_identifier(schema)}.{_quote_identifier(table)}"
        status = await connection.execute(
            f"DELETE FROM {qualified} WHERE {_quote_identifier(column)} = $1",
            owner_user_id,
        )
        key = f"{schema}.{table}"
        deleted[key] = deleted.get(key, 0) + int(status.rsplit(" ", 1)[-1])
    return deleted


async def _delete_session_projection_rows(
    connection: asyncpg.Connection[Any], session_ids: tuple[str, ...]
) -> None:
    if not session_ids:
        return
    await connection.execute(
        "DELETE FROM rag_attribution_evaluations WHERE session_id = ANY($1::text[])",
        list(session_ids),
    )
    for table, column in (
        ("rag_memory_entity", "source_session_id"),
        ("rag_memory_short", "session_id"),
        ("rag_memory_long", "session_id"),
    ):
        exists = await connection.fetchval("SELECT to_regclass($1)", f"public.{table}")
        if exists:
            await connection.execute(
                f"DELETE FROM {_quote_identifier(table)} "
                f"WHERE {_quote_identifier(column)} = ANY($1::text[])",
                list(session_ids),
            )


async def reset_rag(
    rag_dsn: str, owner_user_id: str, inventory: RagInventory
) -> dict[str, int]:
    memory = MemoryService(
        dsn=rag_dsn,
        use_voyage_embeddings=False,
        use_tiered_memory=True,
        use_curated_memory=True,
        default_user_id=owner_user_id,
    )
    canonical_session_rows = 0
    try:
        for session_id in inventory.session_ids:
            canonical_session_rows += await memory.delete_session(
                session_id, user_id=owner_user_id
            )
    finally:
        await memory.close()

    connection = await asyncpg.connect(rag_dsn, statement_cache_size=0)
    deleted: dict[str, int] = {"canonical_session_rows": canonical_session_rows}
    try:
        async with connection.transaction():
            await _delete_session_projection_rows(connection, inventory.session_ids)

            # Break the Dream profile graph's intentional immutable cycles before
            # deleting the four user-owned roots.
            await connection.execute(
                "DELETE FROM rag_dream_profile_read_cursors WHERE user_id = $1",
                owner_user_id,
            )
            await connection.execute(
                """
                UPDATE rag_dream_profile_blocks
                SET current_revision_id = NULL, current_revision_no = NULL
                WHERE user_id = $1
                """,
                owner_user_id,
            )
            await connection.execute(
                """
                UPDATE rag_dream_profile_revisions
                SET base_revision_id = NULL, evaluation_id = NULL
                WHERE user_id = $1
                """,
                owner_user_id,
            )
            await connection.execute(
                """
                UPDATE rag_dream_profile_evaluations
                SET base_revision_id = NULL,
                    committed_revision_id = NULL,
                    snapshot_id = NULL
                WHERE user_id = $1
                """,
                owner_user_id,
            )

            deleted.update(
                await _delete_owned(
                    connection,
                    owner_user_id,
                    ("public", "rag_interaction_feedback", "user_id"),
                    ("public", "chat_protocol_records", "user_id"),
                    ("public", "chat_turn_inputs", "user_id"),
                    ("public", "chat_session_turn_state", "user_id"),
                    ("public", "rag_intent_tool_execution_attempts", "user_id"),
                    ("public", "rag_intent_tool_executions", "user_id"),
                    ("public", "rag_tool_continuations", "user_id"),
                    ("public", "rag_tool_result_snapshots", "user_id"),
                    ("public", "rag_posthoc_verifications", "user_id"),
                    ("public", "rag_intent_checkpoints", "user_id"),
                    ("public", "rag_run_accounting_events", "user_id"),
                    ("public", "rag_run_accounting_jobs", "user_id"),
                    ("public", "rag_run_accounting_barriers", "user_id"),
                    ("public", "chat_session_read_state", "user_id"),
                    ("public", "chat_protocol_thread_state", "user_id"),
                    ("public", "chat_turns", "user_id"),
                    ("public", "chat_thread_forks", "user_id"),
                    ("public", "chat_thread_metadata", "user_id"),
                    ("public", "rag_conversations", "user_id"),
                    ("public", "rag_session_meta", "user_id"),
                    ("public", "chat_run_events", "user_id"),
                    ("public", "chat_assistant_phase_event_quarantine", "user_id"),
                    (
                        "public",
                        "chat_assistant_phase_protocol_quarantine",
                        "user_id",
                    ),
                    ("public", "chat_hardcut_archive", "user_id"),
                    ("memory", "financial_missions", "user_id"),
                    ("memory", "automations", "user_id"),
                    # Events are retained even when no Automation matches them.
                    ("memory", "automation_events", "user_id"),
                    ("public", "rag_dream_consolidation_snapshots", "user_id"),
                    ("public", "rag_dream_profile_blocks", "user_id"),
                    ("public", "rag_dream_profile_evaluations", "user_id"),
                    ("public", "rag_dream_profile_revisions", "user_id"),
                )
            )
            await connection.execute(
                "UPDATE rag_memory_curated SET superseded_by = NULL WHERE user_id = $1",
                owner_user_id,
            )
            deleted.update(
                await _delete_owned(
                    connection,
                    owner_user_id,
                    ("public", "rag_memory_curated", "user_id"),
                    ("public", "rag_user_model_preferences", "actor"),
                    ("public", "rag_user_skill_preferences", "actor"),
                    ("public", "rag_interaction_feedback", "actor"),
                )
            )

            remaining = await _rag_owned_counts(connection, owner_user_id)
            if remaining:
                raise RuntimeError(
                    "RAG reset postcondition failed; transaction will roll back: "
                    + json.dumps(remaining, sort_keys=True)
                )
    finally:
        await connection.close()
    return deleted


def remove_local_artifacts(
    home: Path, target: ResetTarget, automation_ids: tuple[UUID, ...]
) -> tuple[str, ...]:
    removed: list[str] = []
    avatar_dir = home / "uploads" / "avatars"
    for extension in ("jpg", "png", "webp"):
        avatar = avatar_dir / f"{target.owner_user_id}.{extension}"
        if avatar.is_file():
            avatar.unlink()
            removed.append(str(avatar.relative_to(home)))

    automation_root = home / "automations"
    for automation_id in automation_ids:
        paths = (
            automation_root / str(automation_id),
            automation_root / ".archive" / "deleted" / str(automation_id),
        )
        for path in paths:
            if path.is_dir():
                shutil.rmtree(path)
                removed.append(str(path.relative_to(home)))
        lock = automation_root / ".locks" / f"{automation_id}.lock"
        if lock.is_file():
            lock.unlink()
            removed.append(str(lock.relative_to(home)))
    return tuple(sorted(removed))


async def reset_onboarding_account(
    *, home: Path, ledger_dsn: str, rag_dsn: str, dry_run: bool
) -> dict[str, Any]:
    home = home.expanduser()
    await initialize_ledger_engine(ledger_dsn)

    target, ledger_counts, auxiliary_counts = await inspect_ledger()
    rag_inventory = await inspect_rag(rag_dsn, target.owner_user_id)
    result: dict[str, Any] = {
        "dry_run": dry_run,
        "target_email": TARGET_EMAIL,
        "owner_user_id": target.owner_user_id,
        "profile_id": str(target.profile_id),
        "ledger_id": str(target.ledger_id),
        "ledger_counts": ledger_counts,
        "ledger_auxiliary_counts": auxiliary_counts,
        "rag_owned_counts": rag_inventory.owned_counts,
        "session_count": len(rag_inventory.session_ids),
        "automation_count": len(rag_inventory.automation_ids),
    }
    if dry_run:
        return result

    result["rag_deleted_counts"] = await reset_rag(
        rag_dsn, target.owner_user_id, rag_inventory
    )
    result["ledger_deleted_counts"] = await reset_ledger(target)
    result["removed_local_artifacts"] = remove_local_artifacts(
        home, target, rag_inventory.automation_ids
    )
    return result


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--home",
        type=Path,
        default=default_home(),
        help="Desktop data home (default: Vestry-Dev).",
    )
    parser.add_argument(
        "--pg-port",
        type=int,
        default=DEFAULT_PG_PORT,
        help=f"Desktop embedded PostgreSQL port (default: {DEFAULT_PG_PORT}).",
    )
    parser.add_argument(
        "--ledger-dsn",
        help="Explicit Ledger DSN; must be supplied together with --rag-dsn.",
    )
    parser.add_argument(
        "--rag-dsn",
        help="Explicit RAG DSN; must be supplied together with --ledger-dsn.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Show exact target and counts without deleting anything.",
    )
    return parser.parse_args()


def _database_runtime(
    args: argparse.Namespace,
) -> tuple[EmbeddedPostgres | None, str, str]:
    if bool(args.ledger_dsn) != bool(args.rag_dsn):
        raise RuntimeError("--ledger-dsn and --rag-dsn must be supplied together")
    if args.ledger_dsn and args.rag_dsn:
        return None, str(args.ledger_dsn), str(args.rag_dsn)

    launcher = EmbeddedPostgres(args.home.expanduser(), preferred_port=args.pg_port)
    runtime = launcher.ensure_running()
    launcher.ensure_database(runtime, LEDGER_DATABASE)
    launcher.ensure_database(runtime, RAG_DATABASE)
    return launcher, runtime.dsn(LEDGER_DATABASE), runtime.dsn(RAG_DATABASE)


def main() -> int:
    args = parse_args()
    launcher: EmbeddedPostgres | None = None

    async def _run(ledger_dsn: str, rag_dsn: str) -> dict[str, Any]:
        try:
            return await reset_onboarding_account(
                home=args.home,
                ledger_dsn=ledger_dsn,
                rag_dsn=rag_dsn,
                dry_run=args.dry_run,
            )
        finally:
            await close_ledger_engine()

    try:
        launcher, ledger_dsn, rag_dsn = _database_runtime(args)
        result = asyncio.run(_run(ledger_dsn, rag_dsn))
    except RuntimeError as exc:
        print(f"reset-onboarding refused: {exc}", file=sys.stderr)
        return 1
    finally:
        if launcher is not None:
            launcher.stop()
    print(json.dumps(result, indent=2, sort_keys=True, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
