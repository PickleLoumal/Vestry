"""Tool JSON schemas (Responses API) and ``ToolDef`` builders.

Schema literals plus the per-shape ``*_tool_def`` constructors. Depends only on
``evidence`` (for evidence specs / display names); never imports handlers or registry.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from vestry.market.contracts import (
    NORMALIZED_MARKET_TOOL_NAMES,
    market_tool_output_schema,
    validate_market_tool_result,
)
from vestry.orchestrator.ask_user_question import ASK_USER_QUESTION_TOOL_NAME
from vestry.orchestrator.tool_contract import (
    ResourceClaim,
    ToolCapabilityKind,
    ToolCatalogSpec,
    ToolDef,
    ToolDisplaySpec,
    ToolPermissionSpec,
    ToolResultSpec,
    ToolSemanticsSpec,
)
from vestry.orchestrator.tools.evidence import (
    _evidence_spec_for_tool,
    _tool_display_name,
)
from vestry.orchestrator.tools.model_projection import (
    project_macro_indicators_for_model,
)
from vestry.runtime.skills.constants import SKILL_TOOL_NAME

ToolHandler = Callable[..., Awaitable[Any]]


def _write_claim(resource_type: str, *argument_keys: str):
    def _resolve(arguments: dict[str, Any]) -> tuple[ResourceClaim, ...]:
        resource_id = next(
            (
                str(arguments[key])
                for key in argument_keys
                if arguments.get(key) is not None and str(arguments[key]).strip()
            ),
            "*",
        )
        return (ResourceClaim(resource_type, resource_id, "write"),)

    return _resolve


def _function_tool(
    *,
    name: str,
    description: str,
    parameters: dict[str, Any],
) -> dict[str, Any]:
    return {
        "type": "function",
        "name": name,
        "description": description,
        "parameters": parameters,
        "strict": False,
    }


_ASK_USER_QUESTION_TOOL: dict[str, Any] = _function_tool(
    name=ASK_USER_QUESTION_TOOL_NAME,
    description=(
        "Collect a missing choice needed to carry out the user's requested action. "
        "The turn pauses until the user answers. Present concrete options, with the "
        "recommended choice first and labeled (Recommended). The UI also accepts "
        "free-text answers."
    ),
    parameters={
        "type": "object",
        "additionalProperties": False,
        "required": ["questions"],
        "properties": {
            "questions": {
                "type": "array",
                "minItems": 1,
                "maxItems": 4,
                "description": (
                    "Distinct decisions to present together."
                ),
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["question", "header", "options"],
                    "properties": {
                        "question": {
                            "type": "string",
                            "description": (
                                "Ask one decision, ending with a question mark. "
                                "This text identifies the corresponding answer."
                            ),
                        },
                        "header": {
                            "type": "string",
                            "description": (
                                "Short chip label (e.g. Account, Category, Goal, Tier)."
                            ),
                        },
                        "multiSelect": {
                            "type": "boolean",
                            "default": False,
                            "description": (
                                "Allow multiple options; answers are comma-separated labels."
                            ),
                        },
                        "options": {
                            "type": "array",
                            "minItems": 2,
                            "maxItems": 4,
                            "items": {
                                "type": "object",
                                "additionalProperties": False,
                                "required": ["label", "description"],
                                "properties": {
                                    "label": {
                                        "type": "string",
                                        "description": "Short label on the button (1-5 words).",
                                    },
                                    "description": {
                                        "type": "string",
                                        "description": "Longer hint for the choice.",
                                    },
                                    "preview": {
                                        "type": "string",
                                        "description": (
                                            "Optional preview content for the option."
                                        ),
                                    },
                                },
                            },
                        },
                    },
                },
            },
            "metadata": {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "source": {
                        "type": "string",
                        "description": "Optional analytics source identifier.",
                    }
                },
                "description": "Optional metadata for tracking and analytics.",
            },
        },
    },
)


_SKILL_TOOL: dict[str, Any] = _function_tool(
    name=SKILL_TOOL_NAME,
    description=(
        "Load a Vestry runtime Skill protocol by id, then read its companion Markdown "
        "resources on demand through the same tool. Call this before applying a "
        "skill-specific workflow; instructions arrive in tool results, not in the "
        "system discovery list."
    ),
    parameters={
        "type": "object",
        "additionalProperties": False,
        "required": ["skill"],
        "properties": {
            "skill": {
                "type": "string",
                "description": (
                    "Copy the exact skill id from the runtime discovery list. "
                    "Do not reconstruct it from the display name."
                ),
            },
            "args": {
                "type": "string",
                "description": "Optional opaque args for the skill (often empty).",
            },
            "resource": {
                "type": "string",
                "description": (
                    "Optional relative companion Markdown path advertised by the "
                    "initial Skill result. Load the skill entry point first."
                ),
            },
        },
    },
)


_MARKET_TOOLS: list[dict[str, Any]] = [
    _function_tool(
        name="market_quote_history",
        description=(
            "Canonical market-price read for a latest quote, recent price trend, or "
            "both. Fetches one or more tickers once and returns "
            "citable quote and period-summary evidence plus chart series. Use one widest "
            "requested period; do not also call market_macro_indicators unless the user "
            "explicitly asks for separate macroeconomic context."
        ),
        parameters={
            "type": "object",
            "properties": {
                "tickers": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": 'Provider symbols (e.g. ["BTC-USD", "AAPL"]).',
                },
                "period": {
                    "type": "string",
                    "default": "3mo",
                    "description": "One lookback window: 1mo, 3mo, 6mo, 1y, 2y, 5y, or 10y.",
                },
            },
            "required": ["tickers"],
            "additionalProperties": False,
        },
    ),
    _function_tool(
        name="market_fx_rates",
        description=(
            "Retrieve the latest provider observation for one explicit currency pair. "
            "rate is quote_currency units per one base_currency unit. Includes the "
            "quote date and retrieval time; it is not a historical settlement rate. "
            "An unsuccessful attempt does not establish continuing provider downtime."
        ),
        parameters={
            "type": "object",
            "properties": {
                "base_currency": {
                    "type": "string",
                    "pattern": "^[A-Za-z]{3}$",
                    "description": "Currency to convert from (one unit).",
                },
                "quote_currency": {
                    "type": "string",
                    "pattern": "^[A-Za-z]{3}$",
                    "description": "Currency to convert to.",
                },
            },
            "required": ["base_currency", "quote_currency"],
            "additionalProperties": False,
        },
    ),
    _function_tool(
        name="market_macro_indicators",
        description=(
            "Macroeconomic context bundle (inflation, risk-free proxy, GDP growth). Call "
            "only when the user explicitly asks about macro conditions or their effect; "
            "never use it merely to answer a quote or price-history question."
        ),
        parameters={
            "type": "object",
            "properties": {
                "as_of": {
                    "type": "string",
                    "format": "date",
                    "description": (
                        "Required current ledger business date (YYYY-MM-DD). This tool "
                        "does not serve historical macro observations; provider retrieval "
                        "time is returned separately."
                    ),
                },
            },
            "required": ["as_of"],
            "additionalProperties": False,
        },
    ),
]


# ---------------------------------------------------------------------------
# ---------------------------------------------------------------------------


_CUSTOM_GROUP_CAPABILITY: dict[str, ToolCapabilityKind] = {
    "skills": "skill",
    "market": "analysis",
}

_EVIDENCE_ONLY_TOOL_NAMES = frozenset(
    {
        "market_quote_history",
        "market_fx_rates",
        "market_macro_indicators",
    }
)
_NO_PERSIST_FINANCIAL_TOOL_NAMES = frozenset(
    str(tool["name"]) for tool_group in (_MARKET_TOOLS,) for tool in tool_group
)


def _market_output_validator(name: str):
    def validate(payload: Any) -> dict[str, Any]:
        return validate_market_tool_result(name, payload)

    return validate


def _results_spec_for(name: str) -> ToolResultSpec:
    if name in _NO_PERSIST_FINANCIAL_TOOL_NAMES:
        if name in NORMALIZED_MARKET_TOOL_NAMES:
            output_schema = market_tool_output_schema(name)
            validate_output = _market_output_validator(name)
            model_projector = (
                project_macro_indicators_for_model
                if name == "market_macro_indicators"
                else None
            )
        else:
            output_schema = None
            validate_output = None
            model_projector = None
        return ToolResultSpec(
            output_schema=output_schema,
            validate_output=validate_output,
            model_view=(
                "evidence_only" if name in _EVIDENCE_ONLY_TOOL_NAMES else "full"
            ),
            model_projector=model_projector,
            never_persist=True,
            fetch_tool_name="tool_result_fetch",
        )
    if name in _EVIDENCE_ONLY_TOOL_NAMES:
        return ToolResultSpec(model_view="evidence_only")
    return ToolResultSpec()


def _custom_tool_def(
    tool_schema: dict[str, Any],
    *,
    handler: ToolHandler,
    group: str,
) -> ToolDef:
    name = str(tool_schema["name"])
    description = str(tool_schema.get("description") or "")
    try:
        capability_kind = _CUSTOM_GROUP_CAPABILITY[group]
    except KeyError as exc:
        raise ValueError(
            f"custom tool group {group!r} has no capability contract"
        ) from exc
    return ToolDef(
        name=name,
        input_schema=dict(tool_schema.get("parameters") or {}),
        handler=handler,
        description_builder=description,
        catalog=ToolCatalogSpec(
            contract_version={
                SKILL_TOOL_NAME: "2",
                "market_fx_rates": "3",
                "market_macro_indicators": "2",
                "market_quote_history": "2",
            }.get(name, "1"),
            open_input_schema_paths=(),
        ),
        display=ToolDisplaySpec(
            user_facing_name=_tool_display_name(name),
            group=group,
            capability_kind=capability_kind,
            result_surface="work",
            search_hint=description,
            result_kind="text",
        ),
        evidence=_evidence_spec_for_tool(name),
        results=_results_spec_for(name),
    )


def _ask_user_question_tool_def(
    tool_schema: dict[str, Any],
    *,
    handler: ToolHandler,
) -> ToolDef:
    name = str(tool_schema["name"])
    description = str(tool_schema.get("description") or "")

    def _activity_description(_context: dict[str, Any]) -> str:
        return "Waiting for your selection"

    def _result_summary(context: dict[str, Any]) -> str:
        output = context.get("output")
        if isinstance(output, dict) and isinstance(output.get("summary"), str):
            text = output["summary"].strip()
            if text:
                return text
        return "User answered the clarification prompt"

    def _error_summary(_context: dict[str, Any]) -> str:
        return "Question could not be shown"

    return ToolDef(
        name=name,
        input_schema=dict(tool_schema.get("parameters") or {}),
        handler=handler,
        description_builder=description,
        semantics=ToolSemanticsSpec(
            requires_user_interaction=True,
        ),
        permissions=ToolPermissionSpec(),
        results=ToolResultSpec(never_persist=True),
        display=ToolDisplaySpec(
            user_facing_name="Clarification",
            group="chat",
            capability_kind="action",
            interaction_kind="question",
            result_surface="interaction",
            search_hint=description,
            result_kind="table",
            activity_description=_activity_description,
            tool_use_summary=_activity_description,
            result_summary=_result_summary,
            error_summary=_error_summary,
        ),
        evidence=_evidence_spec_for_tool(name),
    )


def _tool_search_def(
    *,
    handler: ToolHandler,
) -> ToolDef:
    return ToolDef(
        name="tool_search",
        input_schema={
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "BM25 query over capability names, aliases, descriptions, namespaces, and parameter names.",
                },
                "namespace": {
                    "type": "string",
                    "description": "Optional exact namespace filter.",
                },
                "exact": {
                    "type": "string",
                    "description": "Optional exact tool_ref, canonical name, or alias lookup.",
                },
                "limit": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 20,
                    "default": 5,
                    "description": "Maximum number of capability matches to return.",
                },
                "offset": {
                    "type": "integer",
                    "minimum": 0,
                    "default": 0,
                    "description": "Catalog browse/search pagination offset.",
                },
            },
            "additionalProperties": False,
        },
        handler=handler,
        description_builder=(
            "Search the capability catalog. Matching tools are loaded with their native parameter schemas for the next call."
        ),
        results=ToolResultSpec(
            persist_above_chars=None,
            never_persist=True,
        ),
        display=ToolDisplaySpec(
            user_facing_name="Tool Search",
            group="runtime",
            capability_kind="search",
            collapse_kind="search",
        ),
    )


async def _tool_result_fetch_unavailable(
    arguments: dict[str, Any],
) -> dict[str, Any]:
    return {
        "error": True,
        "summary": (
            "Tool result fetch is only available inside a live runtime session."
        ),
        "arguments": arguments,
    }


def _tool_result_fetch_def() -> ToolDef:
    return ToolDef(
        name="tool_result_fetch",
        input_schema={
            "type": "object",
            "properties": {
                "reference_id": {
                    "type": "string",
                    "pattern": "^tr_[A-Za-z0-9_-]+$",
                    "description": (
                        "Reference id from a prior tool_result_reference payload. "
                        "It always starts with tr_. Never pass a vN evidence ref; "
                        "paginate a source tool with its cursor instead."
                    ),
                },
                "view": {
                    "type": "string",
                    "enum": ["preview", "full", "path"],
                    "default": "preview",
                    "description": "Return the preview, full value, or persisted file path.",
                },
                "select_path": {
                    "type": "string",
                    "description": (
                        "Optional dotted path selector for narrowing a nested object "
                        "inside the full payload. For arrays, use a known zero-based "
                        "integer index only; if the index is uncertain, fetch preview "
                        "or full instead of guessing a path. If a selected path returns "
                        "path_unavailable, use the reported valid range or available keys "
                        "instead of retrying adjacent indexes."
                    ),
                },
            },
            "required": ["reference_id"],
            "additionalProperties": False,
        },
        handler=_tool_result_fetch_unavailable,
        description_builder="Fetch a persisted tool result reference.",
        results=ToolResultSpec(
            persist_above_chars=None,
            never_persist=True,
            fetch_tool_name=None,
        ),
        display=ToolDisplaySpec(
            user_facing_name="Tool Result Fetch",
            group="runtime",
            capability_kind="read",
            result_kind="artifact_ref",
        ),
    )
