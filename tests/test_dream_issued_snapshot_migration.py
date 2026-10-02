from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MIGRATION = ROOT / "supabase/migrations/20260821050000_dream_issued_snapshots_v3.sql"
BOOTSTRAP = ROOT / "supabase/bootstrap/002_memory_schema.sql"
LOCAL_SCHEMA = ROOT / "vestry/infrastructure/runtime_store/store.py"


def _normalized(path: Path) -> str:
    return " ".join(path.read_text(encoding="utf-8").lower().split())


def test_issued_snapshot_schema_is_immutable_scoped_and_retained() -> None:
    migration = _normalized(MIGRATION)

    assert (
        "create table if not exists public.rag_dream_consolidation_snapshots"
        in migration
    )
    assert (
        "expires_at timestamptz not null default (now() + interval '30 days')"
        in migration
    )
    assert "before update on public.rag_dream_consolidation_snapshots" in migration
    assert "dream_profile_evaluations_snapshot_fkey" in migration
    assert "foreign key (user_id, snapshot_id)" in migration
    assert "not valid" in migration
    assert (
        "alter table public.rag_dream_consolidation_snapshots enable row level security"
        in migration
    )
    assert "for select using (user_id = current_memory_user_id())" in migration
    assert "for insert with check (user_id = current_memory_user_id())" in migration
    assert "for delete using (user_id = current_memory_user_id())" in migration
    assert "revoke update on public.rag_dream_consolidation_snapshots" in migration


def test_issued_snapshot_contract_exists_in_all_schema_authorities() -> None:
    for schema in (_normalized(BOOTSTRAP), _normalized(LOCAL_SCHEMA)):
        assert "rag_dream_consolidation_snapshots" in schema
        assert (
            "expires_at timestamptz not null default (now() + interval '30 days')"
            in schema
        )
        assert "dream_profile_evaluations_snapshot_fkey" in schema
        assert "foreign key (user_id, snapshot_id)" in schema
        assert "before update on rag_dream_consolidation_snapshots" in schema
