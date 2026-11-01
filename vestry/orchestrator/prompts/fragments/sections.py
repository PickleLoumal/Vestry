from __future__ import annotations

from vestry.orchestrator.prompts.fragments.base import SystemPromptInputs
from vestry.prompts.date_header import get_date_header
from vestry.prompts.registry import get_prompt


def date_fragment(i: SystemPromptInputs) -> str | None:
    return get_date_header(
        i.environment.date_iso if i.environment is not None else None
    )


def identity_fragment(_i: SystemPromptInputs) -> str | None:
    return get_prompt("strategist/unified-system-v1")


def genui_fragment(_i: SystemPromptInputs) -> str | None:
    from vestry.runtime.model_routing import ModelSlot, resolve

    if resolve(ModelSlot.GENUI).enabled:
        return get_prompt("strategist/genui-v1")
    return (
        "## Generative UI availability\n\n"
        "Existing charts are viewable. Creating or rearranging interactive charts "
        "requires enabling Generative UI in AI models > Generative UI. "
        "For a layout request, explain this setting and describe the proposed layout."
    )


def skill_fragment(i: SystemPromptInputs) -> str | None:
    return i.skill_runtime_section or None
