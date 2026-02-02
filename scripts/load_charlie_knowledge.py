#!/usr/bin/env python3
"""
Standalone script to load Charlie CFO knowledge into rag_knowledge.

Usage:
    python scripts/load_charlie_knowledge.py
"""

import asyncio
import sys
from pathlib import Path

# Add project root to path BEFORE any vestry imports
project_root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(project_root))


async def main():
    # Import directly from submodules (vestry/__init__.py triggers full app startup)
    from vestry.infrastructure.rag.knowledge_store import KnowledgeStore
    from vestry.infrastructure.rag.loaders.charlie_loader import (
        build_charlie_entries,
        _find_charlie_dir,
    )

    print("🔄 Initializing KnowledgeStore...")
    store = KnowledgeStore()
    await store.initialize()

    try:
        skill_dir = _find_charlie_dir(Path(__file__).resolve())
        print(f"📁 Loading from: {skill_dir}")

        entries = build_charlie_entries(skill_dir)
        print(f"📝 Found {len(entries)} knowledge entries")

        if not entries:
            print("⚠️  No entries to index")
            return

        indexed = await store.upsert(entries)
        print(f"✅ Indexed {indexed} Charlie knowledge entries")

        # Show what was indexed
        print("\n📋 Indexed entries:")
        for entry in entries:
            print(f"   - {entry.id}: {entry.title[:50]}...")

    finally:
        await store.close()


if __name__ == "__main__":
    asyncio.run(main())
