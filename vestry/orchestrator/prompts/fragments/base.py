from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Protocol



@dataclass(frozen=True, slots=True)
class PermissionSummary:
    """已预计算的权限快照(async/同步 evaluate 在 nodes.py 完成)。"""

    ask_gated_tools: tuple[str, ...] = ()
    has_propose_tools: bool = False


@dataclass(frozen=True, slots=True)
class SessionEnvironment:
    date_iso: str | None = None
    current_route: str | None = None
    active_ledger_id: str | None = None
    actor_role: str | None = None
    mentions: tuple[dict[str, str], ...] = ()


@dataclass(frozen=True, slots=True)
class SystemPromptInputs:
    # 既有 section(行为中性):
    account_schema: tuple[str, ...] | None = None
    skill_runtime_section: str | None = None
    # 新增 Vestry 原生 fragment 数据(默认 None → fragment 输出空 → 跳过):
    permissions: PermissionSummary | None = None
    environment: SessionEnvironment | None = None
    goal_portfolio: Mapping[str, Any] | None = None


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
    from vestry.orchestrator.prompts.fragments.goals import (
        render_active_goals_fragment,
    )
    from vestry.orchestrator.prompts.fragments.permissions import (
        render_permissions_fragment,
    )
    from vestry.orchestrator.prompts.fragments.sections import (
        account_schema_fragment,
        date_fragment,
        genui_fragment,
        identity_fragment,
        skill_fragment,
    )


    # Order contract (identity -> date -> [Task3 permissions] -> [Task4 environment]
    #   -> GenUI -> user instructions -> goals -> skill -> cfo -> memory
    #   -> success -> schema).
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
        render_active_goals_fragment,
        skill_fragment,
        account_schema_fragment,
    )


FRAGMENT_REGISTRY: tuple[Fragment, ...] = _build_registry()
