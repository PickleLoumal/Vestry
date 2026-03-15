"""
Prompt Registry.

Maps LangFuse prompt names to their local fallback content.
Used when LangFuse is unavailable or for local development.

Naming Convention:
- LangFuse names use forward slashes: "shared/persona/vestry-core-v1"
- Python module names use underscores: vestry_core_v1
"""

from __future__ import annotations

# Import all prompt components
from vestry.prompts.shared.persona import VESTRY_CORE_V1, SKEPTIC_AUDITOR_V1
from vestry.prompts.shared.rules import JSON_OUTPUT_STRICT, SAFETY_RAILS_V1
from vestry.prompts.shared.skills import CHAIN_OF_THOUGHT_V1
from vestry.prompts.strategist import STRATEGIST_IDENTITY
from vestry.prompts.scout import SCOUT_PLANNER, SCOUT_SYNTHESIZER
from vestry.prompts.guardian import GUARDIAN_AUDITOR
from vestry.prompts.guardian.extractor import GUARDIAN_EXTRACTOR
from vestry.prompts.guardian.formula_generator import GUARDIAN_FORMULA_GENERATOR
from vestry.prompts.orchestrator.system import ORCHESTRATOR_SYSTEM_PROMPT

# =====================================================
# Prompt Name -> Fallback Content Mapping
# =====================================================

FALLBACK_REGISTRY: dict[str, str] = {
    # ===== Shared: Persona =====
    "shared/persona/vestry-core-v1": VESTRY_CORE_V1,
    "shared/persona/skeptic-auditor-v1": SKEPTIC_AUDITOR_V1,
    
    # ===== Shared: Rules =====
    "shared/rules/json-output-strict": JSON_OUTPUT_STRICT,
    "shared/rules/safety-rails-v1": SAFETY_RAILS_V1,
    
    # ===== Shared: Skills =====
    "shared/skills/chain-of-thought-v1": CHAIN_OF_THOUGHT_V1,
    
    # ===== Strategist =====
    "strategist/system-v10": STRATEGIST_IDENTITY,
    
    # ===== Orchestrator =====
    "orchestrator/system-v1": ORCHESTRATOR_SYSTEM_PROMPT,
    
    # ===== Scout =====
    "scout/planner-v1": SCOUT_PLANNER,
    "scout/synthesizer-v1": SCOUT_SYNTHESIZER,
    
    # ===== Guardian =====
    "guardian/auditor-v1": GUARDIAN_AUDITOR,
    "guardian/extractor-v1": GUARDIAN_EXTRACTOR,
    "guardian/formula-generator-v1": GUARDIAN_FORMULA_GENERATOR,
}


def get_fallback(prompt_name: str) -> str | None:
    """
    Get fallback content for a prompt name.

    Args:
        prompt_name: LangFuse prompt name (e.g., "shared/persona/vestry-core-v1")

    Returns:
        Fallback content string, or None if not found
    """
    return FALLBACK_REGISTRY.get(prompt_name)


def list_prompts() -> list[str]:
    """
    List all registered prompt names.

    Returns:
        Sorted list of prompt names
    """
    return sorted(FALLBACK_REGISTRY.keys())


def get_prompts_by_category() -> dict[str, list[str]]:
    """
    Get prompts grouped by category.

    Returns:
        Dict mapping category to list of prompt names
    """
    categories: dict[str, list[str]] = {
        "shared/persona": [],
        "shared/rules": [],
        "shared/skills": [],
        "strategist": [],
        "orchestrator": [],
        "scout": [],
        "guardian": [],
    }
    
    for name in FALLBACK_REGISTRY:
        for category in categories:
            if name.startswith(category) or name.startswith(category.split("/")[0] + "-"):
                categories[category].append(name)
                break
    
    return categories
