"""Tests for the curated-memory taxonomy / hygiene prompt fragments and
their wiring into the orchestrator + critic + scout system prompts.

These tests are pure string assertions — they do not exercise the LLM. The
goal is to guarantee that:

1. The four memory types are present in the taxonomy block.
2. ``WHAT_NOT_TO_SAVE`` explicitly forbids turn-local evidence refs and
   attribution authoring markers.
3. ``build_unified_system_prompt`` only injects the hygiene block when
   real memory content is available (cold-start prompts must stay lean).
4. ``SCOUT_SYNTHESIZER`` carries a MEMORY HANDLING contract so memory
   never leaks into ``extracted_price`` / citations.
"""

from __future__ import annotations

from vestry.orchestrator.prompts.memory_taxonomy import (
    MEMORY_FRESHNESS_TEMPLATE,
    MEMORY_HYGIENE_SECTION,
    MEMORY_TAXONOMY_SECTION,
    MEMORY_TYPES,
    TRUSTING_RECALL_SECTION,
    WHAT_NOT_TO_SAVE_SECTION,
)
from vestry.orchestrator.prompts.system import (
    MEMORY_HYGIENE_PROMPT_SECTION,
    build_unified_system_prompt,
)
from vestry.orchestrator.tools_remember import render_remember_tool_description
from vestry.prompts import get_prompt
from vestry.prompts.scout.synthesizer import SCOUT_SYNTHESIZER

# ---------------------------------------------------------------------------
# Taxonomy module
# ---------------------------------------------------------------------------


def test_memory_types_are_the_four_curated_categories() -> None:
    assert MEMORY_TYPES == ("user_profile", "feedback", "financial_state", "playbook")


def test_taxonomy_section_lists_four_types() -> None:
    for memory_type in MEMORY_TYPES:
        assert f"<name>{memory_type}</name>" in MEMORY_TAXONOMY_SECTION, (
            f"Taxonomy block is missing the {memory_type!r} type"
        )


def test_what_not_to_save_blocks_local_attribution_syntax() -> None:
    assert "[value:" not in WHAT_NOT_TO_SAVE_SECTION
    assert "[cite:" not in WHAT_NOT_TO_SAVE_SECTION
    assert "Turn-local evidence refs" in WHAT_NOT_TO_SAVE_SECTION
    assert "attribution authoring syntax" in WHAT_NOT_TO_SAVE_SECTION
    assert "global evidence IDs" in " ".join(WHAT_NOT_TO_SAVE_SECTION.split())
    # Live numbers (balances, runway) must also be explicitly out of bounds —
    # this is the most common reason agents over-save.
    lowered = WHAT_NOT_TO_SAVE_SECTION.lower()
    assert "live numbers" in lowered or "balances" in lowered


def test_what_not_to_save_blocks_tax_legal_conclusions() -> None:
    assert "tax" in WHAT_NOT_TO_SAVE_SECTION.lower()


def test_memory_prompts_do_not_duplicate_structured_product_records() -> None:
    extractor_prompt = get_prompt("nodes/memory-extractor/system-v1")
    remember_description = render_remember_tool_description()

    for prompt in (
        MEMORY_TAXONOMY_SECTION,
        WHAT_NOT_TO_SAVE_SECTION,
        remember_description,
        extractor_prompt,
    ):
        assert "Automation" in prompt
        assert "structured record" in prompt


def test_trusting_recall_demands_tool_reverification() -> None:
    assert "quant_" in TRUSTING_RECALL_SECTION
    assert "[value:" not in TRUSTING_RECALL_SECTION
    assert "canonical display value exactly as returned" in " ".join(
        TRUSTING_RECALL_SECTION.split()
    )
    assert "Memory is never an acceptable evidence source" in " ".join(
        TRUSTING_RECALL_SECTION.split()
    )


def test_memory_hygiene_section_combines_all_three() -> None:
    # The combined block is the only thing wired into the orchestrator
    # prompt; if any sub-section drops out, the prompt loses a layer of
    # discipline.
    assert MEMORY_TAXONOMY_SECTION.strip() in MEMORY_HYGIENE_SECTION
    assert WHAT_NOT_TO_SAVE_SECTION.strip() in MEMORY_HYGIENE_SECTION
    assert TRUSTING_RECALL_SECTION.strip() in MEMORY_HYGIENE_SECTION


def test_freshness_template_uses_age_days_placeholder() -> None:
    # PR2 will format this with the actual mtime; PR1 just guarantees the
    # placeholder name is stable.
    assert "{age_days}" in MEMORY_FRESHNESS_TEMPLATE
    assert "<system-reminder>" in MEMORY_FRESHNESS_TEMPLATE


# ---------------------------------------------------------------------------
# Orchestrator system prompt wiring
# ---------------------------------------------------------------------------


def test_orchestrator_reexports_memory_hygiene_block() -> None:
    assert MEMORY_HYGIENE_PROMPT_SECTION == MEMORY_HYGIENE_SECTION


def test_build_system_prompt_omits_hygiene_when_no_memory() -> None:
    prompt = build_unified_system_prompt(memory_context=None)
    assert MEMORY_HYGIENE_PROMPT_SECTION not in prompt


def test_build_system_prompt_omits_hygiene_when_memory_is_sentinel() -> None:
    # ``MemoryContext.to_prompt_context`` returns this exact string when no
    # interactions / digests / entities exist. We must not pay tokens for a
    # hygiene block that has nothing to discipline.
    prompt = build_unified_system_prompt(
        memory_context="No conversation history available.",
    )
    assert MEMORY_HYGIENE_PROMPT_SECTION not in prompt


def test_build_system_prompt_includes_hygiene_when_memory_present() -> None:
    fake_memory = (
        "## Recent in this session:\n"
        "- Q: how much can I spend this month?\n"
        "  A: HKD 4,200 discretionary headroom.\n"
    )
    prompt = build_unified_system_prompt(memory_context=fake_memory)
    assert MEMORY_HYGIENE_PROMPT_SECTION in prompt
    # Memory content must precede the hygiene block; otherwise the rules
    # arrive without the data they are meant to discipline.
    assert prompt.index(fake_memory) < prompt.index(MEMORY_HYGIENE_PROMPT_SECTION)


def test_memory_prompt_keeps_short_ref_authoring_contract_before_history() -> None:
    from vestry.runtime.skills.catalog_formatter import skill_runtime_section

    runtime_section = skill_runtime_section(catalog_markdown="- `demo`: demo skill")
    prompt = build_unified_system_prompt(
        memory_context=(
            "## Relevant memory:\n"
            "- A prior balance was discussed; re-fetch it before answering."
        ),
        skill_runtime_section=runtime_section,
    )

    assert prompt.index("## Evidence authoring contract") < prompt.index(
        "## Conversation History"
    )
    assert "[value:vN]" in prompt
    assert "complete current-turn ref" in " ".join(prompt.split())


# ---------------------------------------------------------------------------
# Scout synthesizer
# ---------------------------------------------------------------------------


def test_scout_synthesizer_has_memory_handling_contract() -> None:
    assert "MEMORY HANDLING" in SCOUT_SYNTHESIZER
    # The two failure modes the contract is designed to prevent:
    assert "extracted_price" in SCOUT_SYNTHESIZER
    assert "citation" in SCOUT_SYNTHESIZER
