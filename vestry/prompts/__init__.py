"""Registered prompt governance for Vestry.

Markdown files provide bundled defaults; compatible managed revisions are
installed by the application lifecycle. Runtime code
loads prompts through ids registered in ``prompts.yaml``; legacy Python
constants exposed by runtime modules are rendered from the registry.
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
