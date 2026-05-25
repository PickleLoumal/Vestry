"""
Responses-native tool registry for the unified analysis agent.

Every custom tool declares a ToolFactConfig that maps its output to the correct
fact extractor(s).  ``_attach_facts`` replaces the former ``_attach_quant_facts``
and uses the per-tool config for source attribution and fact extraction.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any, Literal

from vestry.agents.ledger.tools import (
    create_default_proposal_service,
    create_ledger_proposal_tools,
)
from vestry.agents.quant.engine_facts import (
    extract_account_snapshot_facts,
    extract_allocation_facts,
    extract_anomaly_facts,
    extract_balance_facts,
    extract_bankruptcy_prob_facts,
    extract_burn_stats_facts,
    extract_debt_score_facts,
    extract_drawdown_facts,
    extract_formula_facts,
    extract_fx_rate_facts,
    extract_life_event_facts,
    extract_macro_facts,
    extract_market_facts,
    extract_no_facts,
    extract_portfolio_risk_facts,
    extract_prepay_vs_invest_facts,
    extract_runway_projection_facts,
    extract_stress_test_facts,
)
from vestry.agents.quant.facts import extract_quant_facts
from vestry.agents.quant.tools import (
    cashflow_bankruptcy_prob_impl,
    cashflow_project_runway_impl,
    cashflow_simulate_life_event_impl,
    market_fx_rates_impl,
    market_historical_returns_impl,
    market_macro_indicators_impl,
    quant_account_snapshot_impl,
    quant_analyze_drawdown_impl,
    quant_deep_scan_impl,
    quant_eval_formula_impl,
    quant_get_accounts_impl,
    quant_get_balance_impl,
    quant_get_budget_diagnostics_impl,
    quant_get_cashflow_impl,
    quant_get_expenses_impl,
    quant_get_income_impl,
    quant_simulate_spending_impl,
    risk_analyze_drawdown_impl,
    risk_optimize_allocation_impl,
    risk_portfolio_analysis_impl,
    risk_stress_test_impl,
    scoring_anomaly_detection_impl,
    scoring_burn_stats_impl,
    valuation_debt_score_impl,
    valuation_prepay_vs_invest_impl,
)
from vestry.agents.scout.facts import extract_scout_facts
from vestry.agents.scout.tools import scout_market_snapshot_impl
from vestry.agents.travel.facts import extract_travel_facts
from vestry.agents.travel.tools import (
    travel_budget_affordability_table_impl,
    travel_budget_builder_impl,
    travel_destination_cost_search_impl,
    travel_recovery_plan_impl,
    travel_scenario_compare_impl,
)
from vestry.orchestrator.ask_user_question import (
    ASK_USER_QUESTION_TOOL_NAME,
    ask_user_question_handler,
)
from vestry.orchestrator.tool_contract import (
    NativeToolAdapter,
    ToolDef,
    ToolDisplaySpec,
    ToolFactSpec,
    ToolPermissionSpec,
    ToolResultSpec,
    ToolSemanticsSpec,
)
from vestry.orchestrator.tool_policy import PermissionDecision
from vestry.orchestrator.tool_pool import (
    RequestScopedToolPool,
    ToolPoolRequest,
    ToolRegistry,
    assemble_tool_pool,
)
from vestry.orchestrator.tool_search import (
    apply_deferred_tool_semantics,
    build_tool_search_handler,
)
from vestry.orchestrator.tools_remember import (
    REMEMBER_TOOL_NAME,
    REMEMBER_TOOL_SCHEMA,
    make_remember_handler,
    render_remember_tool_description,
)
from vestry.runtime.skills.constants import SKILL_TOOL_NAME
from vestry.runtime.skills.skill_tool import skill_tool_handler

if TYPE_CHECKING:
    from vestry.agents.quant import QuantAgent
    from vestry.agents.scout import ScoutAgent
    from vestry.infrastructure.rag.curated import CuratedMemoryService

ToolHandler = Callable[..., Awaitable[dict[str, Any]]]
FactExtractor = Callable[[dict[str, Any]], list[dict[str, Any]]]
FactSource = Literal["quant", "calc", "scout"]


@dataclass(frozen=True, slots=True)
class ToolFactConfig:
    extractors: tuple[FactExtractor, ...]
    summary: str = ""
    fact_source_override: FactSource | None = None


@dataclass(frozen=True, slots=True)
class ResponseToolRegistry:
    tools: list[dict[str, Any]]
    custom_tool_handlers: dict[str, ToolHandler]
    tool_defs: tuple[ToolDef, ...] = ()
    request_ctx: ToolPoolRequest | None = None

    def get_tool_def(self, name: str) -> ToolDef | None:
        for tool_def in self.tool_defs:
            if tool_def.matches_name(name):
                return tool_def
        return None


def _all_custom_tool_handlers(registry: ToolRegistry) -> dict[str, ToolHandler]:
    handlers: dict[str, ToolHandler] = {}
    for tool_def in registry.tool_defs:
        handler = tool_def.custom_handler
        if handler is not None:
            handlers[tool_def.name] = handler
    return handlers


# ---------------------------------------------------------------------------
# Per-tool fact configs
# ---------------------------------------------------------------------------

TOOL_FACT_CONFIGS: dict[str, ToolFactConfig] = {
    "quant_deep_scan": ToolFactConfig(
        extractors=(extract_quant_facts,),
        summary="Analyzing financials",
    ),
    "quant_get_balance": ToolFactConfig(
        extractors=(extract_balance_facts,),
        summary="Checking balance",
        fact_source_override="quant",
    ),
    "quant_get_expenses": ToolFactConfig(
        extractors=(extract_quant_facts,),
        summary="Expense breakdown",
    ),
    "quant_get_income": ToolFactConfig(
        extractors=(extract_quant_facts,),
        summary="Income breakdown",
    ),
    "quant_get_cashflow": ToolFactConfig(
        extractors=(extract_quant_facts,),
        summary="Cash flow analysis",
    ),
    "quant_get_budget_diagnostics": ToolFactConfig(
        extractors=(extract_quant_facts,),
        summary="Budget diagnostics",
    ),
    "quant_simulate_spending": ToolFactConfig(
        extractors=(extract_quant_facts,),
        summary="Spending simulation",
    ),
    "quant_analyze_drawdown": ToolFactConfig(
        extractors=(extract_drawdown_facts,),
        summary="Drawdown analysis",
        fact_source_override="calc",
    ),
    "quant_get_accounts": ToolFactConfig(
        extractors=(extract_no_facts,),
        summary="Account schema",
    ),
    "quant_account_snapshot": ToolFactConfig(
        extractors=(extract_account_snapshot_facts,),
        summary="Account snapshot",
        fact_source_override="quant",
    ),
    "quant_eval_formula": ToolFactConfig(
        extractors=(extract_formula_facts,),
        summary="Formula evaluation",
        fact_source_override="calc",
    ),
    "market_snapshot": ToolFactConfig(
        extractors=(extract_market_facts, extract_scout_facts),
        summary="Live market snapshot",
        fact_source_override="scout",
    ),
    "market_fx_rates": ToolFactConfig(
        extractors=(extract_fx_rate_facts,),
        summary="FX rates",
        fact_source_override="scout",
    ),
    "market_macro_indicators": ToolFactConfig(
        extractors=(extract_macro_facts,),
        summary="Macro indicators",
        fact_source_override="scout",
    ),
    "market_historical_returns": ToolFactConfig(
        extractors=(extract_no_facts,),
        summary="Historical return data",
        fact_source_override="scout",
    ),
    "cashflow_project_runway": ToolFactConfig(
        extractors=(extract_runway_projection_facts,),
        summary="Runway projection",
        fact_source_override="calc",
    ),
    "cashflow_simulate_life_event": ToolFactConfig(
        extractors=(extract_life_event_facts,),
        summary="Life event simulation",
        fact_source_override="calc",
    ),
    "cashflow_bankruptcy_prob": ToolFactConfig(
        extractors=(extract_bankruptcy_prob_facts,),
        summary="Bankruptcy Monte Carlo",
        fact_source_override="calc",
    ),
    "risk_portfolio_analysis": ToolFactConfig(
        extractors=(extract_portfolio_risk_facts,),
        summary="Portfolio risk metrics",
        fact_source_override="calc",
    ),
    "risk_optimize_allocation": ToolFactConfig(
        extractors=(extract_allocation_facts,),
        summary="Allocation optimization",
        fact_source_override="calc",
    ),
    "risk_stress_test": ToolFactConfig(
        extractors=(extract_stress_test_facts,),
        summary="Stress test",
        fact_source_override="calc",
    ),
    "risk_analyze_drawdown": ToolFactConfig(
        extractors=(extract_drawdown_facts,),
        summary="Portfolio drawdown analysis",
        fact_source_override="calc",
    ),
    "valuation_debt_score": ToolFactConfig(
        extractors=(extract_debt_score_facts,),
        summary="Debt quality score",
        fact_source_override="calc",
    ),
    "valuation_prepay_vs_invest": ToolFactConfig(
        extractors=(extract_prepay_vs_invest_facts,),
        summary="Prepay vs invest comparison",
        fact_source_override="calc",
    ),
    "scoring_anomaly_detection": ToolFactConfig(
        extractors=(extract_anomaly_facts,),
        summary="Anomaly detection",
        fact_source_override="calc",
    ),
    "scoring_burn_stats": ToolFactConfig(
        extractors=(extract_burn_stats_facts,),
        summary="Burn rate statistics",
        fact_source_override="quant",
    ),
    "travel_destination_cost_search": ToolFactConfig(
        extractors=(extract_travel_facts,),
        summary="Researching destination costs",
        fact_source_override="scout",
    ),
    "travel_budget_builder": ToolFactConfig(
        extractors=(extract_travel_facts,),
        summary="Building travel budget",
        fact_source_override="calc",
    ),
    "travel_scenario_compare": ToolFactConfig(
        extractors=(extract_travel_facts,),
        summary="Comparing travel scenarios",
        fact_source_override="calc",
    ),
    "travel_budget_affordability_table": ToolFactConfig(
        extractors=(extract_travel_facts,),
        summary="Building travel affordability table",
        fact_source_override="calc",
    ),
    "travel_recovery_plan": ToolFactConfig(
        extractors=(extract_travel_facts,),
        summary="Calculating travel recovery plan",
        fact_source_override="calc",
    ),
    "tool_result_fetch": ToolFactConfig(
        extractors=(extract_no_facts,),
        summary="Fetch persisted tool result",
    ),
    "tool_search": ToolFactConfig(
        extractors=(extract_no_facts,),
        summary="Tool search",
    ),
    ASK_USER_QUESTION_TOOL_NAME: ToolFactConfig(
        extractors=(extract_no_facts,),
        summary="Ask user question",
    ),
    SKILL_TOOL_NAME: ToolFactConfig(
        extractors=(extract_no_facts,),
        summary="Learning skill",
    ),
}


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
        "Ask the user one or more multiple-choice questions and wait for their picks "
        "before continuing. Use for finite clarifications (e.g. which account, which "
        "category) instead of asking them to type free-form replies only. "
        "For bookkeeping requests with multiple independent transactions, ask each "
        "transaction separately by default unless the user already made the field "
        "shared across the full batch. "
        "Each `question` string must scope to a single transaction/line item: do not "
        "enumerate multiple user-mentioned spends or amounts inside one question "
        "(use separate questions, or a true pairwise A-vs-B clarification only). "
        "Do not add an 'Other' option in `options`; the UI offers custom input. "
        "End each `question` with a question mark. Put the recommended choice first "
        "and append (Recommended) to its label when applicable."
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
                    "Questions to present (1-4). Question strings must be unique. "
                    "Each question must ask exactly one decision only; split account, "
                    "category, amount, date, or similar ambiguities into separate questions. "
                    "Never bundle multiple transactions or multiple user-mentioned amounts "
                    "into one question text."
                ),
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["question", "header", "options"],
                    "properties": {
                        "question": {
                            "type": "string",
                            "description": (
                                "Full question text; used as key for answers. Ask exactly "
                                "one thing per question. Never combine account + category "
                                "or any other two decisions in the same question. "
                                "Scope each question to a single transaction/line item; "
                                "do not list multiple spends/amounts in one prompt unless "
                                "it is a pairwise A-vs-B choice."
                            ),
                        },
                        "header": {
                            "type": "string",
                            "description": "Short chip label (e.g. Account, Category).",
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
            "answers": {
                "type": "object",
                "additionalProperties": {"type": "string"},
                "description": "Filled by the app after the user selects; omit on the initial call.",
            },
            "annotations": {
                "type": "object",
                "additionalProperties": {
                    "type": "object",
                    "additionalProperties": False,
                    "properties": {
                        "preview": {"type": "string"},
                        "notes": {"type": "string"},
                    },
                },
                "description": "Optional per-question user annotations keyed by question text.",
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
        "Load a Vestry runtime Skill protocol by id (same discovery/inline pattern as "
        "Claude Code). Call this before applying a skill-specific workflow; full "
        "instructions arrive in the tool result, not in the system discovery list."
    ),
    parameters={
        "type": "object",
        "additionalProperties": False,
        "required": ["skill"],
        "properties": {
            "skill": {
                "type": "string",
                "description": "Skill id from the discovery list (e.g. travel-budget).",
            },
            "args": {
                "type": "string",
                "description": "Optional opaque args for the skill (often empty).",
            },
        },
    },
)


def _attach_facts(
    tool_name: str,
    payload: dict[str, Any],
) -> dict[str, Any]:
    """Enrich a tool output dict with extracted facts using per-tool config."""
    config = TOOL_FACT_CONFIGS.get(tool_name)
    enriched = dict(payload)
    if config:
        facts: list[dict[str, Any]] = []
        for extractor in config.extractors:
            facts.extend(extractor(enriched))
        if config.fact_source_override is not None:
            for fact in facts:
                if isinstance(fact, dict):
                    fact["source"] = config.fact_source_override
        if facts:
            enriched["facts"] = facts
        if config.summary and not enriched.get("summary"):
            enriched["summary"] = config.summary
    enriched.setdefault("tool_name", tool_name)
    return enriched


# ---------------------------------------------------------------------------
# Tool definitions (JSON Schema for Responses API)
# ---------------------------------------------------------------------------

_QUANT_TOOLS: list[dict[str, Any]] = [
    _function_tool(
        name="quant_deep_scan",
        description=(
            "Ledger-driven financial health scan: burn rate, runway, savings rate, "
            "expense/income patterning, and an income/expense shock stress case. "
            "Derives cash-flow behavior from recorded activity—not a substitute for "
            "point-in-time net worth. For net worth, assets, liabilities, and liquid "
            "balances, call quant_get_balance."
        ),
        parameters={
            "type": "object",
            "properties": {
                "cash_flow_months": {
                    "type": "string",
                    "enum": ["3", "6", "12"],
                    "default": "3",
                    "description": "Look-back window (months) for cash-flow and trend inputs.",
                },
                "shock_profile": {
                    "type": "string",
                    "enum": ["mild", "standard", "severe"],
                    "description": (
                        "Optional preset that sets default shock magnitudes when "
                        "shock_income_drop_pct / shock_expense_increase_pct are omitted."
                    ),
                },
                "shock_income_drop_pct": {
                    "type": "number",
                    "minimum": 0,
                    "maximum": 1,
                    "description": (
                        "Fractional income reduction in the shock case (0-1; e.g. 0.2 = 20%). "
                        "Values greater than 1 are treated as percent and divided by 100."
                    ),
                },
                "shock_expense_increase_pct": {
                    "type": "number",
                    "minimum": 0,
                    "maximum": 1,
                    "description": (
                        "Fractional expense increase in the shock case (0-1; e.g. 0.15 = 15%). "
                        "Values greater than 1 are treated as percent and divided by 100."
                    ),
                },
                "fx_rates": {
                    "type": "object",
                    "additionalProperties": {"type": "number"},
                    "description": (
                        "Optional FX conversion map for multi-currency context during the scan "
                        "(currency code or pair key → rate vs ledger reporting currency)."
                    ),
                },
            },
            "additionalProperties": False,
        },
    ),
    _function_tool(
        name="quant_get_balance",
        description=(
            "Point-in-time net worth, total assets, total liabilities, and liquid assets "
            "from the PostgreSQL ledger, in the ledger reporting currency. Use this—not "
            "quant_deep_scan—as the canonical source for balance-sheet figures."
        ),
        parameters={
            "type": "object",
            "properties": {
                "include_breakdown": {
                    "type": "boolean",
                    "default": False,
                    "description": "Include per-account asset/liability breakdown.",
                },
            },
            "additionalProperties": False,
        },
    ),
    _function_tool(
        name="quant_get_expenses",
        description=(
            "Expense aggregation from the ledger: totals, category (or time-bucket) "
            "breakdown, optional period-over-period comparison, and optional transaction "
            "samples. Use group_by day/week/month for spend trends; category for ranking."
        ),
        parameters={
            "type": "object",
            "properties": {
                "period": {
                    "type": "string",
                    "default": "last_month",
                    "description": (
                        "Relative window when start_date/end_date are omitted: last_month, "
                        "this_month, ytd, last_3_months, last_N_complete_months "
                        "(for example last_3_complete_months), last_year, or all_time."
                    ),
                },
                "start_date": {
                    "type": "string",
                    "description": "Inclusive range start (YYYY-MM-DD); overrides relative period when paired.",
                },
                "end_date": {
                    "type": "string",
                    "description": "Inclusive range end (YYYY-MM-DD).",
                },
                "compare_to": {
                    "type": "string",
                    "description": (
                        "Comparison baseline: yoy (prior-year same window) or omit for "
                        "prior period of equal length immediately before the main window."
                    ),
                },
                "categories": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": (
                        "Include only these category names or root category paths "
                        "(case-insensitive)."
                    ),
                },
                "exclude_categories": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Exclude these category names (case-insensitive).",
                },
                "group_by": {
                    "type": "string",
                    "default": "category",
                    "description": "category | day | week | month. Time buckets populate trend; category returns top_n ranks.",
                },
                "sort_by": {
                    "type": "string",
                    "default": "amount",
                    "description": "amount (descending) or name (alphabetical).",
                },
                "include_transactions": {
                    "type": "boolean",
                    "default": False,
                    "description": "If true, include up to 100 sampled line items in the response.",
                },
                "top_n": {
                    "type": "integer",
                    "minimum": 0,
                    "maximum": 50,
                    "default": 10,
                    "description": (
                        "Cap for ranked categories. Use 0 to return all categories. "
                        "Ignored for pure time-series group_by."
                    ),
                },
                "category_match": {
                    "type": "string",
                    "enum": ["exact", "root"],
                    "default": "exact",
                    "description": (
                        "exact matches a full category path; root includes descendants "
                        "when categories contains a root category path."
                    ),
                },
            },
            "additionalProperties": False,
        },
    ),
    _function_tool(
        name="quant_get_income",
        description=(
            "Income aggregation from the ledger by source/category for a chosen window, "
            "with ranked top contributors. Same period tokens as quant_get_expenses."
        ),
        parameters={
            "type": "object",
            "properties": {
                "period": {
                    "type": "string",
                    "default": "last_month",
                    "description": (
                        "Relative window: last_month, this_month, ytd, last_3_months, "
                        "last_year, all_time (matching quant_get_expenses)."
                    ),
                },
                "top_n": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 50,
                    "default": 10,
                    "description": "Maximum number of income sources to return, by amount.",
                },
            },
            "additionalProperties": False,
        },
    ),
    _function_tool(
        name="quant_get_cashflow",
        description=(
            "Consecutive monthly income, expense, and net series from the ledger for "
            "burn trend, savings cadence, and runway-style intuition."
        ),
        parameters={
            "type": "object",
            "properties": {
                "months": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 36,
                    "default": 6,
                    "description": "Number of recent calendar months to include (most recent first in series).",
                },
            },
            "additionalProperties": False,
        },
    ),
    _function_tool(
        name="quant_get_budget_diagnostics",
        description=(
            "Budget-fit diagnostics for recent complete months. Returns root-category "
            "monthly amounts, average, median, max, active/zero months, volatility, "
            "sparse flags, data-driven category type, confirmation requirements, "
            "cash-flow summary, savings rate, fixed-candidate share, and liquidity "
            "coverage. Use before proposing budget reallocations."
        ),
        parameters={
            "type": "object",
            "properties": {
                "months": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 12,
                    "default": 3,
                    "description": (
                        "Number of recent complete calendar months to diagnose. "
                        "Default 3; excludes the current partial month."
                    ),
                },
            },
            "additionalProperties": False,
        },
    ),
    _function_tool(
        name="quant_simulate_spending",
        description=(
            "What-if for a one-off expense: converts to ledger currency if needed, "
            "then estimates runway impact and affordability against current burn/context. "
            "Does not post a transaction."
        ),
        parameters={
            "type": "object",
            "properties": {
                "expense_amount": {
                    "type": "number",
                    "description": "Purchase amount in expense_currency.",
                },
                "expense_currency": {
                    "type": "string",
                    "default": "HKD",
                    "description": "ISO currency code for expense_amount.",
                },
                "fx_rate": {
                    "type": "number",
                    "default": 1.0,
                    "description": "Multiply amount by this to reach ledger reporting currency (1.0 if already reporting currency).",
                },
                "safety_margin_pct": {
                    "type": "number",
                    "default": 0.05,
                    "description": "Extra buffer fraction (e.g. 0.05 = 5%) applied in affordability logic.",
                },
            },
            "required": ["expense_amount"],
            "additionalProperties": False,
        },
    ),
    _function_tool(
        name="quant_analyze_drawdown",
        description=(
            "Historical crisis drawdown (peak-to-trough loss, worst month, liquidity impact) "
            "using the risk engine: net worth and liquid assets load from the ledger, and "
            "portfolio weights are inferred from the ledger snapshot—no holdings argument. "
            "Prefer risk_analyze_drawdown when you have explicit {ticker: weight} allocations "
            "to analyze; use this for a fast, ledger-default stress path."
        ),
        parameters={
            "type": "object",
            "properties": {
                "scenario": {
                    "type": "string",
                    "default": "2020_covid",
                    "description": "Built-in crisis scenario identifier (e.g. 2020_covid, 2008_gfc).",
                },
            },
            "additionalProperties": False,
        },
    ),
    _function_tool(
        name="quant_get_accounts",
        description=(
            "Structural chart of accounts: account names, types, and hierarchy markers from "
            "the ledger—no balances or transaction totals (use quant_get_balance / flow tools for money)."
        ),
        parameters={
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
    ),
    _function_tool(
        name="quant_account_snapshot",
        description=(
            "Single-account snapshot: current balance, account type/currency, and recent "
            "transactions for one ledger account. Use this whenever the user asks about a "
            "specific @mentioned account's balance/assets/holdings. If exactly one account "
            "was @mentioned, omit account_id and the runtime will use that account."
        ),
        parameters={
            "type": "object",
            "properties": {
                "account_id": {
                    "type": "string",
                    "description": (
                        "Ledger account UUID. Optional when the user selected exactly one "
                        "@account mention in the chat composer."
                    ),
                },
            },
            "additionalProperties": False,
        },
    ),
    _function_tool(
        name="quant_eval_formula",
        description=(
            "Safe arithmetic expressions over the live ledger snapshot: variables include "
            "net_worth, liquid_assets, total_assets, total_liabilities, and other keys "
            "injected from the current financial context. Use for bespoke ratios or checks "
            "without inventing numbers. Optional per-formula expected values enable "
            "sanity / regression comparison against a reference number—not user goals."
        ),
        parameters={
            "type": "object",
            "properties": {
                "formulas": {
                    "type": "array",
                    "description": "One or more independent expressions evaluated in the same context.",
                    "items": {
                        "type": "object",
                        "properties": {
                            "label": {
                                "type": "string",
                                "description": "Optional display name for the result row.",
                            },
                            "formula": {
                                "type": "string",
                                "description": (
                                    "Expression using + - * / parentheses and named variables "
                                    "from context (e.g. liquid_assets / net_worth)."
                                ),
                            },
                            "expected": {
                                "type": "number",
                                "description": (
                                    "Optional reference value; if set, response includes relative "
                                    "error and match flag (tolerance ~2%). Omit for normal use."
                                ),
                            },
                        },
                        "required": ["formula"],
                        "additionalProperties": False,
                    },
                },
                "extra_context": {
                    "type": "object",
                    "additionalProperties": {"type": "number"},
                    "description": "Optional numeric overrides or ad hoc variables merged into the evaluation context.",
                },
            },
            "required": ["formulas"],
            "additionalProperties": False,
        },
    ),
]

_CASHFLOW_TOOLS: list[dict[str, Any]] = [
    _function_tool(
        name="cashflow_project_runway",
        description=(
            "Deterministic runway projection (base / optimistic / pessimistic paths) via "
            "the Cashflower engine. Omit numeric inputs to pull liquid assets, income, "
            "and expenses from the ledger; pass overrides only when the user gives "
            "explicit figures."
        ),
        parameters={
            "type": "object",
            "properties": {
                "liquid_assets": {
                    "type": "number",
                    "description": "Override: current liquid assets in HKD.",
                },
                "monthly_income": {
                    "type": "number",
                    "description": "Override: avg monthly income.",
                },
                "monthly_expense": {
                    "type": "number",
                    "description": "Override: avg monthly expense.",
                },
                "monthly_burn": {
                    "type": "number",
                    "description": "Optional: override burn rate if different from expense.",
                },
                "scenarios": {
                    "type": "array",
                    "items": {"type": "object"},
                    "description": "Additional what-if scenarios.",
                },
            },
            "additionalProperties": False,
        },
    ),
    _function_tool(
        name="cashflow_simulate_life_event",
        description=(
            "Stress-test runway after a discrete life event (job_loss, medical, relocation, "
            "baby, sabbatical, …): event-specific deltas combine with ledger-resolved "
            "starting balances when overrides are not supplied."
        ),
        parameters={
            "type": "object",
            "properties": {
                "event_type": {
                    "type": "string",
                    "description": "Event type: job_loss, medical, relocation, baby, sabbatical, etc.",
                },
                "liquid_assets": {"type": "number"},
                "monthly_income": {"type": "number"},
                "monthly_expense": {"type": "number"},
                "event_params": {
                    "type": "object",
                    "description": "Event-specific parameters (e.g. cost, duration).",
                },
            },
            "required": ["event_type"],
            "additionalProperties": False,
        },
    ),
    _function_tool(
        name="cashflow_bankruptcy_prob",
        description=(
            "Monte Carlo estimate of running out of liquid assets within the horizon under "
            "stochastic cashflow assumptions. Inputs default from the ledger when omitted. "
            "Illustrative model output—not a credit rating, legal insolvency forecast, or "
            "investment advice."
        ),
        parameters={
            "type": "object",
            "properties": {
                "liquid_assets": {
                    "type": "number",
                    "description": "Override starting liquid assets.",
                },
                "monthly_income": {
                    "type": "number",
                    "description": "Override mean or path driver for income.",
                },
                "monthly_expense": {
                    "type": "number",
                    "description": "Override expense level used in simulation.",
                },
                "num_simulations": {
                    "type": "integer",
                    "default": 10000,
                    "description": "Monte Carlo sample size (higher = smoother estimate, more CPU).",
                },
                "months": {
                    "type": "integer",
                    "default": 120,
                    "description": "Projection horizon in months.",
                },
            },
            "additionalProperties": False,
        },
    ),
]

_RISK_TOOLS: list[dict[str, Any]] = [
    _function_tool(
        name="risk_portfolio_analysis",
        description=(
            "Portfolio risk analytics from historical returns: CVaR, VaR, Sharpe, "
            "volatility, and max drawdown. Pass holdings as {ticker: weight} fractions "
            "(non-negative, sum ~1). Return series are fetched from market data when "
            "historical_returns is omitted."
        ),
        parameters={
            "type": "object",
            "properties": {
                "holdings": {
                    "type": "object",
                    "additionalProperties": {"type": "number"},
                    "description": (
                        "Portfolio weights as allocation fractions (non-negative, typically sum to 1.0), "
                        'e.g. {"SPY": 0.6, "AGG": 0.4}.'
                    ),
                },
                "historical_returns": {
                    "type": "object",
                    "description": "Optional pre-built return matrix keyed like internal risk helpers; omit for auto-fetch.",
                },
            },
            "required": ["holdings"],
            "additionalProperties": False,
        },
    ),
    _function_tool(
        name="risk_optimize_allocation",
        description=(
            "Rebalance suggestion via Riskfolio-Lib from current weights and history: "
            "risk_parity (equal risk contribution), min_variance, or max_sharpe. Supply "
            "historical_returns only if you already fetched it; otherwise the engine loads data."
        ),
        parameters={
            "type": "object",
            "properties": {
                "holdings": {
                    "type": "object",
                    "additionalProperties": {"type": "number"},
                    "description": "Starting weights as fractions (≥0, typically sum to ~1).",
                },
                "historical_returns": {
                    "type": "object",
                    "description": "Optional returns payload; omit to fetch by ticker from market data.",
                },
                "objective": {
                    "type": "string",
                    "enum": ["risk_parity", "min_variance", "max_sharpe"],
                    "default": "risk_parity",
                    "description": "Optimization objective (Riskfolio-Lib).",
                },
            },
            "required": ["holdings"],
            "additionalProperties": False,
        },
    ),
    _function_tool(
        name="risk_stress_test",
        description=(
            "Apply a named historical shock template (e.g. 2020_covid, 2008_gfc, 2022_rates) "
            "to the given weight vector and return scenario-specific loss estimates."
        ),
        parameters={
            "type": "object",
            "properties": {
                "holdings": {
                    "type": "object",
                    "additionalProperties": {"type": "number"},
                    "description": "Portfolio weights as fractions (non-negative; typical sum ~1).",
                },
                "scenario": {
                    "type": "string",
                    "description": "Scenario id aligned with the risk template catalog (e.g. 2020_covid, 2008_gfc).",
                },
            },
            "required": ["holdings", "scenario"],
            "additionalProperties": False,
        },
    ),
    _function_tool(
        name="risk_analyze_drawdown",
        description=(
            "Full historical drawdown study with explicit holdings: peak-to-trough loss, "
            "worst month, liquidity impact, recovery hints. Requires portfolio_holdings "
            "{ticker: weight}; net worth and liquid assets default from the ledger. "
            "Contrast quant_analyze_drawdown, which infers weights from the ledger only "
            "and takes no holdings argument."
        ),
        parameters={
            "type": "object",
            "properties": {
                "portfolio_holdings": {
                    "type": "object",
                    "additionalProperties": {"type": "number"},
                    "description": "Required allocation fractions per tradable symbol in the scenario set.",
                },
                "current_net_worth": {
                    "type": "number",
                    "description": "Optional override; otherwise loaded from ledger net worth.",
                },
                "current_liquid_assets": {
                    "type": "number",
                    "description": "Optional override; otherwise derived from ledger liquidity breakdown.",
                },
                "scenario": {
                    "type": "string",
                    "default": "2020_covid",
                    "description": "Historical stress id (same naming as quant_analyze_drawdown).",
                },
            },
            "required": ["portfolio_holdings"],
            "additionalProperties": False,
        },
    ),
]

_VALUATION_TOOLS: list[dict[str, Any]] = [
    _function_tool(
        name="valuation_debt_score",
        description=(
            "Mortgage + other debt service quality: DSCR-style coverage, 0-100 debt score, "
            "and amortization detail via numpy-financial conventions. Monthly income defaults "
            "from the ledger when not passed. mortgage_rate is annual percent APR, not decimal."
        ),
        parameters={
            "type": "object",
            "properties": {
                "mortgage_principal": {
                    "type": "number",
                    "description": "Loan principal in account currency.",
                },
                "mortgage_rate": {
                    "type": "number",
                    "description": "Annual note rate in percent (e.g. 3.5 means 3.5% APR), matching numpy-financial pmt().",
                },
                "mortgage_term_years": {
                    "type": "integer",
                    "description": "Loan term in years.",
                },
                "other_debt_monthly": {
                    "type": "number",
                    "default": 0,
                    "description": "Other monthly debt payments.",
                },
                "monthly_income": {
                    "type": "number",
                    "description": "Override: auto-resolves from ledger.",
                },
            },
            "required": ["mortgage_principal", "mortgage_rate", "mortgage_term_years"],
            "additionalProperties": False,
        },
    ),
    _function_tool(
        name="valuation_prepay_vs_invest",
        description=(
            "Compare allocating a lump sum to mortgage prepayment versus investing it at "
            "an assumed return (numpy-financial NPV-style framing). mortgage_rate: annual "
            "percent (same as valuation_debt_score). expected_return: annual return as "
            "decimal (0.08 = 8%). horizon fixed in whole years."
        ),
        parameters={
            "type": "object",
            "properties": {
                "prepay_amount": {
                    "type": "number",
                    "description": "Lump sum in account currency.",
                },
                "mortgage_rate": {
                    "type": "number",
                    "description": "Annual mortgage rate in percent (e.g. 4.0 for 4% APR).",
                },
                "expected_return": {
                    "type": "number",
                    "description": "Expected annual investment return as decimal (0.07 = 7% per year).",
                },
                "years": {"type": "integer", "description": "Horizon in whole years."},
            },
            "required": ["prepay_amount", "mortgage_rate", "expected_return", "years"],
            "additionalProperties": False,
        },
    ),
]

_MARKET_TOOLS: list[dict[str, Any]] = [
    _function_tool(
        name="market_snapshot",
        description=(
            "Latest tradable quote snapshot for one or more tickers (equities/ETFs). "
            "Treat as market-data delayed snapshots suitable for modeling, not a guaranteed "
            "live order price."
        ),
        parameters={
            "type": "object",
            "properties": {
                "tickers": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": 'Ticker symbols (e.g. ["TSLA", "NVDA"]).',
                },
            },
            "required": ["tickers"],
            "additionalProperties": False,
        },
    ),
    _function_tool(
        name="market_fx_rates",
        description=(
            "FX cross-rates anchored to base_currency (default HKD): each key reports a "
            "pair rate and the reciprocal for convenience. Use for conversion context in "
            "queries and tools."
        ),
        parameters={
            "type": "object",
            "properties": {
                "base_currency": {
                    "type": "string",
                    "default": "HKD",
                    "description": "ISO currency treated as '1 unit' in the returned table (quote currency per pair).",
                },
            },
            "additionalProperties": False,
        },
    ),
    _function_tool(
        name="market_macro_indicators",
        description=(
            "Macro context bundle (e.g. inflation, risk-free proxy, GDP growth) resolved via "
            "the market-data stack (Scout/OpenBB when available, else configured defaults). "
            "Values may be modelled or cached—state freshness when reporting to end users."
        ),
        parameters={
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
    ),
    _function_tool(
        name="market_historical_returns",
        description=(
            "Historical total-return or price-return series for risk and charting. Risk "
            "tools call this automatically; invoke directly when you need the raw window "
            "for explanation or visualization."
        ),
        parameters={
            "type": "object",
            "properties": {
                "tickers": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Symbols consistent with the market data provider (e.g. SPY, AAPL).",
                },
                "period": {
                    "type": "string",
                    "default": "5y",
                    "description": "Lookback token: 1y, 2y, 5y, 10y, max (provider-dependent).",
                },
            },
            "required": ["tickers"],
            "additionalProperties": False,
        },
    ),
]

_SCORING_TOOLS: list[dict[str, Any]] = [
    _function_tool(
        name="scoring_anomaly_detection",
        description=(
            "Flag outlier months in expense levels using z-scores vs the series mean. "
            "When values is omitted, monthly expense totals load from the ledger for "
            "the last months window."
        ),
        parameters={
            "type": "object",
            "properties": {
                "values": {
                    "type": "array",
                    "items": {"type": "number"},
                    "description": "Optional explicit series (e.g. monthly spend); omit to use ledger expenses.",
                },
                "z_threshold": {
                    "type": "number",
                    "default": 2.5,
                    "description": "Standard-deviation multiple beyond which a point is flagged (typical 2-3).",
                },
                "labels": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Optional parallel labels (e.g. YYYY-MM) for output rows; auto from ledger if omitted.",
                },
                "months": {
                    "type": "integer",
                    "default": 12,
                    "description": "Ledger lookback length when values is not provided.",
                },
            },
            "additionalProperties": False,
        },
    ),
    _function_tool(
        name="scoring_burn_stats",
        description=(
            "Descriptive stats on monthly burn (positive net outflow): mean, dispersion, "
            "and volatility proxy. burn_series defaults from ledger cashflow when missing."
        ),
        parameters={
            "type": "object",
            "properties": {
                "burn_series": {
                    "type": "array",
                    "items": {"type": "number"},
                    "description": "Optional explicit burn per month; omit to derive from ledger net cashflow.",
                },
                "months": {
                    "type": "integer",
                    "default": 12,
                    "description": "Months of ledger history when burn_series is omitted.",
                },
            },
            "additionalProperties": False,
        },
    ),
]

_TRAVEL_DESTINATION_COST_SEARCH_TOOL = _function_tool(
    name="travel_destination_cost_search",
    description=(
        "Research destination travel costs before giving travel financial advice. "
        "Use for food, lodging, local transport, attractions, seasonality, and "
        "flight-pricing context; returns source URLs and confidence."
    ),
    parameters={
        "type": "object",
        "properties": {
            "destination": {"type": "string"},
            "origin": {"type": "string", "default": ""},
            "duration_days": {"type": "integer"},
            "style": {
                "type": "string",
                "default": "base",
                "enum": ["lean", "base", "comfort", "splurge"],
            },
            "lodging_style": {"type": "string", "default": "normal hotel"},
            "currency": {"type": "string", "default": "HKD"},
            "include_flights": {"type": "boolean", "default": True},
        },
        "required": ["destination"],
        "additionalProperties": False,
    },
)

_TRAVEL_TOOLS: list[dict[str, Any]] = [
    # Temporarily hidden from the model surface. Keep the schema and handler in
    # place so existing direct tests and future re-enable work stay low-risk.
    # _TRAVEL_DESTINATION_COST_SEARCH_TOOL,
    _function_tool(
        name="travel_budget_builder",
        description=(
            "Build category-level travel budget scenarios from researched or user-provided "
            "cost assumptions. Includes fixed transport, lodging, daily variable spend, "
            "activities, hidden costs, contingency, and remaining-to-pay."
        ),
        parameters={
            "type": "object",
            "properties": {
                "currency": {"type": "string", "default": "HKD"},
                "scenarios": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "scenario_name": {"type": "string"},
                            "currency": {"type": "string"},
                            "fixed_transport": {
                                "type": "number",
                                "default": 0,
                                "minimum": 0,
                            },
                            "nightly_lodging": {
                                "type": "number",
                                "default": 0,
                                "minimum": 0,
                            },
                            "nights": {"type": "integer", "default": 0, "minimum": 0},
                            "rooms": {"type": "integer", "default": 1, "minimum": 1},
                            "lodging_taxes_and_fees": {
                                "type": "number",
                                "default": 0,
                                "minimum": 0,
                            },
                            "daily_food_per_person": {
                                "type": "number",
                                "default": 0,
                                "minimum": 0,
                            },
                            "daily_local_transport_per_person": {
                                "type": "number",
                                "default": 0,
                                "minimum": 0,
                            },
                            "duration_days": {
                                "type": "integer",
                                "default": 0,
                                "minimum": 0,
                            },
                            "party_size": {
                                "type": "integer",
                                "default": 1,
                                "minimum": 1,
                            },
                            "payer_share": {
                                "type": "number",
                                "default": 1,
                                "minimum": 0,
                                "maximum": 1,
                            },
                            "activities": {
                                "type": "number",
                                "default": 0,
                                "minimum": 0,
                            },
                            "pre_trip_costs": {
                                "type": "number",
                                "default": 0,
                                "minimum": 0,
                            },
                            "hidden_costs": {
                                "type": "number",
                                "default": 0,
                                "minimum": 0,
                            },
                            "contingency_pct": {
                                "type": "number",
                                "default": 0,
                                "minimum": 0,
                            },
                            "prepaid_amount": {
                                "type": "number",
                                "default": 0,
                                "minimum": 0,
                            },
                        },
                        "required": ["scenario_name", "currency"],
                        "additionalProperties": False,
                    },
                },
            },
            "required": ["scenarios"],
            "additionalProperties": False,
        },
    ),
    _function_tool(
        name="travel_scenario_compare",
        description=(
            "Compare lean/base/comfort/splurge trip scenarios against recovery and "
            "liquidity thresholds, then recommend the largest scenario inside thresholds."
        ),
        parameters={
            "type": "object",
            "properties": {
                "scenarios": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "name": {"type": "string"},
                            "trip_total": {"type": "number", "minimum": 0},
                            "recovery_months": {"type": "integer", "minimum": 0},
                        },
                        "required": ["name", "trip_total"],
                        "additionalProperties": False,
                    },
                },
                "max_recovery_months": {"type": "integer", "minimum": 0},
                "max_spend_to_liquid_assets_ratio": {
                    "type": "number",
                    "minimum": 0,
                },
                "liquid_assets": {"type": "number", "minimum": 0},
            },
            "required": ["scenarios"],
            "additionalProperties": False,
        },
    ),
    _function_tool(
        name="travel_budget_affordability_table",
        description=(
            "Build a deterministic inline table artifact for travel affordability. "
            "Pass only fixed scenario totals and short per-row verdict text; the backend "
            "fills remaining-to-pay, post-trip assets, spend ratio, recovery months, "
            "and threshold status. The result includes `answer_token`; include that "
            "token exactly once in the final answer where the GenUI table belongs, "
            "and do not recreate the rows as a Markdown table."
        ),
        parameters={
            "type": "object",
            "properties": {
                "currency": {"type": "string", "default": "HKD"},
                "destination": {"type": "string"},
                "liquid_assets": {"type": "number", "minimum": 0},
                "prepaid_amount": {"type": "number", "default": 0, "minimum": 0},
                "monthly_recovery_capacity": {"type": "number", "minimum": 0},
                "max_recovery_months": {"type": "integer", "minimum": 0},
                "max_spend_to_liquid_assets_ratio": {
                    "type": "number",
                    "minimum": 0,
                },
                "scenarios": {
                    "type": "array",
                    "description": (
                        "Exactly four rows: user_budget, minimum, economy, comfortable."
                    ),
                    "items": {
                        "type": "object",
                        "properties": {
                            "scenario_id": {
                                "type": "string",
                                "enum": [
                                    "user_budget",
                                    "minimum",
                                    "economy",
                                    "comfortable",
                                ],
                            },
                            "label": {"type": "string"},
                            "trip_total": {"type": "number", "minimum": 0},
                            "source": {"type": "string"},
                            "verdict": {
                                "type": "string",
                                "description": "Short row verdict only; no long explanation.",
                            },
                        },
                        "required": ["scenario_id", "trip_total"],
                        "additionalProperties": False,
                    },
                },
            },
            "required": ["scenarios", "liquid_assets"],
            "additionalProperties": False,
        },
    ),
    _function_tool(
        name="travel_recovery_plan",
        description=(
            "Calculate post-trip cash buffer recovery months and optional travel debt "
            "payoff months from income, expenses, minimum debt payments, APR, and "
            "available recovery capacity."
        ),
        parameters={
            "type": "object",
            "properties": {
                "currency": {"type": "string", "default": "HKD"},
                "trip_spend": {"type": "number", "minimum": 0},
                "post_trip_liquid_assets": {"type": "number", "minimum": 0},
                "target_cash_buffer": {"type": "number", "minimum": 0},
                "monthly_income": {"type": "number", "minimum": 0},
                "monthly_expense": {"type": "number", "minimum": 0},
                "minimum_debt_payments": {
                    "type": "number",
                    "default": 0,
                    "minimum": 0,
                },
                "travel_debt_principal": {
                    "type": "number",
                    "default": 0,
                    "minimum": 0,
                },
                "travel_debt_apr": {
                    "type": "number",
                    "description": "Annual percentage rate as decimal or percent (0.24 or 24 for 24%).",
                    "minimum": 0,
                },
                "extra_debt_payment_capacity": {"type": "number", "minimum": 0},
            },
            "required": [
                "trip_spend",
                "post_trip_liquid_assets",
                "target_cash_buffer",
                "monthly_income",
                "monthly_expense",
            ],
            "additionalProperties": False,
        },
    ),
]


# ---------------------------------------------------------------------------
# create_all_tools
# ---------------------------------------------------------------------------


def _tool_display_name(name: str) -> str:
    return name.replace("_", " ").title()


def _fact_spec_for_tool(tool_name: str) -> ToolFactSpec:
    config = TOOL_FACT_CONFIGS.get(tool_name)
    if config is None:
        return ToolFactSpec()
    return ToolFactSpec(
        extractors=config.extractors,
        fact_source_override=config.fact_source_override,
        default_summary=config.summary,
    )


_INLINE_ARTIFACT_TOOL_NAMES = frozenset({"travel_budget_affordability_table"})


def _custom_tool_def(
    tool_schema: dict[str, Any],
    *,
    handler: ToolHandler,
    group: str,
) -> ToolDef:
    name = str(tool_schema["name"])
    description = str(tool_schema.get("description") or "")
    return ToolDef(
        name=name,
        input_schema=dict(tool_schema.get("parameters") or {}),
        handler=handler,
        description_builder=description,
        display=ToolDisplaySpec(
            user_facing_name=_tool_display_name(name),
            group=group,
            search_hint=description,
            result_kind="table" if name in _INLINE_ARTIFACT_TOOL_NAMES else "text",
        ),
        facts=_fact_spec_for_tool(name),
        results=(
            ToolResultSpec(never_persist=True)
            if name in _INLINE_ARTIFACT_TOOL_NAMES
            else ToolResultSpec()
        ),
    )


def _bookkeeping_suggest_tool_def(
    tool_schema: dict[str, Any],
    *,
    handler: ToolHandler,
) -> ToolDef:
    def _activity_description(_context: dict[str, Any]) -> str:
        return "Checking recent transaction patterns"

    def _result_summary(context: dict[str, Any]) -> str:
        output = context.get("output")
        if not isinstance(output, dict):
            return "Reviewed recent transaction patterns"
        top_account = output.get("top_account")
        top_category = output.get("top_category")
        match_count = output.get("match_count")
        confidence = str(output.get("confidence") or "").strip().lower()
        match_basis = str(output.get("match_basis") or "").strip().lower()
        if isinstance(top_account, dict) or isinstance(top_category, dict):
            account_name = (
                str(top_account.get("name") or "").strip()
                if isinstance(top_account, dict)
                else ""
            )
            category_label = ""
            if isinstance(top_category, dict):
                category_label = str(
                    top_category.get("path") or top_category.get("name") or ""
                ).strip()
            if match_basis == "amount_only_fallback":
                if account_name:
                    return f"Found same-amount history on {account_name}; category needs confirmation"
                if category_label:
                    return f"Found same-amount {category_label} history; confirm the category"
            if confidence == "high" and account_name:
                return f"Found a strong recent match on {account_name}"
            if confidence == "high" and category_label:
                return f"Found a strong recent {category_label} match"
            if account_name:
                return f"Found a possible recent match on {account_name}"
            if category_label:
                return f"Found a possible recent {category_label} match"
        if isinstance(match_count, int) and match_count > 0:
            return f"Found {match_count} recent transaction matches"
        return "No recent transaction match found"

    name = str(tool_schema["name"])
    description = str(tool_schema.get("description") or "")
    return ToolDef(
        name=name,
        input_schema=dict(tool_schema.get("parameters") or {}),
        handler=handler,
        description_builder=description,
        semantics=ToolSemanticsSpec(
            is_read_only=lambda _request: True,
            is_concurrent_safe=lambda _ctx: True,
        ),
        permissions=ToolPermissionSpec(
            check_permissions=lambda _ctx: PermissionDecision.allow(),
        ),
        results=ToolResultSpec(never_persist=True),
        display=ToolDisplaySpec(
            user_facing_name="Transaction Match",
            group="proposal",
            search_hint=description,
            result_kind="text",
            activity_description=_activity_description,
            tool_use_summary=_activity_description,
            result_summary=_result_summary,
        ),
        facts=_fact_spec_for_tool(name),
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
        return "Double checking question"

    return ToolDef(
        name=name,
        input_schema=dict(tool_schema.get("parameters") or {}),
        handler=handler,
        description_builder=description,
        semantics=ToolSemanticsSpec(
            is_read_only=lambda _request: True,
            is_concurrent_safe=lambda _ctx: True,
            requires_user_interaction=True,
            should_defer=True,
            always_load=True,
        ),
        permissions=ToolPermissionSpec(),
        results=ToolResultSpec(never_persist=True),
        display=ToolDisplaySpec(
            user_facing_name="Clarification",
            group="chat",
            search_hint=description,
            result_kind="text",
            activity_description=_activity_description,
            tool_use_summary=_activity_description,
            result_summary=_result_summary,
            error_summary=_error_summary,
        ),
        facts=_fact_spec_for_tool(name),
    )


def _remember_tool_def(
    *,
    handler: ToolHandler,
) -> ToolDef:
    """Build the ``remember`` ToolDef — kept inline so the description and
    semantics live next to the other custom-tool builders.

    The tool is ``always_load=True`` so the LLM can decide to curate a
    memory in any turn (it does not depend on prior context retrieval),
    and ``is_read_only=False`` because each call writes a new row into
    ``rag_memory_curated``.
    """
    description = render_remember_tool_description()

    def _activity_description(_context: dict[str, Any]) -> str:
        return "Saving a long-term memory"

    def _result_summary(context: dict[str, Any]) -> str:
        output = context.get("output")
        if isinstance(output, dict):
            if output.get("ok") and isinstance(output.get("message"), str):
                return output["message"]
            if not output.get("ok") and isinstance(output.get("message"), str):
                return f"Memory not saved — {output['message']}"
        return "Saved a long-term memory"

    return ToolDef(
        name=REMEMBER_TOOL_NAME,
        input_schema=dict(REMEMBER_TOOL_SCHEMA),
        handler=handler,
        description_builder=description,
        semantics=ToolSemanticsSpec(
            is_read_only=lambda _request: False,
            is_concurrent_safe=lambda _ctx: True,
            requires_user_interaction=False,
            should_defer=False,
            always_load=True,
        ),
        permissions=ToolPermissionSpec(),
        results=ToolResultSpec(
            max_result_chars=2_000,
            persist_above_chars=None,
            never_persist=False,
        ),
        display=ToolDisplaySpec(
            user_facing_name="Remember",
            group="memory",
            search_hint=description[:240],
            result_kind="text",
            activity_description=_activity_description,
            tool_use_summary=_activity_description,
            result_summary=_result_summary,
        ),
        facts=_fact_spec_for_tool(REMEMBER_TOOL_NAME),
    )


def _proposal_tool_def(
    tool_schema: dict[str, Any],
    *,
    handler: ToolHandler,
) -> ToolDef:
    name = str(tool_schema["name"])
    description = str(tool_schema.get("description") or "")
    return ToolDef(
        name=name,
        input_schema=dict(tool_schema.get("parameters") or {}),
        handler=handler,
        description_builder=description,
        semantics=ToolSemanticsSpec(
            is_read_only=lambda _request: False,
            requires_user_interaction=False,
            is_concurrent_safe=lambda _ctx: False,
        ),
        permissions=ToolPermissionSpec(check_permissions=lambda _ctx: "allow"),
        display=ToolDisplaySpec(
            user_facing_name=_tool_display_name(name),
            group="proposal",
            search_hint=description,
            result_kind="approval",
        ),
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
                    "description": "Search deferred tools by capability, name, or description.",
                },
                "select_names": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": (
                        "Optional tool names or aliases to mark as discovered and load "
                        "for later tool turns."
                    ),
                },
                "limit": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 10,
                    "default": 5,
                    "description": "Maximum number of deferred tool matches to return.",
                },
            },
            "required": ["query"],
            "additionalProperties": False,
        },
        handler=handler,
        description_builder=(
            "Search the deferred tool catalog and optionally discover selected tools."
        ),
        semantics=ToolSemanticsSpec(always_load=True),
        results=ToolResultSpec(
            persist_above_chars=None,
            never_persist=True,
        ),
        display=ToolDisplaySpec(
            user_facing_name="Tool Search",
            group="runtime",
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
                    "description": "Reference id from a prior tool_result_reference payload.",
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
                        "inside the full payload."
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
            result_kind="artifact_ref",
        ),
    )


def _native_tool_defs() -> tuple[ToolDef, ...]:
    return (
        ToolDef(
            name="web_search",
            input_schema={},
            handler=NativeToolAdapter(name="web_search"),
            description_builder="Search the web for up-to-date information.",
            semantics=ToolSemanticsSpec(is_open_world=lambda _request: True),
            display=ToolDisplaySpec(
                user_facing_name="Web Search",
                group="native",
                collapse_kind="search",
            ),
        ),
        ToolDef(
            name="x_search",
            input_schema={},
            handler=NativeToolAdapter(name="x_search"),
            description_builder="Search X for live or recent content.",
            semantics=ToolSemanticsSpec(is_open_world=lambda _request: True),
            display=ToolDisplaySpec(
                user_facing_name="X Search",
                group="native",
                collapse_kind="search",
            ),
        ),
        ToolDef(
            name="code_interpreter",
            input_schema={},
            handler=NativeToolAdapter(name="code_interpreter"),
            description_builder="Run sandboxed code for analysis tasks.",
            semantics=ToolSemanticsSpec(is_read_only=lambda _request: False),
            display=ToolDisplaySpec(
                user_facing_name="Code Interpreter",
                group="native",
            ),
        ),
    )


def create_tool_registry(
    quant_agent: QuantAgent,
    scout_agent: ScoutAgent,
    proposal_service: Any | None = None,
    *,
    include_runtime_skill_tool: bool = True,
    curated: CuratedMemoryService | None = None,
) -> ToolRegistry:
    resolved_proposal_service = proposal_service or create_default_proposal_service()

    # -- Quant handlers -------------------------------------------------------

    async def quant_deep_scan(arguments: dict[str, Any]) -> dict[str, Any]:
        if "cash_flow_months" in arguments:
            arguments["cash_flow_months"] = int(arguments["cash_flow_months"])
        result = await quant_deep_scan_impl(agent=quant_agent, **arguments)
        return _attach_facts("quant_deep_scan", result)

    async def quant_get_balance(arguments: dict[str, Any]) -> dict[str, Any]:
        result = await quant_get_balance_impl(agent=quant_agent, **arguments)
        return _attach_facts("quant_get_balance", result)

    async def quant_get_expenses(arguments: dict[str, Any]) -> dict[str, Any]:
        result = await quant_get_expenses_impl(agent=quant_agent, **arguments)
        return _attach_facts("quant_get_expenses", result)

    async def quant_get_income(arguments: dict[str, Any]) -> dict[str, Any]:
        result = await quant_get_income_impl(agent=quant_agent, **arguments)
        return _attach_facts("quant_get_income", result)

    async def quant_get_cashflow(arguments: dict[str, Any]) -> dict[str, Any]:
        result = await quant_get_cashflow_impl(agent=quant_agent, **arguments)
        return _attach_facts("quant_get_cashflow", result)

    async def quant_get_budget_diagnostics(
        arguments: dict[str, Any],
    ) -> dict[str, Any]:
        result = await quant_get_budget_diagnostics_impl(
            agent=quant_agent,
            **arguments,
        )
        return _attach_facts("quant_get_budget_diagnostics", result)

    async def quant_simulate_spending(arguments: dict[str, Any]) -> dict[str, Any]:
        result = await quant_simulate_spending_impl(agent=quant_agent, **arguments)
        return _attach_facts("quant_simulate_spending", result)

    async def quant_analyze_drawdown(arguments: dict[str, Any]) -> dict[str, Any]:
        result = await quant_analyze_drawdown_impl(agent=quant_agent, **arguments)
        if not isinstance(result, dict):
            result = {"result": result}
        return _attach_facts("quant_analyze_drawdown", result)

    async def quant_get_accounts(_arguments: dict[str, Any]) -> dict[str, Any]:
        result = await quant_get_accounts_impl(agent=quant_agent)
        return _attach_facts("quant_get_accounts", result)

    async def quant_account_snapshot(arguments: dict[str, Any]) -> dict[str, Any]:
        result = await quant_account_snapshot_impl(agent=quant_agent, **arguments)
        return _attach_facts("quant_account_snapshot", result)

    async def quant_eval_formula(arguments: dict[str, Any]) -> dict[str, Any]:
        result = await quant_eval_formula_impl(agent=quant_agent, **arguments)
        return _attach_facts("quant_eval_formula", result)

    # -- Cashflow handlers ----------------------------------------------------

    async def cashflow_project_runway(arguments: dict[str, Any]) -> dict[str, Any]:
        result = await cashflow_project_runway_impl(agent=quant_agent, **arguments)
        if not isinstance(result, dict):
            result = {"result": result}
        return _attach_facts("cashflow_project_runway", result)

    async def cashflow_simulate_life_event(arguments: dict[str, Any]) -> dict[str, Any]:
        result = await cashflow_simulate_life_event_impl(agent=quant_agent, **arguments)
        if not isinstance(result, dict):
            result = {"result": result}
        return _attach_facts("cashflow_simulate_life_event", result)

    async def cashflow_bankruptcy_prob(arguments: dict[str, Any]) -> dict[str, Any]:
        result = await cashflow_bankruptcy_prob_impl(agent=quant_agent, **arguments)
        if not isinstance(result, dict):
            result = {"result": result}
        return _attach_facts("cashflow_bankruptcy_prob", result)

    # -- Risk handlers --------------------------------------------------------

    async def risk_portfolio_analysis(arguments: dict[str, Any]) -> dict[str, Any]:
        result = await risk_portfolio_analysis_impl(agent=quant_agent, **arguments)
        if not isinstance(result, dict):
            result = {"result": result}
        return _attach_facts("risk_portfolio_analysis", result)

    async def risk_optimize_allocation(arguments: dict[str, Any]) -> dict[str, Any]:
        result = await risk_optimize_allocation_impl(agent=quant_agent, **arguments)
        if not isinstance(result, dict):
            result = {"result": result}
        return _attach_facts("risk_optimize_allocation", result)

    async def risk_stress_test(arguments: dict[str, Any]) -> dict[str, Any]:
        result = await risk_stress_test_impl(agent=quant_agent, **arguments)
        if not isinstance(result, dict):
            result = {"result": result}
        return _attach_facts("risk_stress_test", result)

    async def risk_analyze_drawdown(arguments: dict[str, Any]) -> dict[str, Any]:
        result = await risk_analyze_drawdown_impl(agent=quant_agent, **arguments)
        if not isinstance(result, dict):
            result = {"result": result}
        return _attach_facts("risk_analyze_drawdown", result)

    # -- Valuation handlers ---------------------------------------------------

    async def valuation_debt_score(arguments: dict[str, Any]) -> dict[str, Any]:
        result = await valuation_debt_score_impl(agent=quant_agent, **arguments)
        if not isinstance(result, dict):
            result = {"result": result}
        return _attach_facts("valuation_debt_score", result)

    async def valuation_prepay_vs_invest(arguments: dict[str, Any]) -> dict[str, Any]:
        result = await valuation_prepay_vs_invest_impl(agent=quant_agent, **arguments)
        if not isinstance(result, dict):
            result = {"result": result}
        return _attach_facts("valuation_prepay_vs_invest", result)

    # -- Market handlers ------------------------------------------------------

    async def market_snapshot(arguments: dict[str, Any]) -> dict[str, Any]:
        result = await scout_market_snapshot_impl(agent=scout_agent, **arguments)
        if not isinstance(result, dict):
            result = {"market_data": result}
        return _attach_facts("market_snapshot", result)

    async def market_fx_rates(arguments: dict[str, Any]) -> dict[str, Any]:
        result = await market_fx_rates_impl(agent=quant_agent, **arguments)
        return _attach_facts("market_fx_rates", result)

    async def market_macro_indicators(_arguments: dict[str, Any]) -> dict[str, Any]:
        result = await market_macro_indicators_impl(agent=quant_agent)
        if not isinstance(result, dict):
            result = {"result": result}
        return _attach_facts("market_macro_indicators", result)

    async def market_historical_returns(arguments: dict[str, Any]) -> dict[str, Any]:
        result = await market_historical_returns_impl(agent=quant_agent, **arguments)
        if not isinstance(result, dict):
            result = {"data": result}
        return _attach_facts("market_historical_returns", result)

    # -- Scoring handlers -----------------------------------------------------

    async def scoring_anomaly_detection(arguments: dict[str, Any]) -> dict[str, Any]:
        result = await scoring_anomaly_detection_impl(agent=quant_agent, **arguments)
        if not isinstance(result, dict):
            result = {"anomalies": result}
        return _attach_facts("scoring_anomaly_detection", result)

    async def scoring_burn_stats(arguments: dict[str, Any]) -> dict[str, Any]:
        result = await scoring_burn_stats_impl(agent=quant_agent, **arguments)
        if not isinstance(result, dict):
            result = {"result": result}
        return _attach_facts("scoring_burn_stats", result)

    # -- Travel handlers ------------------------------------------------------

    async def travel_destination_cost_search(
        arguments: dict[str, Any],
    ) -> dict[str, Any]:
        result = await travel_destination_cost_search_impl(
            scout_agent=scout_agent,
            **arguments,
        )
        return _attach_facts("travel_destination_cost_search", result)

    async def travel_budget_builder(arguments: dict[str, Any]) -> dict[str, Any]:
        result = await travel_budget_builder_impl(**arguments)
        return _attach_facts("travel_budget_builder", result)

    async def travel_scenario_compare(arguments: dict[str, Any]) -> dict[str, Any]:
        result = await travel_scenario_compare_impl(**arguments)
        return _attach_facts("travel_scenario_compare", result)

    async def travel_budget_affordability_table(
        arguments: dict[str, Any],
    ) -> dict[str, Any]:
        result = await travel_budget_affordability_table_impl(**arguments)
        return _attach_facts("travel_budget_affordability_table", result)

    async def travel_recovery_plan(arguments: dict[str, Any]) -> dict[str, Any]:
        result = await travel_recovery_plan_impl(**arguments)
        return _attach_facts("travel_recovery_plan", result)

    # -- Assemble registry ----------------------------------------------------

    proposal_tools, proposal_handlers = create_ledger_proposal_tools(
        resolved_proposal_service
    )

    custom_tool_handlers: dict[str, ToolHandler] = {
        "tool_result_fetch": _tool_result_fetch_unavailable,
        "quant_deep_scan": quant_deep_scan,
        "quant_get_balance": quant_get_balance,
        "quant_get_expenses": quant_get_expenses,
        "quant_get_income": quant_get_income,
        "quant_get_cashflow": quant_get_cashflow,
        "quant_get_budget_diagnostics": quant_get_budget_diagnostics,
        "quant_simulate_spending": quant_simulate_spending,
        "quant_analyze_drawdown": quant_analyze_drawdown,
        "quant_get_accounts": quant_get_accounts,
        "quant_account_snapshot": quant_account_snapshot,
        "quant_eval_formula": quant_eval_formula,
        "cashflow_project_runway": cashflow_project_runway,
        "cashflow_simulate_life_event": cashflow_simulate_life_event,
        "cashflow_bankruptcy_prob": cashflow_bankruptcy_prob,
        "risk_portfolio_analysis": risk_portfolio_analysis,
        "risk_optimize_allocation": risk_optimize_allocation,
        "risk_stress_test": risk_stress_test,
        "risk_analyze_drawdown": risk_analyze_drawdown,
        "valuation_debt_score": valuation_debt_score,
        "valuation_prepay_vs_invest": valuation_prepay_vs_invest,
        "market_snapshot": market_snapshot,
        "market_fx_rates": market_fx_rates,
        "market_macro_indicators": market_macro_indicators,
        "market_historical_returns": market_historical_returns,
        "scoring_anomaly_detection": scoring_anomaly_detection,
        "scoring_burn_stats": scoring_burn_stats,
        "travel_destination_cost_search": travel_destination_cost_search,
        "travel_budget_builder": travel_budget_builder,
        "travel_scenario_compare": travel_scenario_compare,
        "travel_budget_affordability_table": travel_budget_affordability_table,
        "travel_recovery_plan": travel_recovery_plan,
        ASK_USER_QUESTION_TOOL_NAME: ask_user_question_handler,
        **proposal_handlers,
    }

    custom_tool_groups = (
        ("quant", _QUANT_TOOLS),
        ("cashflow", _CASHFLOW_TOOLS),
        ("risk", _RISK_TOOLS),
        ("valuation", _VALUATION_TOOLS),
        ("market", _MARKET_TOOLS),
        ("scoring", _SCORING_TOOLS),
        ("travel", _TRAVEL_TOOLS),
    )

    tool_defs: list[ToolDef] = [*_native_tool_defs(), _tool_result_fetch_def()]
    if include_runtime_skill_tool:

        async def skill_tool(arguments: dict[str, Any]) -> dict[str, Any]:
            result = await skill_tool_handler(arguments)
            return _attach_facts(SKILL_TOOL_NAME, result)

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
                    collapse_kind="read",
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
        else:
            tool_defs.append(
                _proposal_tool_def(
                    tool_schema,
                    handler=proposal_handlers[name],
                )
            )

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
    tool_defs = list(apply_deferred_tool_semantics(tool_defs))
    base_registry = ToolRegistry(tool_defs=tuple(tool_defs))
    tool_search_handler = build_tool_search_handler(base_registry)
    return ToolRegistry(
        tool_defs=(*tool_defs, _tool_search_def(handler=tool_search_handler))
    )


def create_request_tool_pool(
    quant_agent: QuantAgent,
    scout_agent: ScoutAgent,
    proposal_service: Any | None = None,
    request_ctx: ToolPoolRequest | None = None,
    *,
    include_runtime_skill_tool: bool = True,
) -> RequestScopedToolPool:
    registry = create_tool_registry(
        quant_agent=quant_agent,
        scout_agent=scout_agent,
        proposal_service=proposal_service,
        include_runtime_skill_tool=include_runtime_skill_tool,
    )
    return assemble_tool_pool(registry, request_ctx)


def create_all_tools(
    quant_agent: QuantAgent,
    scout_agent: ScoutAgent,
    proposal_service: Any | None = None,
    request_ctx: ToolPoolRequest | None = None,
    *,
    include_runtime_skill_tool: bool = True,
) -> ResponseToolRegistry:
    registry = create_tool_registry(
        quant_agent=quant_agent,
        scout_agent=scout_agent,
        proposal_service=proposal_service,
        include_runtime_skill_tool=include_runtime_skill_tool,
    )
    tool_pool = assemble_tool_pool(registry, request_ctx)
    return ResponseToolRegistry(
        tools=list(tool_pool.rendered_tools),
        custom_tool_handlers=_all_custom_tool_handlers(registry),
        tool_defs=registry.tool_defs,
        request_ctx=tool_pool.request,
    )
