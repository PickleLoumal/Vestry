"""
Unit tests for orchestrator prompt exports after migration cleanup.
"""

from __future__ import annotations

import vestry.orchestrator.prompts as prompts


def test_prompts_exports_include_current_public_symbols():
    expected = {
        "ANALYSIS_DEPTH_GUIDANCE",
        "CFO_KNOWLEDGE_SECTION",
        "DREAM_GUARDRAILS_SECTION",
        "DREAM_OP_SCHEMA",
        "DREAM_SYSTEM_PROMPT",
        "MEMORY_CONTEXT_SECTION",
        "MEMORY_FRESHNESS_TEMPLATE",
        "MEMORY_HYGIENE_PROMPT_SECTION",
        "MEMORY_HYGIENE_SECTION",
        "MEMORY_TAXONOMY_SECTION",
        "MEMORY_TYPES",
        "ORCHESTRATOR_SYSTEM_PROMPT",
        "PROFILE_DREAM_SCHEMA",
        "PROFILE_DREAM_SYSTEM_PROMPT",
        "REMEMBER_TOOL_USAGE_NUDGE",
        "TOOL_CALLING_SCHEMA",
        "TRUSTING_RECALL_SECTION",
        "WHAT_NOT_TO_SAVE_SECTION",
        "build_dream_user_prompt",
        "build_orchestrator_system_prompt",
        "build_profile_dream_user_prompt",
    }
    assert set(prompts.__all__) == expected


def test_prompts_exports_exclude_legacy_planner_symbols():
    legacy = {
        "OUTPUT_PLANNER_SCHEMA",
        "OUTPUT_PLANNER_SYSTEM",
        "TOOL_PLANNER_SCHEMA",
        "TOOL_PLANNER_SYSTEM",
    }
    assert legacy.isdisjoint(set(prompts.__all__))
