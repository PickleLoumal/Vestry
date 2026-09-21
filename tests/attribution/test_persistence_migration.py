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
    assert "rag_memory_short_attribution_pair" in sql
    assert sql.count("document @> '{\"schema_version\": 2}'::jsonb") == 2
    assert sql.count("attribution @> '{\"schema_version\": 3}'::jsonb") == 2
    for legacy_column in (
        "parts jsonb",
        "facts jsonb",
        "verified_claims jsonb",
        "formula_fact_ids jsonb",
        "markdown_compat text",
    ):
        assert legacy_column not in sql


def test_document_store_does_not_also_own_conversation_schema() -> None:
    document_store = (ROOT / "vestry/infrastructure/rag/store.py").read_text().lower()

    assert "create table if not exists rag_conversations" not in document_store
