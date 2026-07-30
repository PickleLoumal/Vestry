"""
Responses-native tool registry for the unified analysis agent.

Every custom tool declares a ``ToolEvidenceConfig`` mapping its structured
output to canonical attribution evidence.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field, replace
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, Literal

from vestry.agents.ledger.tools import (
    create_default_proposal_service,
    create_ledger_proposal_tools,
)
from vestry.orchestrator.ask_user_question import (
    ASK_USER_QUESTION_TOOL_NAME,
    ask_user_question_handler,
)
from vestry.orchestrator.tool_contract import (
    ToolDef,
    ToolResultSpec,
)
from vestry.orchestrator.tool_pool import (
    RequestScopedToolPool,
    ToolPoolRequest,
    ToolRegistry,
    assemble_tool_pool,
)
from vestry.orchestrator.tool_search import (
    apply_catalog_exposure_policy,
    build_tool_search_handler,
)
from vestry.orchestrator.tools.handlers import (
    build_budget_handlers,
    build_cashflow_handlers,
    build_ledger_read_handlers,
    build_market_handlers,
    build_quant_handlers,
    build_risk_handlers,
    build_scoring_handlers,
    build_skill_handler,
    build_travel_handlers,
    build_valuation_handlers,
)
from vestry.orchestrator.tools.spec import (
    _ASK_USER_QUESTION_TOOL,
    _BUDGET_TOOLS,
    _CASHFLOW_TOOLS,
    _LEDGER_READ_TOOLS,
    _MARKET_TOOLS,
    _PROPOSAL_LOOKUP_CAPABILITIES,
    _QUANT_TOOLS,
    _RISK_TOOLS,
    _SCORING_TOOLS,
    _SKILL_TOOL,
    _TRAVEL_TOOLS,
    _VALUATION_TOOLS,
    _ask_user_question_tool_def,
    _bookkeeping_suggest_tool_def,
    _custom_tool_def,
    _ledger_read_tool_def,
    _native_tool_defs,
    _proposal_lookup_tool_def,
    _proposal_tool_def,
    _remember_tool_def,
    _tool_result_fetch_def,
    _tool_result_fetch_unavailable,
    _tool_search_def,
    _use_tool_def,
)
from vestry.orchestrator.tools_automation import make_automation_tool_defs
from vestry.orchestrator.tools_dream_profile import make_dream_profile_tool_defs
from vestry.orchestrator.tools_remember import (
    REMEMBER_TOOL_NAME,
    make_remember_handler,
)
from vestry.runtime.skills.constants import SKILL_TOOL_NAME

if TYPE_CHECKING:
    from vestry.agents.quant import QuantAgent
    from vestry.application.services.dream_consolidation import (
        DreamConsolidationService,
    )
    from vestry.automation.service import AutomationService
    from vestry.infrastructure.rag.curated import CuratedMemoryService
    from vestry.orchestrator.onboarding_runtime import OnboardingFacadeFactory

ToolHandler = Callable[..., Awaitable[dict[str, Any]]]
EvidenceExtractor = Callable[[dict[str, Any]], list[dict[str, Any]]]
EvidenceSource = Literal["quant", "calc", "scout"]


@dataclass(frozen=True, slots=True)
class ResponseToolRegistry:
    tools: list[dict[str, Any]]
    custom_tool_handlers: dict[str, ToolHandler]
    tool_defs: tuple[ToolDef, ...] = ()
    request_ctx: ToolPoolRequest | None = None
    _by_name: Mapping[str, ToolDef] = field(
        init=False,
        repr=False,
        compare=False,
    )
    _by_ref: Mapping[str, ToolDef] = field(
        init=False,
        repr=False,
        compare=False,
    )

    def __post_init__(self) -> None:
        by_name: dict[str, ToolDef] = {}
        by_ref: dict[str, ToolDef] = {}
        for tool_def in self.tool_defs:
            by_name.setdefault(tool_def.name, tool_def)
            by_ref.setdefault(tool_def.tool_ref, tool_def)
            for alias in tool_def.semantics.aliases:
                by_name.setdefault(alias, tool_def)
        object.__setattr__(self, "_by_name", MappingProxyType(by_name))
        object.__setattr__(self, "_by_ref", MappingProxyType(by_ref))

    def get_tool_def(self, name: str) -> ToolDef | None:
        return self._by_name.get(name)

    def get_tool_def_by_ref(self, tool_ref: str) -> ToolDef | None:
        return self._by_ref.get(tool_ref)


def _all_custom_tool_handlers(registry: ToolRegistry) -> dict[str, ToolHandler]:
    handlers: dict[str, ToolHandler] = {}
    for tool_def in registry.tool_defs:
        handler = tool_def.custom_handler
        if handler is not None:
            handlers[tool_def.name] = handler
    return handlers


def _validate_production_tool_contracts(tool_defs: tuple[ToolDef, ...]) -> None:
    missing = sorted(
        tool_def.name
        for tool_def in tool_defs
        if tool_def.display.capability_kind is None
    )
    if missing:
        raise ValueError(
            "registered tools are missing capability metadata: " + ", ".join(missing)
        )


# ---------------------------------------------------------------------------
# Per-tool evidence configs
# ---------------------------------------------------------------------------


def create_tool_registry(
    quant_agent: QuantAgent,
    proposal_service: Any | None = None,
    *,
    include_runtime_skill_tool: bool = True,
    curated: CuratedMemoryService | None = None,
    dream_consolidation_service: DreamConsolidationService | None = None,
    automation_service: AutomationService | None = None,
    onboarding_facade_factory: OnboardingFacadeFactory | None = None,
) -> ToolRegistry:
    resolved_proposal_service = proposal_service or create_default_proposal_service()

    # -- Assemble registry ----------------------------------------------------

    proposal_tools, proposal_handlers = create_ledger_proposal_tools(
        resolved_proposal_service
    )

    custom_tool_handlers: dict[str, ToolHandler] = {
        "tool_result_fetch": _tool_result_fetch_unavailable,
        **build_budget_handlers(),
        **build_quant_handlers(quant_agent),
        **build_cashflow_handlers(quant_agent),
        **build_risk_handlers(quant_agent),
        **build_valuation_handlers(quant_agent),
        **build_market_handlers(quant_agent),
        **build_scoring_handlers(quant_agent),
        **build_travel_handlers(),
        **build_ledger_read_handlers(),
        ASK_USER_QUESTION_TOOL_NAME: ask_user_question_handler,
        **proposal_handlers,
    }

    custom_tool_groups = (
        ("budget", _BUDGET_TOOLS),
        ("quant", _QUANT_TOOLS),
        ("cashflow", _CASHFLOW_TOOLS),
        ("risk", _RISK_TOOLS),
        ("valuation", _VALUATION_TOOLS),
        ("market", _MARKET_TOOLS),
        ("scoring", _SCORING_TOOLS),
        ("travel", _TRAVEL_TOOLS),
    )

    tool_defs: list[ToolDef] = [
        *_native_tool_defs(),
        _tool_result_fetch_def(),
    ]
    if include_runtime_skill_tool:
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
                results=ToolResultSpec(
                    max_result_chars=72_000,
                    persist_above_chars=24_000,
                ),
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

    for tool_schema in proposal_tools:
        name = str(tool_schema["name"])
        if name == "bookkeeping_suggest_defaults":
            tool_defs.append(
                _bookkeeping_suggest_tool_def(
                    tool_schema,
                    handler=proposal_handlers[name],
                )
            )
        elif name in _PROPOSAL_LOOKUP_CAPABILITIES:
            tool_defs.append(
                _proposal_lookup_tool_def(
                    tool_schema,
                    handler=proposal_handlers[name],
                    capability_kind=_PROPOSAL_LOOKUP_CAPABILITIES[name],
                )
            )
        else:
            tool_defs.append(
                _proposal_tool_def(
                    tool_schema,
                    handler=proposal_handlers[name],
                )
            )

    for tool_schema in _LEDGER_READ_TOOLS:
        name = str(tool_schema["name"])
        tool_defs.append(
            _ledger_read_tool_def(
                tool_schema,
                handler=custom_tool_handlers[name],
            )
        )

    from vestry.orchestrator.onboarding_runtime import make_onboarding_tool_defs

    onboarding_kwargs = (
        {"facade_factory": onboarding_facade_factory}
        if onboarding_facade_factory is not None
        else {}
    )
    tool_defs.extend(make_onboarding_tool_defs(**onboarding_kwargs))

    tool_defs.append(
        _ask_user_question_tool_def(
            _ASK_USER_QUESTION_TOOL,
            handler=ask_user_question_handler,
        )
    )

    if curated is not None:
        # Resolve flag late so test fixtures can construct the registry
        # with curated injected even when the global ``settings``
        # singleton has the flag off.
        from vestry.config import get_settings

        if get_settings().use_curated_memory:
            remember_handler = make_remember_handler(curated)
            custom_tool_handlers[REMEMBER_TOOL_NAME] = remember_handler
            tool_defs.append(_remember_tool_def(handler=remember_handler))
    if dream_consolidation_service is not None:
        profile_tools = make_dream_profile_tool_defs(dream_consolidation_service)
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
    tool_defs = list(apply_catalog_exposure_policy(tool_defs))
    base_registry = ToolRegistry(tool_defs=tuple(tool_defs))
    tool_search_handler = build_tool_search_handler(base_registry)
    finalized_tool_defs = (
        *tool_defs,
        _tool_search_def(handler=tool_search_handler),
        _use_tool_def(),
    )
    _validate_production_tool_contracts(finalized_tool_defs)
    return ToolRegistry(tool_defs=finalized_tool_defs)


def create_request_tool_pool(
    quant_agent: QuantAgent,
    proposal_service: Any | None = None,
    request_ctx: ToolPoolRequest | None = None,
    *,
    include_runtime_skill_tool: bool = True,
    dream_consolidation_service: DreamConsolidationService | None = None,
    automation_service: AutomationService | None = None,
    onboarding_facade_factory: OnboardingFacadeFactory | None = None,
) -> RequestScopedToolPool:
    registry = create_tool_registry(
        quant_agent=quant_agent,
        proposal_service=proposal_service,
        include_runtime_skill_tool=include_runtime_skill_tool,
        dream_consolidation_service=dream_consolidation_service,
        automation_service=automation_service,
        onboarding_facade_factory=onboarding_facade_factory,
    )
    return assemble_tool_pool(registry, request_ctx)


def create_all_tools(
    quant_agent: QuantAgent,
    proposal_service: Any | None = None,
    request_ctx: ToolPoolRequest | None = None,
    *,
    include_runtime_skill_tool: bool = True,
    dream_consolidation_service: DreamConsolidationService | None = None,
    automation_service: AutomationService | None = None,
    onboarding_facade_factory: OnboardingFacadeFactory | None = None,
) -> ResponseToolRegistry:
    registry = create_tool_registry(
        quant_agent=quant_agent,
        proposal_service=proposal_service,
        include_runtime_skill_tool=include_runtime_skill_tool,
        dream_consolidation_service=dream_consolidation_service,
        automation_service=automation_service,
        onboarding_facade_factory=onboarding_facade_factory,
    )
    tool_pool = assemble_tool_pool(registry, request_ctx)
    return ResponseToolRegistry(
        tools=list(tool_pool.rendered_tools),
        custom_tool_handlers=_all_custom_tool_handlers(registry),
        tool_defs=registry.tool_defs,
        request_ctx=tool_pool.request,
    )
