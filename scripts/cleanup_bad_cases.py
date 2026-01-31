#!/usr/bin/env python3
"""
Cleanup script for removing incorrect tool selection records.

Problem: Historical records where "afford/buy" queries used quant_deep_scan
instead of quant_simulate_spending are misleading the LLM.

This script removes:
1. success_cases with wrong tool selection
2. conversation history with wrong tool selection
"""

import asyncio
import json

import asyncpg

from vestry.config import get_settings


async def cleanup_bad_cases() -> dict[str, int]:
    """
    Remove records where 'afford/buy' queries incorrectly used quant_deep_scan.

    Returns:
        Dict with counts of deleted records.
    """
    settings = get_settings()
    dsn = settings.rag_dsn

    conn = await asyncpg.connect(dsn)

    results = {
        "success_cases_deleted": 0,
        "conversations_deleted": 0,
        "success_cases_found": [],
        "conversations_found": [],
    }

    try:
        # ═══════════════════════════════════════════════════════════════════════
        # 1. Find and delete bad success_cases
        # ═══════════════════════════════════════════════════════════════════════
        print("\n[1/2] Scanning success_cases collection...")

        # Find records where document contains 'afford' or 'buy' patterns
        # AND tools include quant_deep_scan but NOT quant_simulate_spending
        bad_cases = await conn.fetch("""
            SELECT id, document, metadata
            FROM rag_documents
            WHERE collection = 'success_cases'
              AND (
                  document ILIKE '%can i afford%'
                  OR document ILIKE '%should i buy%'
                  OR document ILIKE '%afford a%'
                  OR document ILIKE '%afford an%'
              )
              AND metadata::text ILIKE '%quant_deep_scan%'
              AND metadata::text NOT ILIKE '%quant_simulate_spending%'
        """)

        for case in bad_cases:
            print(f"  Found bad case: {case['id']}")
            print(f"    Document preview: {case['document'][:100]}...")
            results["success_cases_found"].append(case["id"])

        if bad_cases:
            delete_ids = [case["id"] for case in bad_cases]
            result = await conn.execute("""
                DELETE FROM rag_documents
                WHERE id = ANY($1)
            """, delete_ids)
            results["success_cases_deleted"] = int(result.split()[-1])
            print(f"  Deleted {results['success_cases_deleted']} bad success_cases")
        else:
            print("  No bad success_cases found")

        # ═══════════════════════════════════════════════════════════════════════
        # 2. Find and delete bad conversation history
        # ═══════════════════════════════════════════════════════════════════════
        print("\n[2/2] Scanning rag_conversations...")

        bad_conversations = await conn.fetch("""
            SELECT id, query, tools_used
            FROM rag_conversations
            WHERE (
                query ILIKE '%can i afford%'
                OR query ILIKE '%should i buy%'
                OR query ILIKE '%afford a%'
                OR query ILIKE '%afford an%'
            )
            AND 'quant_deep_scan' = ANY(tools_used)
            AND NOT 'quant_simulate_spending' = ANY(tools_used)
        """)

        for conv in bad_conversations:
            print(f"  Found bad conversation: {conv['id']}")
            print(f"    Query: {conv['query'][:80]}...")
            print(f"    Tools: {conv['tools_used']}")
            results["conversations_found"].append(conv["id"])

        if bad_conversations:
            delete_ids = [conv["id"] for conv in bad_conversations]
            result = await conn.execute("""
                DELETE FROM rag_conversations
                WHERE id = ANY($1)
            """, delete_ids)
            results["conversations_deleted"] = int(result.split()[-1])
            print(f"  Deleted {results['conversations_deleted']} bad conversations")
        else:
            print("  No bad conversations found")

    finally:
        await conn.close()

    return results


async def preview_only() -> None:
    """Preview what would be deleted without actually deleting."""
    settings = get_settings()
    dsn = settings.rag_dsn

    conn = await asyncpg.connect(dsn)

    try:
        print("\n=== PREVIEW MODE (no deletions) ===\n")

        # Success cases
        print("[1/2] Bad success_cases:")
        cases = await conn.fetch("""
            SELECT id, document, metadata
            FROM rag_documents
            WHERE collection = 'success_cases'
              AND (
                  document ILIKE '%can i afford%'
                  OR document ILIKE '%should i buy%'
                  OR document ILIKE '%afford a%'
                  OR document ILIKE '%afford an%'
              )
              AND metadata::text ILIKE '%quant_deep_scan%'
              AND metadata::text NOT ILIKE '%quant_simulate_spending%'
        """)
        for case in cases:
            print(f"  ID: {case['id']}")
            print(f"  Document: {case['document'][:150]}...")
            metadata = json.loads(case["metadata"]) if case["metadata"] else {}
            print(f"  Tools: {metadata.get('tools_used', [])}")
            print()

        if not cases:
            print("  (none found)")

        # Conversations
        print("\n[2/2] Bad conversations:")
        convs = await conn.fetch("""
            SELECT id, query, tools_used, created_at
            FROM rag_conversations
            WHERE (
                query ILIKE '%can i afford%'
                OR query ILIKE '%should i buy%'
                OR query ILIKE '%afford a%'
                OR query ILIKE '%afford an%'
            )
            AND 'quant_deep_scan' = ANY(tools_used)
            AND NOT 'quant_simulate_spending' = ANY(tools_used)
            ORDER BY created_at DESC
        """)
        for conv in convs:
            print(f"  ID: {conv['id']}")
            print(f"  Query: {conv['query']}")
            print(f"  Tools: {conv['tools_used']}")
            print(f"  Created: {conv['created_at']}")
            print()

        if not convs:
            print("  (none found)")

        print(f"\nTotal: {len(cases)} success_cases, {len(convs)} conversations would be deleted")

    finally:
        await conn.close()


if __name__ == "__main__":
    import sys

    if len(sys.argv) > 1 and sys.argv[1] == "--preview":
        asyncio.run(preview_only())
    elif len(sys.argv) > 1 and sys.argv[1] == "--delete":
        results = asyncio.run(cleanup_bad_cases())
        print("\n=== CLEANUP COMPLETE ===")
        print(f"Success cases deleted: {results['success_cases_deleted']}")
        print(f"Conversations deleted: {results['conversations_deleted']}")
    else:
        print("Usage:")
        print("  python scripts/cleanup_bad_cases.py --preview  # Preview what would be deleted")
        print("  python scripts/cleanup_bad_cases.py --delete   # Actually delete records")
