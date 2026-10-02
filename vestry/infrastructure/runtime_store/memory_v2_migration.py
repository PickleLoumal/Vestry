"""Apply the same forward-only Memory V2 migration on desktop and cloud."""

from pathlib import Path


async def migrate_memory_v2(runtime) -> None:
    source = (Path(__file__).resolve().parents[3] / "supabase/migrations/20260930010000_memory_v2_hardcut.sql").read_text()
    sql = source.split("-- vestry-memory-v2:core:start", 1)[1].split("-- vestry-memory-v2:core:end", 1)[0]
    async with runtime._connection() as db, db.transaction():
        await db.execute("SELECT pg_advisory_xact_lock(hashtext('vestry_memory_v2_cutover'))")
        await db.execute(sql)
