"""Registered prompt loading and rendering for Vestry."""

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
    "PromptManifest",
    "PromptRegistryError",
    "PromptTemplateError",
    "SkillManifest",
    "UnknownPromptError",
    "get_date_header",
    "get_prompt",
    "list_registered_prompts",
    "list_registered_skills",
    "render_prompt",
]
