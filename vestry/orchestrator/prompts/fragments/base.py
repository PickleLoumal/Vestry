from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True, slots=True)
class PermissionSummary:
    """已预计算的权限快照(async/同步 evaluate 在 nodes.py 完成)。"""

    ask_gated_tools: tuple[str, ...] = ()
    has_propose_tools: bool = False
    unlimited: bool = False


@dataclass(frozen=True, slots=True)
class SessionEnvironment:
    date_iso: str | None = None
    current_route: str | None = None
    active_ledger_id: str | None = None
    actor_role: str | None = None
    mentions: tuple[dict[str, str], ...] = ()


@dataclass(frozen=True, slots=True)
class SystemPromptInputs:
    skill_runtime_section: str | None = None
    permissions: PermissionSummary | None = None
    environment: SessionEnvironment | None = None


class Fragment(Protocol):
    def __call__(self, inputs: SystemPromptInputs) -> str | None: ...


def assemble_system_prompt(
    inputs: SystemPromptInputs,
    *,
    fragments: Sequence[Fragment] | None = None,
) -> str:
    registry = fragments if fragments is not None else FRAGMENT_REGISTRY
    rendered = [frag(inputs) for frag in registry]
    return "\n\n".join(section for section in rendered if section)


def _build_registry() -> tuple[Fragment, ...]:
    from vestry.orchestrator.prompts.fragments.environment import (
        render_session_environment_fragment,
    )
    from vestry.orchestrator.prompts.fragments.permissions import (
        render_permissions_fragment,
    )
    from vestry.orchestrator.prompts.fragments.sections import (
        date_fragment,
        genui_fragment,
        identity_fragment,
        skill_fragment,
    )

    # Identity leads so the large static block forms a byte-identical, KV-cacheable
    # prefix; the date header churns daily and would invalidate that cache if it
    # stayed first. Everything from date onward is per-day / per-session dynamic.
    # permissions renders None when no PermissionSummary is supplied (e.g. golden
    # test) → skipped → byte-identical output preserved.
    return (
        identity_fragment,
        date_fragment,
        render_permissions_fragment,
        render_session_environment_fragment,
        genui_fragment,
        skill_fragment,
    )


FRAGMENT_REGISTRY: tuple[Fragment, ...] = _build_registry()
