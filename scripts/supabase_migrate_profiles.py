#!/usr/bin/env python3
"""Migrate legacy Vestry app users into Supabase Auth profiles.

The script intentionally probes both historical locations for ``app_users``.
Vestry's Alembic migration created the table on the ledger connection, while
runtime user code later queried it through the memory connection.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import secrets
from collections.abc import Iterable
from dataclasses import dataclass
from uuid import UUID

import asyncpg
import httpx


@dataclass(frozen=True, slots=True)
class LegacyUser:
    id: UUID
    username: str
    display_name: str | None
    avatar_url: str | None
    is_admin: bool
    is_active: bool


@dataclass(frozen=True, slots=True)
class SourceUsers:
    source: str
    users: tuple[LegacyUser, ...]


def placeholder_email(user: LegacyUser, domain: str) -> str:
    local = f"vestry-{str(user.id).replace('-', '')}"
    return f"{local}@{domain}"


def choose_source(ledger: SourceUsers, memory: SourceUsers) -> SourceUsers:
    if ledger.users and memory.users:
        ledger_ids = {user.id for user in ledger.users}
        memory_ids = {user.id for user in memory.users}
        if ledger_ids == memory_ids:
            return memory
        raise RuntimeError(
            "app_users exists in both ledger and memory with different rows; "
            "inspect manually before migrating"
        )
    if memory.users:
        return memory
    if ledger.users:
        return ledger
    raise RuntimeError("no legacy app_users rows found in ledger or memory")


async def fetch_app_users(dsn: str | None, *, source: str) -> SourceUsers:
    if not dsn:
        return SourceUsers(source=source, users=())
    conn = await asyncpg.connect(dsn)
    try:
        table_exists = await conn.fetchval(
            "SELECT to_regclass('app_users') IS NOT NULL"
        )
        if not table_exists:
            return SourceUsers(source=source, users=())
        rows = await conn.fetch(
            """
            SELECT id, username, display_name, avatar_url, is_admin, is_active
            FROM app_users
            ORDER BY created_at, id
            """
        )
    finally:
        await conn.close()
    return SourceUsers(
        source=source,
        users=tuple(
            LegacyUser(
                id=row["id"],
                username=row["username"],
                display_name=row["display_name"],
                avatar_url=row["avatar_url"],
                is_admin=bool(row["is_admin"]),
                is_active=bool(row["is_active"]),
            )
            for row in rows
        ),
    )


async def existing_profile_auth_user_id(
    conn: asyncpg.Connection,
    legacy_user_id: UUID,
) -> UUID | None:
    return await conn.fetchval(
        """
        SELECT auth_user_id
        FROM user_profiles
        WHERE legacy_app_user_id = $1
        """,
        legacy_user_id,
    )


async def create_supabase_auth_user(
    client: httpx.AsyncClient,
    *,
    supabase_url: str,
    secret_key: str,
    user: LegacyUser,
    email_domain: str,
) -> UUID:
    response = await client.post(
        f"{supabase_url.rstrip('/')}/auth/v1/admin/users",
        headers={
            "apikey": secret_key,
            "Authorization": f"Bearer {secret_key}",
            "Content-Type": "application/json",
        },
        json={
            "email": placeholder_email(user, email_domain),
            "password": secrets.token_urlsafe(32),
            "email_confirm": True,
            "user_metadata": {
                "legacy_app_user_id": str(user.id),
                "legacy_username": user.username,
            },
        },
    )
    response.raise_for_status()
    payload = response.json()
    auth_user_id = payload.get("id")
    if not isinstance(auth_user_id, str):
        raise RuntimeError("Supabase Auth admin response did not include user id")
    return UUID(auth_user_id)


async def upsert_profile(
    conn: asyncpg.Connection,
    *,
    auth_user_id: UUID,
    user: LegacyUser,
) -> None:
    await conn.execute(
        """
        INSERT INTO user_profiles (
            auth_user_id,
            username,
            display_name,
            avatar_url,
            is_admin,
            is_active,
            legacy_app_user_id,
            timezone
        )
        VALUES ($1, $2, $3, $4, $5, $6, $7, $8)
        ON CONFLICT (auth_user_id) DO UPDATE
        SET username = EXCLUDED.username,
            display_name = EXCLUDED.display_name,
            avatar_url = EXCLUDED.avatar_url,
            is_admin = EXCLUDED.is_admin,
            is_active = EXCLUDED.is_active,
            legacy_app_user_id = EXCLUDED.legacy_app_user_id,
            updated_at = NOW()
        """,
        auth_user_id,
        user.username,
        user.display_name,
        user.avatar_url,
        user.is_admin,
        user.is_active,
        user.id,
        "Asia/Hong_Kong",
    )


async def backfill_null_ledger_owner(
    conn: asyncpg.Connection,
    *,
    auth_user_ids_by_legacy_id: dict[UUID, UUID],
    ledger_owner_legacy_user_id: UUID | None,
) -> None:
    null_owner_count = await conn.fetchval(
        "SELECT COUNT(*) FROM ledgers WHERE owner_user_id IS NULL"
    )
    if not null_owner_count:
        return
    if ledger_owner_legacy_user_id is not None:
        owner_auth_user_id = auth_user_ids_by_legacy_id.get(ledger_owner_legacy_user_id)
        if owner_auth_user_id is None:
            raise RuntimeError("requested ledger owner legacy user was not migrated")
    elif len(auth_user_ids_by_legacy_id) == 1:
        owner_auth_user_id = next(iter(auth_user_ids_by_legacy_id.values()))
    else:
        raise RuntimeError(
            "target ledgers contain NULL owner_user_id values and multiple users "
            "were migrated; "
            "rerun with --ledger-owner-legacy-user-id"
        )
    await conn.execute(
        """
        UPDATE ledgers
        SET owner_user_id = $1
        WHERE owner_user_id IS NULL
        """,
        str(owner_auth_user_id),
    )
    print(f"backfilled ledgers.owner_user_id -> {owner_auth_user_id}")


async def migrate_profiles(
    *,
    legacy_ledger_dsn: str | None,
    legacy_memory_dsn: str | None,
    target_dsn: str,
    supabase_url: str,
    secret_key: str,
    email_domain: str,
    ledger_owner_legacy_user_id: UUID | None,
    dry_run: bool,
) -> SourceUsers:
    ledger, memory = await asyncio.gather(
        fetch_app_users(legacy_ledger_dsn, source="ledger"),
        fetch_app_users(legacy_memory_dsn, source="memory"),
    )
    selected = choose_source(ledger, memory)
    if dry_run:
        print(
            f"dry-run: selected {selected.source} app_users "
            f"({len(selected.users)} rows)"
        )
        for user in selected.users:
            email = placeholder_email(user, email_domain)
            print(f"dry-run: {user.username} -> {email}")
        return selected

    conn = await asyncpg.connect(target_dsn)
    try:
        auth_user_ids_by_legacy_id: dict[UUID, UUID] = {}
        async with httpx.AsyncClient(timeout=30.0) as client:
            for user in selected.users:
                auth_user_id = await existing_profile_auth_user_id(conn, user.id)
                if auth_user_id is None:
                    auth_user_id = await create_supabase_auth_user(
                        client,
                        supabase_url=supabase_url,
                        secret_key=secret_key,
                        user=user,
                        email_domain=email_domain,
                    )
                await upsert_profile(conn, auth_user_id=auth_user_id, user=user)
                auth_user_ids_by_legacy_id[user.id] = auth_user_id
                print(f"migrated: {user.username} -> {auth_user_id}")
        await backfill_null_ledger_owner(
            conn,
            auth_user_ids_by_legacy_id=auth_user_ids_by_legacy_id,
            ledger_owner_legacy_user_id=ledger_owner_legacy_user_id,
        )
    finally:
        await conn.close()
    return selected


def _env(name: str, *, required: bool = False) -> str | None:
    value = os.getenv(name)
    if required and not value:
        raise SystemExit(f"{name} is required")
    return value


def parse_args(argv: Iterable[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    default_ledger_owner = os.getenv("LEDGER_OWNER_LEGACY_USER_ID")
    parser.add_argument(
        "--legacy-ledger-dsn",
        default=_env("LEGACY_LEDGER_DATABASE_URL"),
    )
    parser.add_argument(
        "--legacy-memory-dsn",
        default=_env("LEGACY_MEMORY_DATABASE_URL"),
    )
    parser.add_argument("--target-dsn", default=_env("SUPABASE_MIGRATION_DATABASE_URL"))
    parser.add_argument("--supabase-url", default=_env("SUPABASE_URL"))
    parser.add_argument("--secret-key", default=_env("SUPABASE_SECRET_KEY"))
    parser.add_argument(
        "--email-domain",
        default=os.getenv("PLACEHOLDER_EMAIL_DOMAIN", "migration.invalid"),
    )
    parser.add_argument(
        "--ledger-owner-legacy-user-id",
        type=UUID,
        default=UUID(default_ledger_owner) if default_ledger_owner else None,
    )
    parser.add_argument("--dry-run", action="store_true")
    return parser.parse_args(argv)


async def amain(argv: Iterable[str] | None = None) -> None:
    args = parse_args(argv)
    if not args.target_dsn and not args.dry_run:
        raise SystemExit("SUPABASE_MIGRATION_DATABASE_URL or --target-dsn is required")
    if not args.supabase_url and not args.dry_run:
        raise SystemExit("SUPABASE_URL or --supabase-url is required")
    if not args.secret_key and not args.dry_run:
        raise SystemExit("SUPABASE_SECRET_KEY or --secret-key is required")
    await migrate_profiles(
        legacy_ledger_dsn=args.legacy_ledger_dsn,
        legacy_memory_dsn=args.legacy_memory_dsn,
        target_dsn=args.target_dsn or "postgresql://dry-run",
        supabase_url=args.supabase_url or "https://dry-run.supabase.co",
        secret_key=args.secret_key or "dry-run",
        email_domain=args.email_domain,
        ledger_owner_legacy_user_id=args.ledger_owner_legacy_user_id,
        dry_run=args.dry_run,
    )


if __name__ == "__main__":
    asyncio.run(amain())
