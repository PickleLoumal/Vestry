from __future__ import annotations

from vestry.orchestrator.prompts.fragments.base import SystemPromptInputs
from vestry.orchestrator.prompts.memory_taxonomy import MEMORY_HYGIENE_SECTION
from vestry.prompts.date_header import get_date_header
from vestry.prompts.registry import get_prompt

_UNIFIED = get_prompt("strategist/unified-system-v1")
_EMPTY_MEMORY_SENTINEL = "No conversation history available."


def date_fragment(i: SystemPromptInputs) -> str | None:
    if i.environment is not None and i.environment.date_iso is not None:
        return f"Date: {i.environment.date_iso}"
    return get_date_header()


def identity_fragment(_i: SystemPromptInputs) -> str | None:
    return _UNIFIED


def skill_fragment(i: SystemPromptInputs) -> str | None:
    return i.skill_runtime_section or None


def cfo_fragment(i: SystemPromptInputs) -> str | None:
    if not i.cfo_knowledge:
        return None
    return f"## CFO Decision Framework\n\n{i.cfo_knowledge}\n"


def memory_fragment(i: SystemPromptInputs) -> str | None:
    if not i.memory_context:
        return None
    block = f"## Conversation History\n\n{i.memory_context}\n"
    if i.memory_context.strip() != _EMPTY_MEMORY_SENTINEL:
        block += "\n\n" + MEMORY_HYGIENE_SECTION
    return block


def success_fragment(i: SystemPromptInputs) -> str | None:
    if not i.success_case_section:
        return None
    return f"## Historical Successful Tool Patterns\n\n{i.success_case_section}\n"


def account_schema_fragment(i: SystemPromptInputs) -> str | None:
    if not i.account_schema:
        return None
    joined = "\n".join(i.account_schema[:120])
    return (
        "## Bookkeeping Schema Context\n\n"
        "Known ledger accounts and categories:\n"
        f"{joined}\n"
    )
