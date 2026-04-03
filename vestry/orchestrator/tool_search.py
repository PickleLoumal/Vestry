from __future__ import annotations

from collections.abc import Iterable
from dataclasses import replace
from typing import Any

from vestry.orchestrator.tool_contract import ToolDef, ToolHandler
from vestry.orchestrator.tool_pool import ToolRegistry

TOOL_SEARCH_DESCRIPTION_BUDGET_CHARS = 1200

DEFERRED_TOOL_CANDIDATE_NAMES = frozenset(
    {
        "quant_get_accounts",
        "quant_eval_formula",
        "cashflow_simulate_life_event",
        "cashflow_bankruptcy_prob",
        "risk_portfolio_analysis",
        "risk_optimize_allocation",
        "risk_stress_test",
        "risk_analyze_drawdown",
        "valuation_debt_score",
        "valuation_prepay_vs_invest",
        "market_fx_rates",
        "market_macro_indicators",
        "market_historical_returns",
        "scoring_anomaly_detection",
    }
)


def apply_deferred_tool_semantics(
    tool_defs: Iterable[ToolDef],
    *,
    budget_chars: int = TOOL_SEARCH_DESCRIPTION_BUDGET_CHARS,
) -> tuple[ToolDef, ...]:
    resolved_defs = tuple(tool_defs)
    candidate_defs = tuple(
        tool_def
        for tool_def in resolved_defs
        if tool_def.name in DEFERRED_TOOL_CANDIDATE_NAMES
    )
    total_chars = sum(
        len(tool_def.render_description()) + len(tool_def.display.search_hint or "")
        for tool_def in candidate_defs
    )
    if total_chars <= budget_chars:
        return resolved_defs

    updated_defs: list[ToolDef] = []
    for tool_def in resolved_defs:
        if tool_def.name not in DEFERRED_TOOL_CANDIDATE_NAMES:
            updated_defs.append(tool_def)
            continue
        updated_defs.append(
            replace(
                tool_def,
                semantics=replace(tool_def.semantics, should_defer=True),
            )
        )
    return tuple(updated_defs)


def build_tool_search_handler(registry: ToolRegistry) -> ToolHandler:
    async def _tool_search(arguments: dict[str, Any]) -> dict[str, Any]:
        query = str(arguments.get("query") or "").strip()
        limit = _normalize_limit(arguments.get("limit"))
        matches = _search_deferred_tools(registry, query=query, limit=limit)
        discovered_tool_names = _canonicalize_selected_names(
            registry,
            arguments.get("select_names"),
        )

        summary_parts: list[str] = []
        if matches:
            noun = "tool" if len(matches) == 1 else "tools"
            summary_parts.append(f"Found {len(matches)} deferred {noun}.")
        else:
            summary_parts.append("No deferred tools matched that query.")
        if discovered_tool_names:
            noun = "tool" if len(discovered_tool_names) == 1 else "tools"
            summary_parts.append(
                f"Discovered {len(discovered_tool_names)} deferred {noun}."
            )

        return {
            "summary": " ".join(summary_parts),
            "query": query,
            "matches": matches,
            "discovered_tool_names": discovered_tool_names,
        }

    return _tool_search


def _normalize_limit(value: object) -> int:
    try:
        limit = int(value) if value is not None else 5
    except (TypeError, ValueError):
        limit = 5
    return max(1, min(limit, 10))


def _search_deferred_tools(
    registry: ToolRegistry,
    *,
    query: str,
    limit: int,
) -> list[dict[str, Any]]:
    normalized_query = query.strip().lower()
    ranked_matches: list[tuple[int, ToolDef]] = []
    for tool_def in registry.tool_defs:
        if not _is_deferred_search_candidate(tool_def):
            continue
        score = _match_score(tool_def, normalized_query)
        if score <= 0:
            continue
        ranked_matches.append((score, tool_def))

    ranked_matches.sort(
        key=lambda item: (-item[0], item[1].display.user_facing_name or item[1].name)
    )
    return [_match_payload(tool_def) for _, tool_def in ranked_matches[:limit]]


def _canonicalize_selected_names(
    registry: ToolRegistry,
    raw_names: object,
) -> list[str]:
    if not isinstance(raw_names, list):
        return []

    canonical_names: list[str] = []
    seen_names: set[str] = set()
    for raw_name in raw_names:
        if not isinstance(raw_name, str) or not raw_name.strip():
            continue
        tool_def = registry.get(raw_name.strip())
        if tool_def is None or not _is_deferred_search_candidate(tool_def):
            continue
        if tool_def.name in seen_names:
            continue
        seen_names.add(tool_def.name)
        canonical_names.append(tool_def.name)
    return canonical_names


def _is_deferred_search_candidate(tool_def: ToolDef) -> bool:
    return tool_def.semantics.should_defer and not tool_def.semantics.always_load


def _match_score(tool_def: ToolDef, query: str) -> int:
    if not query:
        return 1

    tokens = [token for token in query.split() if token]
    if not tokens:
        return 1

    searchable_values = [
        tool_def.name.lower(),
        *(alias.lower() for alias in tool_def.semantics.aliases),
        tool_def.display.user_facing_name.lower(),
        (tool_def.display.search_hint or "").lower(),
        tool_def.render_description().lower(),
    ]
    score = 0

    for value in searchable_values:
        if not value:
            continue
        if query == value:
            score = max(score, 100)
        elif query in value:
            score = max(score, 60)
        for token in tokens:
            if token in value:
                score += 10
    return score


def _match_payload(tool_def: ToolDef) -> dict[str, Any]:
    input_schema = tool_def.input_schema or {}
    properties = input_schema.get("properties")
    property_names = sorted(properties.keys()) if isinstance(properties, dict) else []
    required = input_schema.get("required")
    return {
        "name": tool_def.name,
        "user_facing_name": tool_def.display.user_facing_name or tool_def.name,
        "description": tool_def.render_description(),
        "group": tool_def.display.group,
        "aliases": list(tool_def.semantics.aliases),
        "schema_preview": {
            "type": input_schema.get("type", "object"),
            "property_names": property_names,
            "required": list(required) if isinstance(required, list) else [],
        },
    }


__all__ = [
    "DEFERRED_TOOL_CANDIDATE_NAMES",
    "TOOL_SEARCH_DESCRIPTION_BUDGET_CHARS",
    "apply_deferred_tool_semantics",
    "build_tool_search_handler",
]
