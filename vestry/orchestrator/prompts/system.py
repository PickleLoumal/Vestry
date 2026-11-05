"""
Unified system prompt for the Responses-native analysis agent.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from vestry.orchestrator.prompts.fragments.base import (
        PermissionSummary,
        SessionEnvironment,
    )


def build_unified_system_prompt(
    *,
    skill_runtime_section: str | None = None,
    permissions: PermissionSummary | None = None,
    environment: SessionEnvironment | None = None,
) -> str:
    from vestry.orchestrator.prompts.fragments import (
        SystemPromptInputs,
        assemble_system_prompt,
    )

    return assemble_system_prompt(
        SystemPromptInputs(
            skill_runtime_section=skill_runtime_section,
            permissions=permissions,
            environment=environment,
        )
    )
