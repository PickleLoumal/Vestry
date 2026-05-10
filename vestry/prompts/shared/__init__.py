"""
Shared Atomic Prompt Components - Reusable Building Blocks.

Categories:
    persona/:
        Agent personalities and core character traits.
    rules/:
        Output format constraints and behavioral guidelines.

Naming Convention:
    Atoms use semantic versioning: `NAME_V{N}`
    Registry ids use `shared/{category}/{name}-v{n}`.

Reasoning scaffolds previously under ``shared/skills/`` now live as runtime skills
(``vestry/runtime/skills/library/chain-of-thought/``).
"""

from vestry.prompts.shared.persona import (
    SKEPTIC_AUDITOR_V1,
    VESTRY_CORE_V1,
)
from vestry.prompts.shared.rules import (
    JSON_OUTPUT_STRICT,
    SAFETY_RAILS_V1,
)

__all__ = [
    "JSON_OUTPUT_STRICT",
    "SAFETY_RAILS_V1",
    "SKEPTIC_AUDITOR_V1",
    "VESTRY_CORE_V1",
]
