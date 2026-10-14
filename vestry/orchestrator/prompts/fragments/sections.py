from __future__ import annotations

from vestry.orchestrator.prompts.fragments.base import SystemPromptInputs
from vestry.prompts.date_header import get_date_header
from vestry.prompts.registry import get_prompt

_UNIFIED = get_prompt("strategist/unified-system-v1")


def date_fragment(i: SystemPromptInputs) -> str | None:
    return get_date_header(
        i.environment.date_iso if i.environment is not None else None
    )


def identity_fragment(i: SystemPromptInputs) -> str | None:
    if i.permissions is not None and i.permissions.unlimited:
        return get_prompt("strategist/unlimited-system-v1")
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
    if i.permissions is not None and i.permissions.unlimited:
        from vestry.runtime.skills.catalog_formatter import skill_runtime_section

        return skill_runtime_section(catalog_markdown="", skill_tool_available=False)
    return i.skill_runtime_section or None


def account_schema_fragment(i: SystemPromptInputs) -> str | None:
    if not i.account_schema:
        return None
    joined = "\n".join(i.account_schema[:120])
    schema = ""
    if i.permissions is not None and i.permissions.unlimited:
        from sqlalchemy import CheckConstraint

        from vestry.ledger.models import Base

        tables = (
            "accounts",
            "categories",
            "transactions",
            "journal_entries",
            "postings",
        )
        schema_lines = []
        for name in tables:
            table = Base.metadata.tables[name]
            columns = ", ".join(
                f"{column.name}: {column.type}"
                for column in table.columns
            )
            schema_lines.append(f"{name}({columns})")
            checks = sorted(
                str(constraint.sqltext)
                for constraint in table.constraints
                if isinstance(constraint, CheckConstraint)
            )
            schema_lines.extend(f"  CHECK ({check})" for check in checks)
        schema = "\nSQL columns (from application models):\n" + "\n".join(schema_lines)

    return (
        "## Bookkeeping Schema Context\n\n"
        "Known ledger accounts and categories:\n"
        f"{joined}\n{schema}"
    )
