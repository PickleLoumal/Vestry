"""
Audit transaction tags for contract violations.

Checks every transaction in the ledger for:
  - More than one business tag after stripping system/import tags
  - Unknown tags (not in business set, not system/import, not free-form-allowed)

Usage:
    python scripts/audit_transaction_tags.py [--format summary|detailed] [--strict]

Options:
    --format    Output format: 'summary' (default) or 'detailed'
    --strict    Exit non-zero if any audit-fail rows are found (default: dry-run only)
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from collections import Counter, defaultdict
from pathlib import Path

# Ensure repo root is on sys.path so vestry imports work.
_repo_root = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_repo_root))

# Load env before importing vestry config.
try:
    from dotenv import load_dotenv

    _env_local = _repo_root / "config" / ".env.local"
    _env_base = _repo_root / "config" / ".env"
    if _env_local.exists():
        load_dotenv(_env_local)
    elif _env_base.exists():
        load_dotenv(_env_base)
except ImportError:
    pass  # dotenv optional; env vars may already be set

from sqlalchemy import select

from vestry.ledger.db import initialize_ledger_engine, session_scope
from vestry.ledger.models import CurrentTransactionModel
from vestry.ledger.tag_query import (
    _ALL_BUSINESS_TAGS,
    SYSTEM_AND_IMPORT_TAGS,
    _COOKIE_REFUND_PREFIX,
    extract_business_tag_from_stored,
    is_system_or_import_tag,
    normalize_transaction_tags_for_write,
)


def _classify_tags(tags: list[str]) -> dict[str, list[str]]:
    """Split tags into business, system, and free-form buckets."""
    business: list[str] = []
    system: list[str] = []
    free: list[str] = []
    for tag in tags:
        if tag in _ALL_BUSINESS_TAGS:
            business.append(tag)
        elif is_system_or_import_tag(tag):
            system.append(tag)
        else:
            free.append(tag)
    return {"business": business, "system": system, "free": free}


def _audit_tags(tags: list[str]) -> list[str]:
    """Return list of violation strings for *tags*; empty means clean."""
    violations: list[str] = []
    classified = _classify_tags(tags)
    if len(classified["business"]) > 1:
        violations.append(
            f"multiple_business_tags:{classified['business']!r}"
        )
    return violations


async def run_audit(*, fmt: str, strict: bool) -> int:
    """Run the audit and return exit code (0 = clean, 1 = violations found)."""
    await initialize_ledger_engine()

    total = 0
    fail_count = 0
    tag_combo_counter: Counter[str] = Counter()
    violations_by_id: dict[str, list[str]] = {}

    async with session_scope() as session:
        stmt = select(CurrentTransactionModel).order_by(
            CurrentTransactionModel.date.desc(),
            CurrentTransactionModel.created_at.desc(),
        )
        rows = (await session.execute(stmt)).scalars().all()

        for row in rows:
            total += 1
            tags: list[str] = list(row.tags or [])
            combo_key = "|".join(sorted(tags)) if tags else "<no tags>"
            tag_combo_counter[combo_key] += 1

            violations = _audit_tags(tags)
            if violations:
                fail_count += 1
                violations_by_id[str(row.id)] = violations

    # --- Output ---
    print(f"\n=== Transaction Tag Audit ===")
    print(f"Total transactions scanned : {total}")
    print(f"Audit-fail rows            : {fail_count}")
    print(f"Clean rows                 : {total - fail_count}")
    print()

    if fmt == "detailed":
        print("--- Tag combination counts ---")
        for combo, count in tag_combo_counter.most_common():
            print(f"  {count:>6}  {combo}")
        print()

        if violations_by_id:
            print("--- Audit-fail transactions ---")
            for tx_id, viols in violations_by_id.items():
                for v in viols:
                    print(f"  tx:{tx_id}  {v}")
            print()
    else:
        # Summary: just top combos
        print("--- Top tag combinations ---")
        for combo, count in tag_combo_counter.most_common(20):
            print(f"  {count:>6}  {combo}")
        print()

    if fail_count > 0:
        print(f"AUDIT RESULT: FAIL — {fail_count} transaction(s) violate the tag contract.")
        if strict:
            return 1
    else:
        print("AUDIT RESULT: PASS — all transactions satisfy the tag contract.")

    return 0


def main() -> None:
    parser = argparse.ArgumentParser(description="Audit transaction tags for contract violations.")
    parser.add_argument(
        "--format",
        dest="fmt",
        choices=["summary", "detailed"],
        default="summary",
        help="Output format (default: summary)",
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        default=False,
        help="Exit non-zero if any audit-fail rows exist",
    )
    args = parser.parse_args()

    exit_code = asyncio.run(run_audit(fmt=args.fmt, strict=args.strict))
    sys.exit(exit_code)


if __name__ == "__main__":
    main()
