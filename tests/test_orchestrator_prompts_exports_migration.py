"""
Unit tests for orchestrator prompt exports after migration cleanup.
"""

from __future__ import annotations

import vestry.orchestrator.prompts as prompts


def test_prompts_exports_include_current_public_symbols():
    expected = {
        "ORCHESTRATOR_SYSTEM_PROMPT",
        "TOOL_CALLING_SCHEMA",
        "MEMORY_CONTEXT_SECTION",
        "CFO_KNOWLEDGE_SECTION",
        "ANALYSIS_DEPTH_GUIDANCE",
        "build_orchestrator_system_prompt",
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
