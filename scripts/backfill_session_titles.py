"""
Back-fill missing chat session titles with the same one-time generator used by chat.

Usage:
  python scripts/backfill_session_titles.py --dry-run
  python scripts/backfill_session_titles.py --apply
  python scripts/backfill_session_titles.py --apply --limit 50
  python scripts/backfill_session_titles.py --apply --actor dev-token

Requires the normal Vestry provider and RAG database environment.
"""

# ruff: noqa: E402
# Imports after repo-root + dotenv setup (same pattern as other scripts/).

from __future__ import annotations

import argparse
import asyncio
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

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

from vestry.application.services.session_titles import (
    ProviderSessionTitleGenerator,
    SessionTitleService,
)
from vestry.infrastructure.rag.memory import MemoryService
from vestry.orchestrator.chat_model_modes import resolve_chat_model_mode
from vestry.orchestrator.langgraph.providers.base import ProviderRegistry


@dataclass(frozen=True)
class BackfillSessionTitlesResult:
    candidates: int
    generated: int
    written: int


async def backfill_session_titles(
    *,
    memory: Any,
    title_service: SessionTitleService,
    apply: bool,
    limit: int,
    actor: str | None = None,
) -> BackfillSessionTitlesResult:
    candidates = await memory.list_session_title_backfill_candidates(
        limit=limit,
        user_id=actor,
    )
    generated = 0
    written = 0
    for candidate in candidates:
        result = await title_service.generate_title(
            first_user_query=candidate["first_user_query"],
            assistant_response_excerpt=candidate.get("assistant_response_excerpt", ""),
        )
        generated += 1
        if not apply:
            print(f"would title {candidate['session_id']}: {result.title!r}")
            continue
        did_write = await memory.complete_session_title_generation(
            candidate["session_id"],
            title=result.title,
            title_status=result.status,
            title_source=result.source,
            title_error=result.error,
            user_id=actor,
        )
        if did_write:
            written += 1
    return BackfillSessionTitlesResult(
        candidates=len(candidates),
        generated=generated,
        written=written,
    )


def _parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "--dry-run",
        action="store_true",
        help=(
            "Generate/report titles only "
            "(default if neither --apply nor --dry-run given)."
        ),
    )
    p.add_argument("--apply", action="store_true", help="Persist generated titles.")
    p.add_argument(
        "--limit",
        type=int,
        default=100,
        help="Max sessions to process.",
    )
    p.add_argument(
        "--actor",
        default=None,
        help="Only process sessions owned by this actor/user id.",
    )
    return p.parse_args()


async def _main() -> int:
    args = _parse_args()
    persist = bool(args.apply) and not bool(args.dry_run)
    mode = "applied" if persist else "dry-run"

    provider_registry = ProviderRegistry()
    fast_mode = resolve_chat_model_mode("fast")
    memory = MemoryService()
    title_service = SessionTitleService(
        generator=ProviderSessionTitleGenerator(
            provider_resolver=provider_registry.resolve,
            provider=fast_mode.provider.value,
            provider_model=fast_mode.provider_model,
        )
    )
    try:
        result = await backfill_session_titles(
            memory=memory,
            title_service=title_service,
            apply=persist,
            limit=args.limit,
            actor=args.actor,
        )
    finally:
        await provider_registry.close()

    print(
        f"\n=== backfill_session_titles ({mode}) ===\n"
        f"candidate sessions : {result.candidates}\n"
        f"titles generated   : {result.generated}\n"
        f"titles written     : {result.written}\n"
        f"actor              : {args.actor or '<default>'}\n"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(_main()))
