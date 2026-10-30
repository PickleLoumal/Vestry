"""Characterization (golden) baseline for synthesis system-prompt assembly.

This file pins the CURRENT real output contract of
``build_unified_system_prompt`` so later context-fragment refactors
(VES-160, Phase 1) can prove they are behavior-neutral.

It is intentionally a *characterization* test: it captures what the code
does today, not an idealized contract.

loop_input shape baseline (synthesis, non-resume / non-revise path)
-------------------------------------------------------------------
The current assembly order for a fresh (non-resume, non-revise) synthesis
call is documented here so Task 7 can regress against it:

    [system]
      -> (historical user/assistant pairs, ascending by canonical created_at)
      -> [user: query]

    revise re-entry appends:
      -> [system: revise_context_block]

system-prompt section order contract (this file's focus)
--------------------------------------------------------
``build_unified_system_prompt`` assembles sections in this fixed order,
joined by a blank line ("\\n\\n"), skipping any falsy section:

    1. UNIFIED_AGENT_SYSTEM_PROMPT            (identity, always first — the
                                                large static block leads so it
                                                forms a KV-cacheable prefix)
    2. get_date_header()                      (churns daily; first dynamic section)
    3. skill_runtime_section                  (if provided)

Memory V2 and canonical conversation history enter through the context
assembler; the removed RAG summaries are not system-prompt arguments.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from vestry.orchestrator.prompts.system import build_unified_system_prompt
from vestry.prompts.date_header import get_date_header


def test_build_unified_system_prompt_golden_all_sections():
    out = build_unified_system_prompt(
        skill_runtime_section="SKILLS",
    )
    # Order & separator contract: the static identity block is first (cacheable
    # prefix), the churning date header immediately follows it, and sections are
    # joined by "\n\n".
    assert out.startswith("You are Vestry Strategist")
    assert f"\n\n{get_date_header()}\n\n" in out
    identity_end = out.index(f"\n\n{get_date_header()}")
    assert "You are Vestry Strategist" in out[:identity_end]
    assert "SKILLS" in out
    assert "## CFO Decision Framework" not in out
    assert "## Conversation History" not in out
    assert "## Historical Successful Tool Patterns" not in out
    # sections are connected with a blank line
    assert "\n\n" in out


@pytest.mark.parametrize("genui_enabled", [False, True])
def test_build_unified_system_prompt_byte_exact_all_sections(
    monkeypatch, genui_enabled
):
    from vestry.orchestrator.prompts.system import (
        UNIFIED_AGENT_SYSTEM_PROMPT,
    )
    from vestry.prompts.date_header import get_date_header
    from vestry.prompts.registry import get_prompt

    monkeypatch.setattr(
        "vestry.runtime.model_routing.resolve",
        lambda _slot: SimpleNamespace(enabled=genui_enabled),
    )
    genui = (
        get_prompt("strategist/genui-v1")
        if genui_enabled
        else (
            "## Generative UI availability\n\n"
            "Existing charts are viewable. Creating or rearranging interactive charts "
            "requires enabling Generative UI in AI models > Generative UI. "
            "For a layout request, explain this setting and describe "
            "the proposed layout."
        )
    )

    out = build_unified_system_prompt(
        skill_runtime_section="SKILLS",
    )
    expected = "\n\n".join(
        s
        for s in [
            UNIFIED_AGENT_SYSTEM_PROMPT,
            get_date_header(),
            genui,
            "SKILLS",
        ]
        if s
    )
    assert out == expected


def test_build_unified_system_prompt_cold_start_minimal():
    out = build_unified_system_prompt()
    assert "## Conversation History" not in out
    assert "## CFO Decision Framework" not in out
    assert out.strip()  # at least date + identity


@pytest.mark.parametrize("unlimited", [False, True])
def test_prompt_contains_selected_identity_without_a_second_ledger_data_source(
    unlimited,
):
    from vestry.orchestrator.prompts.fragments.base import (
        PermissionSummary,
        SessionEnvironment,
    )

    prompt = build_unified_system_prompt(
        skill_runtime_section="EXISTING SKILL CATALOG",
        permissions=PermissionSummary(unlimited=unlimited),
        environment=SessionEnvironment(
            active_ledger_id="ledger-selected",
            mentions=({"label": "Card", "id": "selected-card"},),
        ),
    )
    assert "Active ledger: ledger-selected" in prompt
    assert "EXISTING SKILL CATALOG" in prompt
    assert "account ID: selected-card" in prompt
    assert "Known ledger accounts and categories:" not in prompt
