#!/usr/bin/env python3
"""Run the explicit cross-database RAG legacy-state hard cut.

Required deployment order while every Vestry writer is stopped:

1. ``prepare`` against the pre-0085 Ledger and the active RAG database.
2. ``alembic upgrade head`` against Ledger (must commit revision 0085).
3. ``finalize`` against the same two databases.
4. ``status`` must report ``completed`` before the backend is restarted.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from dataclasses import asdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Hard-cut legacy proposal approval snapshots and the retired "
            "Automation ledger tool across separate Ledger/RAG databases."
        ),
        epilog=(
            "Writers must remain stopped from prepare through finalize. "
            "The command fails closed on drift or ambiguity."
        ),
    )
    parser.add_argument("phase", choices=("prepare", "finalize", "status"))
    parser.add_argument("--ledger-dsn")
    parser.add_argument("--rag-dsn")
    parser.add_argument("--ledger-schema")
    parser.add_argument("--rag-schema")
    parser.add_argument("--automation-schema")
    parser.add_argument("--lock-timeout-seconds", type=int, default=15)
    parser.add_argument("--statement-timeout-seconds", type=int, default=900)
    parser.add_argument(
        "--confirm-writers-quiesced",
        action="store_true",
        help="Required for prepare/finalize; confirms all Vestry writers are stopped.",
    )
    return parser


async def _run(args: argparse.Namespace) -> object:
    from vestry.config import get_settings
    from vestry.infrastructure.rag.rag_legacy_state_cutover import (
        finalize_cutover,
        inspect_cutover,
        prepare_cutover,
    )

    settings = get_settings()
    common = {
        "ledger_dsn": args.ledger_dsn or settings.ledger_db_dsn,
        "rag_dsn": args.rag_dsn or settings.rag_dsn,
        "ledger_schema": args.ledger_schema or settings.ledger_db_schema or "public",
        "rag_schema": args.rag_schema,
        "automation_schema": args.automation_schema,
        "ledger_statement_cache_size": settings.ledger_db_statement_cache_size,
        "rag_statement_cache_size": settings.rag_statement_cache_size,
    }
    if args.phase == "status":
        return await inspect_cutover(**common)
    common["lock_timeout_seconds"] = args.lock_timeout_seconds
    common["statement_timeout_seconds"] = args.statement_timeout_seconds
    if args.phase == "prepare":
        return await prepare_cutover(**common)
    return await finalize_cutover(**common)


def main() -> int:
    parser = _parser()
    args = parser.parse_args()
    if args.phase != "status" and not args.confirm_writers_quiesced:
        parser.error(
            "prepare/finalize require --confirm-writers-quiesced; "
            "keep writers stopped across both phases and Ledger 0085"
        )
    result = asyncio.run(_run(args))
    print(json.dumps(asdict(result), ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
