"""
Responses-native tool registry for the unified analysis agent.

Every custom tool declares a ``ToolEvidenceConfig`` mapping its structured
output to canonical attribution evidence.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import replace
from typing import TYPE_CHECKING, Any

from vestry.application.services.proposals import ProposalService
from vestry.orchestrator.ask_user_question import (
    ASK_USER_QUESTION_TOOL_NAME,
    ask_user_question_handler,
)
from vestry.orchestrator.tool_contract import (
    ToolActivityTitle,
    ToolDef,
    ToolDisplaySpec,
)
from vestry.orchestrator.tool_pool import (
    ToolRegistry,
    compile_tool_execution_snapshot,
)
from vestry.orchestrator.tool_search import (
    CapabilitySearchHandler,
    apply_catalog_exposure_policy,
)
from vestry.orchestrator.tools.citation import CITATION_CHECK_TOOL
from vestry.orchestrator.tools.handlers import (
    build_market_handlers,
    build_skill_handler,
)
from vestry.orchestrator.tools.spec import (
    _ASK_USER_QUESTION_TOOL,
    _MARKET_TOOLS,
    _SKILL_TOOL,
    _ask_user_question_tool_def,
    _custom_tool_def,
    _tool_result_fetch_def,
    _tool_result_fetch_unavailable,
    _tool_search_def,
)
from vestry.orchestrator.tools_automation import make_automation_tool_defs
from vestry.orchestrator.tools_dream_profile import make_dream_profile_tool_defs
from vestry.orchestrator.tools_mission import make_financial_mission_tool_defs
from vestry.orchestrator.tools_web import WEB_SEARCH_TOOL
from vestry.runtime.skills.constants import SKILL_TOOL_NAME

if TYPE_CHECKING:
    from vestry.analysis_runtime import AnalysisWorkspaceExecutor
    from vestry.application.services.dream_consolidation import (
        DreamConsolidationService,
    )
    from vestry.automation.service import AutomationService
    from vestry.market.tools import MarketDataProvider
    from vestry.mission.service import FinancialMissionService

ToolHandler = Callable[..., Awaitable[dict[str, Any]]]


async def _update_running_summary(arguments: dict[str, Any]) -> dict[str, Any]:
    return ToolActivityTitle.model_validate(arguments).model_dump()


_ACTIVITY_PHASE_TOOL = ToolDef(
    name="update_running_summary",
    description_builder=(
        "Label each requested objective that takes several calls alongside its first tool. "
        "Provide running and completed as complete short headings for the same objective in the user's language."
    ),
    input_schema=ToolActivityTitle.model_json_schema(),
    handler=_update_running_summary,
    display=ToolDisplaySpec(user_facing_name="Work phase", group="runtime", capability_kind="action"),
)

# ---------------------------------------------------------------------------
# Per-tool evidence configs
# ---------------------------------------------------------------------------


def create_tool_registry(
    proposal_service: ProposalService,
    *,
    memory_tools=None,
    dream_consolidation_service: DreamConsolidationService | None = None,
    automation_service: AutomationService | None = None,
    financial_mission_service: FinancialMissionService | None = None,
    analysis_workspace_service: AnalysisWorkspaceExecutor,
    market_data_provider: MarketDataProvider,
    vql_engines=None,
) -> ToolRegistry:
    # -- Assemble registry ----------------------------------------------------

    custom_tool_handlers: dict[str, ToolHandler] = {
        "tool_result_fetch": _tool_result_fetch_unavailable,
        **build_market_handlers(market_data_provider),
        ASK_USER_QUESTION_TOOL_NAME: ask_user_question_handler,
    }

    custom_tool_groups = (("market", _MARKET_TOOLS),)

    tool_defs: list[ToolDef] = [
        _ACTIVITY_PHASE_TOOL,
        WEB_SEARCH_TOOL,
        CITATION_CHECK_TOOL,
        _tool_result_fetch_def(),
    ]
    from vestry.orchestrator.tools.analysis_workspace import make_analysis_tool_defs

    tool_defs.extend(make_analysis_tool_defs(analysis_workspace_service))
    from vestry.plugins.platform.native import builtin_plugin_tools

    tool_defs.extend(builtin_plugin_tools(analysis_workspace_service))
    from vestry.application.services.vql import build_vql_engines
    from vestry.orchestrator.tools.vql import (
        make_vql_proposal_tool,
        make_vql_read_tools,
        make_vql_write_tool,
    )

    if vql_engines is None:
        vql_engines = build_vql_engines(
            market_data_provider, analysis_workspace_service
        )
    tool_defs.extend(make_vql_read_tools(*vql_engines))
    tool_defs.append(make_vql_write_tool(vql_engines[1]))

    tool_defs.append(
        make_vql_proposal_tool(
            market_data_provider, proposal_service, analysis_workspace_service
        )
    )
    skill_tool = build_skill_handler()
    custom_tool_handlers[SKILL_TOOL_NAME] = skill_tool
    _skill_tool_base = _custom_tool_def(
        _SKILL_TOOL,
        handler=skill_tool,
        group="skills",
    )
    tool_defs.append(
        replace(
            _skill_tool_base,
            display=replace(
                _skill_tool_base.display,
                user_facing_name="Skill",
                collapse_kind="skill",
                result_kind="document",
            ),
        )
    )
    for group, tool_group in custom_tool_groups:
        for tool_schema in tool_group:
            name = str(tool_schema["name"])
            tool_defs.append(
                _custom_tool_def(
                    tool_schema,
                    handler=custom_tool_handlers[name],
                    group=group,
                )
            )

    tool_defs.append(
        _ask_user_question_tool_def(
            _ASK_USER_QUESTION_TOOL,
            handler=ask_user_question_handler,
        )
    )

    if memory_tools is not None:
        from vestry.memories.tools import memory_tools as native_memory_tools

        for definition in native_memory_tools(memory_tools):
            tool_defs.append(definition)
            custom_tool_handlers[definition.name] = definition.custom_handler
    if dream_consolidation_service is not None:
        profile_tools = make_dream_profile_tool_defs(
            dream_consolidation_service,
            automation_service=automation_service,
        )
        tool_defs.extend(profile_tools)
        for tool_def in profile_tools:
            if tool_def.custom_handler is not None:
                custom_tool_handlers[tool_def.name] = tool_def.custom_handler
    if automation_service is not None:
        tool_defs.extend(
            make_automation_tool_defs(
                service=automation_service,
                catalog_provider=lambda: tuple(tool_defs),
            )
        )
    if financial_mission_service is not None:
        tool_defs.extend(make_financial_mission_tool_defs(financial_mission_service))
    tool_defs = list(apply_catalog_exposure_policy(tool_defs))
    tool_search_handler = CapabilitySearchHandler()
    finalized_tool_defs = (
        *tool_defs,
        _tool_search_def(handler=tool_search_handler),
    )
    registry = ToolRegistry(tool_defs=finalized_tool_defs)
    tool_search_handler.bind_registry(registry)
    # Production construction compiles once with the default request so an
    # incoherent ToolDef fails before any provider request can be emitted.
    compile_tool_execution_snapshot(registry)
    return registry
