"""
Shared Atomic Prompt Components.

This module contains reusable prompt atoms organized by category:
- persona/: Agent personalities and core traits
- rules/: Output format rules, safety guidelines
- skills/: Reasoning templates (e.g., chain-of-thought)

These components are referenced by LangFuse prompt names:
- shared/persona/vestry-core-v1
- shared/rules/json-output-strict
- shared/skills/chain-of-thought-v1
"""

from vestry.prompts.shared.persona import (
    VESTRY_CORE_V1,
    SKEPTIC_AUDITOR_V1,
)
from vestry.prompts.shared.rules import (
    JSON_OUTPUT_STRICT,
    SAFETY_RAILS_V1,
    CITATION_REQUIRED,
)
from vestry.prompts.shared.skills import (
    CHAIN_OF_THOUGHT_V1,
)

__all__ = [
    # Persona
    "VESTRY_CORE_V1",
    "SKEPTIC_AUDITOR_V1",
    # Rules
    "JSON_OUTPUT_STRICT",
    "SAFETY_RAILS_V1",
    "CITATION_REQUIRED",
    # Skills
    "CHAIN_OF_THOUGHT_V1",
]

