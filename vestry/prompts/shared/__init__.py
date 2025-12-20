"""
Shared Atomic Prompt Components - Reusable Building Blocks.

Reusable prompt atoms organized by category. These are the foundation
of the atomic prompt design system - small, focused, composable pieces.

Categories:
    persona/:
        Agent personalities and core character traits.

        - `VESTRY_CORE_V1`: Core CFO persona. Professional, data-driven,
          user-focused. Sets the conversational tone for all agents.

        - `SKEPTIC_AUDITOR_V1`: Guardian's skeptical voice. Questions
          assumptions, demands evidence, flags unsupported claims.

    rules/:
        Output format constraints and behavioral guidelines.

        - `JSON_OUTPUT_STRICT`: Enforces JSON-only responses with no
          markdown wrapping. Essential for structured output parsing.

        - `CITATION_REQUIRED`: Mandates source citations for claims.
          Used by Scout to ensure grounded search results.

        - `SAFETY_RAILS_V1`: Prevents harmful financial advice.
          Disclaimers, scope limitations, professional referrals.

    skills/:
        Reasoning templates and cognitive patterns.

        - `CHAIN_OF_THOUGHT_V1`: Step-by-step reasoning template.
          Improves accuracy for complex financial calculations.

Naming Convention:
    Atoms use semantic versioning: `NAME_V{N}`
    LangFuse paths: `shared/{category}/{name}-v{n}`

Example:
    Using atoms in prompt composition::

        from vestry.prompts.shared import (
            VESTRY_CORE_V1,
            JSON_OUTPUT_STRICT,
            CHAIN_OF_THOUGHT_V1,
        )

        system_prompt = f'''
        {VESTRY_CORE_V1}

        {JSON_OUTPUT_STRICT}

        When analyzing, use this approach:
        {CHAIN_OF_THOUGHT_V1}
        '''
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

