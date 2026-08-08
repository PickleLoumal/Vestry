"""
Back-fill business tags on expense rows that are "unbudgeted" for tag budgets.

In `/budgets/comparison` with `scope_family=tag`, spend without any of the canonical
business tags (after stripping system/import markers) is counted as **Unbudgeted**.
This script finds current posted expense revisions with no business tag, appends
one default long-form tag (default: `日常开支`), and optionally clears
`exclude_from_budget`.

Usage:
  python scripts/backfill_unbudgeted_expense_tags.py --dry-run
  python scripts/backfill_unbudgeted_expense_tags.py --apply
  python scripts/backfill_unbudgeted_expense_tags.py --apply --default-tag 固定支出
  python scripts/backfill_unbudgeted_expense_tags.py --apply --clear-exclude-from-budget

Requires `LEDGER_DB_DSN` (or `config/.env.local` / `config/.env` via dotenv).
"""

# ruff: noqa: E402
# Imports after repo-root + dotenv setup (same pattern as other scripts/).

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path
from uuid import UUID

# Ensure repo root is on sys.path
_repo_root = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_repo_root))

try:
    from dotenv import load_dotenv

    _env_local = _repo_root / "config" / ".env.local"
    _env_base = _repo_root / "config" / ".env"
    if _env_local.exists():
        load_dotenv(_env_local)
    elif _env_base.exists():
        load_dotenv(_env_base)
except ImportError:
    pass

from sqlalchemy import select

from vestry.application.services.transaction_write import LedgerTransactionModule
from vestry.ledger.db import (
    close_ledger_engine,
    get_async_session_factory,
    initialize_ledger_engine,
    session_scope,
)
from vestry.ledger.models import CurrentTransactionModel
from vestry.ledger.tag_query import (
    CANONICAL_LEDGER_TAGS,
    extract_business_tag_from_stored,
    long_business_tag_label,
    normalize_transaction_tags_for_write,
)


def _parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "--dry-run",
        action="store_true",
        help="List changes only (default if neither --apply nor --dry-run given).",
    )
    p.add_argument(
        "--apply",
        action="store_true",
        help="Persist updates (commits one transaction).",
    )
    p.add_argument(
        "--default-tag",
        default="日常开支",
        help="Long-form business tag to append (must be one of canonical ledger tags).",
    )
    p.add_argument(
        "--ledger-id",
        default=None,
        help="Only process transactions for this ledger UUID.",
    )
    p.add_argument(
        "--clear-exclude-from-budget",
        action="store_true",
        help="Also set exclude_from_budget=false on updated rows.",
    )
    p.add_argument(
        "--limit",
        type=int,
        default=0,
        help="Max rows to update (0 = no limit).",
    )
    return p.parse_args()


async def _main() -> int:
    args = _parse_args()
    apply = bool(args.apply)
    dry_run = bool(args.dry_run) or not apply

    default_long = long_business_tag_label(args.default_tag.strip())
    if default_long not in CANONICAL_LEDGER_TAGS:
        allowed = list(CANONICAL_LEDGER_TAGS)
        err = (
            f"error: --default-tag must normalize to one of {allowed!r}; "
            f"got {default_long!r}"
        )
        print(err, file=sys.stderr)
        return 2

    ledger_uuid: UUID | None = None
    if args.ledger_id:
        try:
            ledger_uuid = UUID(str(args.ledger_id).strip())
        except ValueError:
            print(f"error: invalid --ledger-id {args.ledger_id!r}", file=sys.stderr)
            return 2

    await initialize_ledger_engine()

    updated = 0
    would_update = 0
    skipped_multi = 0
    examined = 0

    async def _process(session, persist: bool) -> None:
        nonlocal examined, updated, would_update, skipped_multi
        stmt = select(CurrentTransactionModel).where(
            CurrentTransactionModel.type == "expense"
        )
        if ledger_uuid is not None:
            stmt = stmt.where(CurrentTransactionModel.ledger_id == ledger_uuid)
        stmt = stmt.order_by(
            CurrentTransactionModel.date.asc(),
            CurrentTransactionModel.created_at.asc(),
        )
        rows = (await session.execute(stmt)).scalars().all()

        for row in rows:
            examined += 1
            tags: list[str] = list(row.tags or [])
            if extract_business_tag_from_stored(tags) is not None:
                continue
            try:
                new_tags = normalize_transaction_tags_for_write([*tags, default_long])
            except ValueError:
                skipped_multi += 1
                msg = (
                    f"skip {row.id}: cannot normalize tags "
                    f"(multiple business tags?): {tags!r}"
                )
                print(msg, file=sys.stderr)
                continue

            if new_tags == tags:
                continue

            if persist:
                payload: dict[str, object] = {"tags": new_tags}
                if args.clear_exclude_from_budget:
                    payload["exclude_from_budget"] = False
                result = await LedgerTransactionModule(
                    ledger_id=str(row.ledger_id)
                ).revise(
                    str(row.id),
                    payload,
                    session=session,
                    ledger_id=row.ledger_id,
                )
                if not result.get("success"):
                    raise RuntimeError(f"Failed to revise transaction {row.id}")
                updated += 1
                if args.limit and updated >= args.limit:
                    break
            else:
                would_update += 1
                print(
                    f"would update {row.id} date={row.date} "
                    f"tags {tags!r} -> {new_tags!r}"
                )
                if args.limit and would_update >= args.limit:
                    break

    if dry_run:
        session_factory = get_async_session_factory()
        async with session_factory() as session:
            await _process(session, persist=False)
            await session.rollback()
    else:
        async with session_scope() as session:
            await _process(session, persist=True)

    await close_ledger_engine()

    mode = "dry-run" if dry_run else "applied"
    print(
        f"\n=== backfill_unbudgeted_expense_tags ({mode}) ===\n"
        f"examined expense rows : {examined}\n"
        f"rows to update        : {would_update if dry_run else updated}\n"
        f"skipped (bad tags)    : {skipped_multi}\n"
        f"default tag           : {default_long!r}\n"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(_main()))
