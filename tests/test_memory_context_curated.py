"""
PR2 — ``MemoryContext`` rendering for the curated tier.

Pure unit tests (no PostgreSQL): they only construct ``CuratedMemory`` and
``MemoryContext`` Pydantic models and inspect ``to_prompt_context()`` /
``is_empty``.

Why care about formatting in tests?
- The curated section is a *new* prompt block, and the AI critic Rule F
  (PR1) explicitly references "## Long-term memory about this user". If
  this header drifts the critic stops catching memory-as-fact violations
  silently.
- ``is_empty`` gates the conditional injection of MEMORY_HYGIENE_SECTION
  into ``build_unified_system_prompt`` — getting it wrong would make the
  cold-start prompt suddenly grow by ~80 lines.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from vestry.infrastructure.rag.models import (
    CuratedMemory,
    Interaction,
    MemoryContext,
)


def _make_curated(
    *,
    memory_type: str,
    title: str,
    body: str = "irrelevant body",
    user_id: str = "default",
) -> CuratedMemory:
    return CuratedMemory(
        id=uuid.uuid4(),
        user_id=user_id,
        memory_type=memory_type,
        title=title,
        body=body,
        source="agent_inline",
        confidence=0.8,
    )


# ------------------------------------------------------------------------
# is_empty
# ------------------------------------------------------------------------


def test_is_empty_true_when_no_curated_memories_either() -> None:
    assert MemoryContext().is_empty is True


def test_is_empty_false_when_only_curated_memories_present() -> None:
    """Curated memories alone must keep is_empty=False so
    build_unified_system_prompt still injects MEMORY_HYGIENE_SECTION."""
    ctx = MemoryContext(
        curated_memories=[
            _make_curated(memory_type="user_profile", title="HK founder")
        ]
    )
    assert ctx.is_empty is False


# ------------------------------------------------------------------------
# to_prompt_context — header + ordering
# ------------------------------------------------------------------------


def test_to_prompt_context_renders_long_term_memory_header() -> None:
    """Critic Rule F looks for this exact header — guard against drift."""
    ctx = MemoryContext(
        curated_memories=[
            _make_curated(memory_type="user_profile", title="HK founder"),
        ]
    )
    out = ctx.to_prompt_context()
    assert "## Long-term memory about this user:" in out
    assert "- [user_profile] HK founder" in out


def test_to_prompt_context_groups_and_orders_by_known_type() -> None:
    """Stable type ordering: user_profile → feedback → financial_state →
    playbook → unknown. The LLM was taught the same order in
    MEMORY_TAXONOMY_SECTION; reordering here would invalidate that
    teaching."""
    memories = [
        # Insertion order is intentionally jumbled.
        _make_curated(memory_type="playbook", title="bi-weekly review"),
        _make_curated(memory_type="weird_unknown_type", title="trailing"),
        _make_curated(memory_type="feedback", title="prefers terse"),
        _make_curated(memory_type="financial_state", title="runway 6mo"),
        _make_curated(memory_type="user_profile", title="HK founder"),
    ]
    ctx = MemoryContext(curated_memories=memories)
    out = ctx.to_prompt_context()
    lines = out.splitlines()

    bullet_lines = [ln for ln in lines if ln.startswith("- [")]
    assert bullet_lines == [
        "- [user_profile] HK founder",
        "- [feedback] prefers terse",
        "- [financial_state] runway 6mo",
        "- [playbook] bi-weekly review",
        "- [weird_unknown_type] trailing",
    ]


def test_to_prompt_context_respects_max_curated_cap() -> None:
    memories = [
        _make_curated(memory_type="feedback", title=f"feedback {i}")
        for i in range(20)
    ]
    ctx = MemoryContext(curated_memories=memories)
    out = ctx.to_prompt_context(max_curated=3)
    assert out.count("- [feedback]") == 3


def test_to_prompt_context_curated_section_precedes_session_section() -> None:
    """Curated context frames the turn — it must appear before
    ``## Recent in this session:`` so the LLM reads "who is this user"
    before "what did they just say"."""
    ctx = MemoryContext(
        curated_memories=[
            _make_curated(memory_type="user_profile", title="HK founder")
        ],
        session_interactions=[
            Interaction(
                interaction_id="i1",
                session_id="s1",
                query="how is my runway?",
                response_summary="Healthy.",
                tools_used=["quant_get_balance"],
                created_at=datetime.now(timezone.utc),
            )
        ],
    )
    out = ctx.to_prompt_context()
    curated_idx = out.index("## Long-term memory about this user:")
    session_idx = out.index("## Recent in this session:")
    assert curated_idx < session_idx


def test_to_prompt_context_renders_dream_financial_profile_separately() -> None:
    ctx = MemoryContext(
        curated_memories=[
            _make_curated(memory_type="user_profile", title="Birthday in June")
        ],
        dream_profile_sections=[
            {
                "key": "cashflow_profile",
                "title": "Cashflow Profile",
                "content": "Keeps a conservative cash buffer.",
                "order": 0,
            },
            {
                "key": "evidence_boundary",
                "title": "Evidence Boundary",
                "content": "No evidence payload is injected here.",
                "order": 4,
            },
        ],
    )

    out = ctx.to_prompt_context()

    assert "## Dream Financial Profile:" in out
    assert "- Cashflow Profile: Keeps a conservative cash buffer." in out
    assert "- [user_profile] Birthday in June" in out
    assert "evidence_payload" not in out


def test_to_prompt_context_no_curated_section_when_empty() -> None:
    """No empty header when the curated tier is disabled — keeps cold-start
    prompts clean. The other (non-curated) sections still render."""
    ctx = MemoryContext(
        session_interactions=[
            Interaction(
                interaction_id="i1",
                session_id="s1",
                query="hi",
                response_summary="hello",
                tools_used=[],
                created_at=datetime.now(timezone.utc),
            )
        ]
    )
    out = ctx.to_prompt_context()
    assert "Long-term memory about this user" not in out
    assert "## Recent in this session:" in out
