"""Local prompt governance for Vestry.

Markdown prompt files under this package are the source of truth. Runtime code
loads prompts through ids registered in ``prompts.yaml``; legacy Python
constants remain as compatibility exports and are rendered from the registry.
"""

from vestry.prompts.assembler import PromptAssembler, get_prompt_assembler
from vestry.prompts.date_header import get_date_header
from vestry.prompts.registry import (
    PromptManifest,
    PromptRegistryError,
    PromptTemplateError,
    SkillManifest,
    UnknownPromptError,
    get_prompt,
    list_registered_prompts,
    list_registered_skills,
    render_prompt,
)

__all__ = [
    "PromptAssembler",
    "PromptManifest",
    "PromptRegistryError",
    "PromptTemplateError",
    "SkillManifest",
    "UnknownPromptError",
    "get_date_header",
    "get_prompt",
    "get_prompt_assembler",
    "list_registered_prompts",
    "list_registered_skills",
    "render_prompt",
]
