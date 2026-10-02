from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BOOTSTRAP = ROOT / "supabase/bootstrap/002_memory_schema.sql"


def test_fresh_memory_schema_has_only_the_canonical_answer_pair() -> None:
    sql = BOOTSTRAP.read_text().lower()

    assert "document jsonb" in sql
    assert "attribution jsonb" in sql
    assert "answer_plain_text text" in sql
    assert "\n    markdown text," not in sql
    assert "rag_conversations_attribution_pair" in sql
    assert "rag_memory_short_attribution_pair" not in sql
    assert sql.count("document @> '{\"schema_version\": 2}'::jsonb") == 1
    assert sql.count("attribution @> '{\"schema_version\": 3}'::jsonb") == 1
    for legacy_column in (
        "parts jsonb",
        "facts jsonb",
        "verified_claims jsonb",
        "formula_fact_ids jsonb",
        "markdown_compat text",
    ):
        assert legacy_column not in sql


def test_memory_files_do_not_own_conversation_schema() -> None:
    assert not (ROOT / "vestry/infrastructure/rag").exists()
    store = (ROOT / "vestry/memories/store.py").read_text().lower()
    assert "rag_conversations" not in store
