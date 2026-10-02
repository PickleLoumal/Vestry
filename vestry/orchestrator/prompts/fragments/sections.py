from __future__ import annotations

from vestry.orchestrator.prompts.fragments.base import SystemPromptInputs
from vestry.prompts.date_header import get_date_header
from vestry.prompts.registry import get_prompt

_UNIFIED = get_prompt("strategist/unified-system-v1")


def date_fragment(i: SystemPromptInputs) -> str | None:
    return get_date_header(i.environment.date_iso if i.environment is not None else None)


def identity_fragment(_i: SystemPromptInputs) -> str | None:
    return _UNIFIED


def genui_fragment(_i: SystemPromptInputs) -> str | None:
    from vestry.runtime.model_routing import ModelSlot, resolve

    if resolve(ModelSlot.GENUI).enabled:
        return get_prompt("strategist/genui-v1")
    return (
        "## Generative UI availability\n\n"
        "Generative UI is disabled. No interactive chart will be created or changed "
        "after your answer. When asked to generate or rearrange charts, explicitly "
        "say this feature is turned off and can be enabled in AI models > "
        "Generative UI. Do not say the requested layout has been applied. "
        "Existing charts remain viewable. Use text or tables for data answers, "
        "and do not query or recalculate data solely for a layout edit."
    )


def skill_fragment(i: SystemPromptInputs) -> str | None:
    return i.skill_runtime_section or None








def account_schema_fragment(i: SystemPromptInputs) -> str | None:
    if not i.account_schema:
        return None
    joined = "\n".join(i.account_schema[:120])
    return (
        "## Bookkeeping Schema Context\n\n"
        "Known ledger accounts and categories:\n"
        f"{joined}\n"
    )
