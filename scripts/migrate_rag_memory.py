#!/usr/bin/env python3
"""
RAG Memory Tiered Migration Script.

Migrates data from flat rag_conversations to the three-tier memory system:
  rag_memory_short   — raw interactions (with 7-day TTL)
  rag_memory_long    — LLM-compressed session digests
  rag_memory_entity  — (populated by pipeline, not migration)

Usage:
    python scripts/migrate_rag_memory.py [--dry-run] [--batch-size=100]

Safety:
    - Idempotent: safe to run multiple times
    - Copies only canonical document + attribution answer payloads
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

# Ensure project root is on sys.path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


async def main(dry_run: bool = False, batch_size: int = 100) -> None:
    from vestry.config import get_settings
    from vestry.infrastructure.rag.memory import MemoryService

    settings = get_settings()
    print(f"RAG DSN: ...@{settings.rag_dsn.split('@')[-1]}")
    print(f"Dry run: {dry_run}")
    print(f"Batch size: {batch_size}")
    print()

    # Create MemoryService with tiered=True to ensure tables exist
    svc = MemoryService(use_tiered_memory=True)
    await svc.initialize()

    import asyncpg

    pool = await asyncpg.create_pool(settings.rag_dsn, min_size=1, max_size=3)

    async with pool.acquire() as conn:
        # Step 1: Check if rag_conversations exists and has data
        exists = await conn.fetchval(
            "SELECT EXISTS ("
            "SELECT 1 FROM information_schema.tables "
            "WHERE table_name = 'rag_conversations')"
        )
        if not exists:
            print("rag_conversations table does not exist. Nothing to migrate.")
            await pool.close()
            await svc.close()
            return

        legacy_approvals_column = await conn.fetchval(
            "SELECT EXISTS ("
            "SELECT 1 FROM pg_catalog.pg_attribute "
            "WHERE attrelid = to_regclass('rag_conversations') "
            "AND attname = 'approvals' "
            "AND NOT attisdropped)"
        )
        if legacy_approvals_column:
            await pool.close()
            await svc.close()
            raise RuntimeError(
                "rag_conversations.approvals still exists; run "
                "scripts/migrate_rag_legacy_state.py through finalize "
                "before migrating RAG memory tiers"
            )

        total = await conn.fetchval("SELECT COUNT(*) FROM rag_conversations")
        print(f"Found {total} interactions in rag_conversations.")

        if total == 0:
            print("No data to migrate.")
            await pool.close()
            await svc.close()
            return

        # Step 2: Migrate to rag_memory_short (batch INSERT...SELECT)
        already_migrated = await conn.fetchval(
            "SELECT COUNT(*) FROM rag_memory_short"
        )
        to_migrate = total - already_migrated
        print(f"Already in rag_memory_short: {already_migrated}")
        print(f"To migrate: {to_migrate}")

        if to_migrate > 0 and not dry_run:
            migrated = 0
            offset = 0
            while offset < total:
                result = await conn.execute(
                    f"""
                    INSERT INTO rag_memory_short
                    (id, session_id, query, response_summary, tools_used,
                     output_schema, answer_plain_text, thinking_steps,
                     thinking_start_ms, reasoning_text, interaction_kind,
                     interaction_metadata, tool_permissions,
                     document, attribution, embedding, success,
                     importance_weight, created_at, expires_at)
                    SELECT id, session_id, query, response_summary, tools_used,
                           output_schema, answer_plain_text, thinking_steps,
                           thinking_start_ms, reasoning_text, interaction_kind,
                           interaction_metadata, tool_permissions,
                           document, attribution, embedding, success, 1.0, created_at,
                           created_at + INTERVAL '7 days'
                    FROM rag_conversations
                    ORDER BY created_at
                    LIMIT {batch_size} OFFSET {offset}
                    ON CONFLICT (id) DO NOTHING
                    """,
                )
                count = int(result.split()[-1])
                migrated += count
                offset += batch_size
                print(f"  Migrated batch: {offset}/{total} ({count} inserted)")

            print(f"Total migrated to rag_memory_short: {migrated}")
        elif dry_run:
            print("[DRY RUN] Would migrate interactions to rag_memory_short")

        # Step 3: Generate digests for sessions with >= 5 interactions
        print()
        print("Generating session digests...")
        sessions = await conn.fetch(
            """
            SELECT session_id, COUNT(*) as cnt,
                   MIN(created_at) as first,
                   MAX(created_at) as last
            FROM rag_memory_short
            GROUP BY session_id
            HAVING COUNT(*) >= 5
            ORDER BY MAX(created_at) DESC
            """
        )
        print(f"Found {len(sessions)} sessions eligible for digest.")

        if sessions and not dry_run:
            from vestry.infrastructure.rag.digest import SessionDigestService

            digest_svc = SessionDigestService(memory_service=svc)
            digested = 0
            for row in sessions:
                sid = row["session_id"]
                # Check if digest already exists
                existing = await conn.fetchval(
                    "SELECT COUNT(*) FROM rag_memory_long WHERE session_id = $1", sid
                )
                if existing > 0:
                    print(f"  Session {sid[:8]}... already digested, skipping")
                    continue

                try:
                    digest = await digest_svc.maybe_digest_session(sid, force=True)
                    if digest:
                        digested += 1
                        print(
                            f"  Digested session {sid[:8]}... "
                            f"({row['cnt']} interactions)"
                        )
                except Exception as e:
                    print(f"  Failed to digest {sid[:8]}...: {e}")

            print(f"Total digested: {digested}")
        elif dry_run:
            print(f"[DRY RUN] Would digest {len(sessions)} sessions")

        # Step 4: Mark digested short interactions
        if not dry_run:
            for row in sessions:
                sid = row["session_id"]
                has_digest = await conn.fetchval(
                    "SELECT COUNT(*) FROM rag_memory_long WHERE session_id = $1", sid
                )
                if has_digest > 0:
                    await conn.execute(
                        """
                        UPDATE rag_memory_short
                        SET expires_at = NOW() + INTERVAL '7 days'
                        WHERE session_id = $1 AND expires_at > NOW() + INTERVAL '7 days'
                        """,
                        sid,
                    )

    print()
    print("Migration complete.")
    print("To enable tiered memory, set USE_TIERED_MEMORY=true in config/.env.local")

    await pool.close()
    await svc.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Migrate RAG memory to tiered system"
    )
    parser.add_argument(
        "--dry-run", action="store_true", help="Preview without changes"
    )
    parser.add_argument(
        "--batch-size", type=int, default=100, help="Batch size"
    )
    args = parser.parse_args()

    asyncio.run(main(dry_run=args.dry_run, batch_size=args.batch_size))
