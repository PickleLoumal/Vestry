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
import sys
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from vestry.application.admin import reset_account as _reset
from vestry.application.admin.reset_account import (
    inspect_runtime as inspect_rag,
)
from vestry.application.admin.reset_account import (
    remove_local_artifacts,
)
from vestry.application.admin.reset_account import (
    reset_runtime as reset_rag,
)
from vestry.desktop.embedded_pg import EmbeddedPostgres

TARGET_EMAIL = "onboarding-test-20260713011523@example.com"
TARGET_USERNAME = "onboarding-test-20260713011523"
TARGET_AUTH_USER_ID = UUID("c119c043-2f16-45a2-886c-4d8d6cf48f6d")
DEFAULT_TIMEZONE = "Asia/Hong_Kong"
DEFAULT_PG_PORT = 5842
LEDGER_DATABASE = "vestry_ledger"
RAG_DATABASE = "vestry_rag"


ResetTarget = _reset.ResetTarget
RagInventory = _reset.RuntimeInventory
_owned_columns = _reset._owned_columns
_runtime_owned_counts = _reset._runtime_owned_counts
_runtime_session_ids = _reset._runtime_session_ids
_delete_owned = _reset._delete_owned
_delete_session_projection_rows = _reset._delete_session_projection_rows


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


async def inspect_ledger():
    return await _reset.inspect_ledger(str(TARGET_AUTH_USER_ID), ledger_session)


async def reset_ledger(target):
    return await _reset.reset_ledger(target, ledger_session)


async def reset_onboarding_account(
    *, home: Path, ledger_dsn: str, runtime_dsn: str, dry_run: bool
) -> dict[str, Any]:
    home = home.expanduser()
    await initialize_ledger_engine(ledger_dsn)

    target, ledger_counts, auxiliary_counts = await inspect_ledger()
    rag_inventory = await inspect_rag(runtime_dsn, target.owner_user_id)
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
        runtime_dsn, target.owner_user_id, rag_inventory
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
    if bool(args.ledger_dsn) != bool(args.runtime_dsn):
        raise RuntimeError("--ledger-dsn and --rag-dsn must be supplied together")
    if args.ledger_dsn and args.runtime_dsn:
        return None, str(args.ledger_dsn), str(args.runtime_dsn)

    launcher = EmbeddedPostgres(args.home.expanduser(), preferred_port=args.pg_port)
    runtime = launcher.ensure_running()
    launcher.ensure_database(runtime, LEDGER_DATABASE)
    launcher.ensure_database(runtime, RAG_DATABASE)
    return launcher, runtime.dsn(LEDGER_DATABASE), runtime.dsn(RAG_DATABASE)


def main() -> int:
    args = parse_args()
    launcher: EmbeddedPostgres | None = None

    async def _run(ledger_dsn: str, runtime_dsn: str) -> dict[str, Any]:
        try:
            return await reset_onboarding_account(
                home=args.home,
                ledger_dsn=ledger_dsn,
                runtime_dsn=runtime_dsn,
                dry_run=args.dry_run,
            )
        finally:
            await close_ledger_engine()

    try:
        launcher, ledger_dsn, runtime_dsn = _database_runtime(args)
        result = asyncio.run(_run(ledger_dsn, runtime_dsn))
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
