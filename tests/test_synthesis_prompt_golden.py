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

    1. get_date_header()                      (always first)
    2. UNIFIED_AGENT_SYSTEM_PROMPT            (identity, always present)
    3. skill_runtime_section                  (if provided)
    4. "## CFO Decision Framework" block      (if cfo_knowledge)
    5. "## Conversation History" block        (if memory_context)
       + memory-hygiene block                 (if memory_context is real,
                                                i.e. not the empty sentinel)
    6. "## Historical Successful Tool Patterns" block (if success_case_section)
    7. "## Bookkeeping Schema Context" block  (if account_schema)
"""

from __future__ import annotations

from vestry.orchestrator.prompts.system import build_unified_system_prompt
from vestry.prompts.date_header import get_date_header


def test_build_unified_system_prompt_golden_all_sections():
    out = build_unified_system_prompt(
        memory_context="MEM",
        cfo_knowledge="CFO",
        success_case_section="SUCCESS",
        account_schema=["acct:cash", "acct:food"],
        skill_runtime_section="SKILLS",
    )
    # Order & separator contract: date_header is first, sections joined by "\n\n".
    # "Date: " is the stable, deterministic leading portion of get_date_header()
    # (which is "Date: YYYY-MM-DD"). Asserting on the literal prefix avoids a
    # midnight-rollover race between the two date.today() calls while still
    # proving the date header is emitted first.
    assert out.startswith("Date: ")
    # And the full date header line really is the leading section today.
    assert out.startswith(get_date_header())
    assert "SKILLS" in out
    assert "## CFO Decision Framework" in out
    assert "CFO" in out
    assert "## Conversation History" in out
    assert "MEM" in out
    assert "## Historical Successful Tool Patterns" in out
    assert "SUCCESS" in out
    assert "## Bookkeeping Schema Context" in out
    assert "acct:cash" in out
    # sections are connected with a blank line
    assert "\n\n" in out


def test_build_unified_system_prompt_byte_exact_all_sections():
    from vestry.orchestrator.prompts.system import (
        MEMORY_HYGIENE_PROMPT_SECTION,
        UNIFIED_AGENT_SYSTEM_PROMPT,
    )
    from vestry.prompts.date_header import get_date_header

    out = build_unified_system_prompt(
        memory_context="MEM",
        cfo_knowledge="CFO",
        success_case_section="SUCCESS",
        account_schema=["acct:cash", "acct:food"],
        skill_runtime_section="SKILLS",
    )
    expected = "\n\n".join(
        s
        for s in [
            get_date_header(),
            UNIFIED_AGENT_SYSTEM_PROMPT,
            "SKILLS",
            "## CFO Decision Framework\n\nCFO\n",
            "## Conversation History\n\nMEM\n",
            MEMORY_HYGIENE_PROMPT_SECTION,
            "## Historical Successful Tool Patterns\n\nSUCCESS\n",
            "## Bookkeeping Schema Context\n\n"
            "Known ledger accounts and categories:\nacct:cash\nacct:food\n",
        ]
        if s
    )
    assert out == expected


def test_build_unified_system_prompt_cold_start_minimal():
    out = build_unified_system_prompt()
    assert "## Conversation History" not in out
    assert "## CFO Decision Framework" not in out
    assert "Do not use emoji anywhere in the response." in out
    assert out.strip()  # at least date + identity
