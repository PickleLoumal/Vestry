"""
Responses-native tool registry for the unified analysis agent.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from vestry.agents.ledger.tools import (
    create_default_proposal_service,
    create_ledger_proposal_tools,
)
from vestry.agents.quant.facts import extract_quant_facts
from vestry.agents.quant.tools import (
    market_fx_rates_impl,
    quant_deep_scan_impl,
    quant_eval_formula_impl,
    quant_get_balance_impl,
    quant_get_cashflow_impl,
    quant_get_expenses_impl,
    quant_get_income_impl,
    quant_simulate_spending_impl,
)
from vestry.agents.scout.facts import extract_scout_facts
from vestry.agents.scout.tools import scout_market_snapshot_impl

if TYPE_CHECKING:
    from vestry.agents.quant import QuantAgent
    from vestry.agents.scout import ScoutAgent

ToolHandler = Callable[..., Awaitable[dict[str, Any]]]


@dataclass(frozen=True, slots=True)
class ResponseToolRegistry:
    tools: list[dict[str, Any]]
    custom_tool_handlers: dict[str, ToolHandler]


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


def _attach_quant_facts(
    tool_name: str,
    payload: dict[str, Any],
    *,
    summary: str | None = None,
) -> dict[str, Any]:
    enriched = dict(payload)
    facts = list(extract_quant_facts(enriched))
    facts.extend(extract_scout_facts(enriched))
    if facts:
        enriched["facts"] = facts
    if summary and not enriched.get("summary"):
        enriched["summary"] = summary
    enriched.setdefault("tool_name", tool_name)
    return enriched


def create_all_tools(
    quant_agent: "QuantAgent",
    scout_agent: "ScoutAgent",
    proposal_service: Any | None = None,
) -> ResponseToolRegistry:
    resolved_proposal_service = proposal_service or create_default_proposal_service()
    native_tools = [
        {"type": "web_search"},
        {"type": "x_search"},
        {"type": "code_interpreter"},
    ]

    custom_tools: list[dict[str, Any]] = [
        _function_tool(
            name="quant_deep_scan",
            description="Run a full financial health scan on the user's ledger and return runway, burn, net worth, and risk metrics.",
            parameters={
                "type": "object",
                "properties": {
                    "cash_flow_months": {
                        "type": "string",
                        "enum": ["3", "6", "12"],
                        "default": "3",
                        "description": "Cash-flow look-back window in months (3, 6, or 12).",
                    },
                    "shock_profile": {
                        "type": "string",
                        "enum": ["mild", "standard", "severe"],
                    },
                    "shock_income_drop_pct": {"type": "number", "minimum": 0, "maximum": 1},
                    "shock_expense_increase_pct": {"type": "number", "minimum": 0, "maximum": 1},
                    "fx_rates": {
                        "type": "object",
                        "additionalProperties": {"type": "number"},
                    },
                },
                "additionalProperties": False,
            },
        ),
        _function_tool(
            name="quant_get_balance",
            description="Get the user's current assets, liabilities, liquid assets, and net worth.",
            parameters={
                "type": "object",
                "properties": {
                    "include_breakdown": {"type": "boolean", "default": False},
                },
                "additionalProperties": False,
            },
        ),
        _function_tool(
            name="quant_get_expenses",
            description="Break down expenses by period, category, filters, and optional comparisons.",
            parameters={
                "type": "object",
                "properties": {
                    "period": {"type": "string", "default": "last_month"},
                    "start_date": {"type": "string"},
                    "end_date": {"type": "string"},
                    "compare_to": {"type": "string"},
                    "categories": {"type": "array", "items": {"type": "string"}},
                    "exclude_categories": {"type": "array", "items": {"type": "string"}},
                    "group_by": {"type": "string", "default": "category"},
                    "sort_by": {"type": "string", "default": "amount"},
                    "include_transactions": {"type": "boolean", "default": False},
                    "top_n": {"type": "integer", "minimum": 1, "maximum": 50, "default": 10},
                },
                "additionalProperties": False,
            },
        ),
        _function_tool(
            name="quant_get_income",
            description="Break down income sources over a requested period.",
            parameters={
                "type": "object",
                "properties": {
                    "period": {"type": "string", "default": "last_month"},
                    "top_n": {"type": "integer", "minimum": 1, "maximum": 50, "default": 10},
                },
                "additionalProperties": False,
            },
        ),
        _function_tool(
            name="quant_get_cashflow",
            description="Return monthly income, expenses, and net cashflow over recent months.",
            parameters={
                "type": "object",
                "properties": {
                    "months": {"type": "integer", "minimum": 1, "maximum": 36, "default": 6},
                },
                "additionalProperties": False,
            },
        ),
        _function_tool(
            name="quant_simulate_spending",
            description="Simulate whether a proposed spending decision is affordable and how it changes runway.",
            parameters={
                "type": "object",
                "properties": {
                    "expense_amount": {"type": "number"},
                    "expense_currency": {"type": "string", "default": "HKD"},
                    "fx_rate": {"type": "number", "default": 1.0},
                    "safety_margin_pct": {"type": "number", "default": 0.05},
                    "source": {"type": "string", "default": "sql"},
                },
                "required": ["expense_amount"],
                "additionalProperties": False,
            },
        ),
        _function_tool(
            name="quant_eval_formula",
            description="Safely evaluate user-facing formulas against current financial context.",
            parameters={
                "type": "object",
                "properties": {
                    "formulas": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "label": {"type": "string"},
                                "formula": {"type": "string"},
                                "expected": {"type": "number"},
                            },
                            "required": ["formula"],
                            "additionalProperties": False,
                        },
                    },
                    "extra_context": {
                        "type": "object",
                        "additionalProperties": {"type": "number"},
                    },
                },
                "required": ["formulas"],
                "additionalProperties": False,
            },
        ),
        _function_tool(
            name="market_fx_rates",
            description="Fetch FX rates for a base currency and return direct plus reverse pairs.",
            parameters={
                "type": "object",
                "properties": {
                    "base_currency": {"type": "string", "default": "HKD"},
                },
                "additionalProperties": False,
            },
        ),
        _function_tool(
            name="market_snapshot",
            description="Fetch live market snapshot data for one or more tickers using local market data integrations.",
            parameters={
                "type": "object",
                "properties": {
                    "tickers": {
                        "type": "array",
                        "items": {"type": "string"},
                    },
                },
                "required": ["tickers"],
                "additionalProperties": False,
            },
        ),
    ]

    async def quant_deep_scan(arguments: dict[str, Any]) -> dict[str, Any]:
        if "cash_flow_months" in arguments:
            arguments["cash_flow_months"] = int(arguments["cash_flow_months"])
        result = await quant_deep_scan_impl(agent=quant_agent, **arguments)
        return _attach_quant_facts(
            "quant_deep_scan",
            result,
            summary="Computed deep financial health scan",
        )

    async def quant_get_balance(arguments: dict[str, Any]) -> dict[str, Any]:
        result = await quant_get_balance_impl(agent=quant_agent, **arguments)
        return _attach_quant_facts(
            "quant_get_balance",
            result,
            summary="Loaded current balance snapshot",
        )

    async def quant_get_expenses(arguments: dict[str, Any]) -> dict[str, Any]:
        result = await quant_get_expenses_impl(agent=quant_agent, **arguments)
        return _attach_quant_facts(
            "quant_get_expenses",
            result,
            summary="Loaded expense breakdown",
        )

    async def quant_get_income(arguments: dict[str, Any]) -> dict[str, Any]:
        result = await quant_get_income_impl(agent=quant_agent, **arguments)
        return _attach_quant_facts(
            "quant_get_income",
            result,
            summary="Loaded income breakdown",
        )

    async def quant_get_cashflow(arguments: dict[str, Any]) -> dict[str, Any]:
        result = await quant_get_cashflow_impl(agent=quant_agent, **arguments)
        return _attach_quant_facts(
            "quant_get_cashflow",
            result,
            summary="Loaded cashflow trend",
        )

    async def quant_simulate_spending(arguments: dict[str, Any]) -> dict[str, Any]:
        result = await quant_simulate_spending_impl(agent=quant_agent, **arguments)
        return _attach_quant_facts(
            "quant_simulate_spending",
            result,
            summary="Simulated spending scenario",
        )

    async def quant_eval_formula(arguments: dict[str, Any]) -> dict[str, Any]:
        result = await quant_eval_formula_impl(agent=quant_agent, **arguments)
        result.setdefault("summary", "Evaluated requested formulas")
        result.setdefault("tool_name", "quant_eval_formula")
        return result

    async def market_fx_rates(arguments: dict[str, Any]) -> dict[str, Any]:
        result = await market_fx_rates_impl(agent=quant_agent, **arguments)
        result.setdefault("summary", "Loaded FX rates")
        result.setdefault("tool_name", "market_fx_rates")
        return result

    async def market_snapshot(arguments: dict[str, Any]) -> dict[str, Any]:
        result = await scout_market_snapshot_impl(agent=scout_agent, **arguments)
        return _attach_quant_facts(
            "market_snapshot",
            result,
            summary="Loaded live market snapshot",
        )

    proposal_tools, proposal_handlers = create_ledger_proposal_tools(resolved_proposal_service)

    return ResponseToolRegistry(
        tools=native_tools + custom_tools + proposal_tools,
        custom_tool_handlers={
            "quant_deep_scan": quant_deep_scan,
            "quant_get_balance": quant_get_balance,
            "quant_get_expenses": quant_get_expenses,
            "quant_get_income": quant_get_income,
            "quant_get_cashflow": quant_get_cashflow,
            "quant_simulate_spending": quant_simulate_spending,
            "quant_eval_formula": quant_eval_formula,
            "market_fx_rates": market_fx_rates,
            "market_snapshot": market_snapshot,
            **proposal_handlers,
        },
    )
