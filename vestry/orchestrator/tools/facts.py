"""Per-tool fact configuration and extraction.

Single source of truth for ``TOOL_FACT_CONFIGS`` / ``_attach_facts`` (re-exported
by ``tools/__init__`` for ``ot._attach_facts`` / ``ot.TOOL_FACT_CONFIGS`` access).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal

from vestry.agents.ledger.facts import (
    extract_accounts_read_facts,
    extract_card_statement_read_facts,
    extract_recent_spending_read_facts,
    extract_subscriptions_read_facts,
    extract_upcoming_payments_read_facts,
)
from vestry.agents.quant.engine_facts import (
    extract_account_snapshot_facts,
    extract_allocation_facts,
    extract_anomaly_facts,
    extract_balance_facts,
    extract_bankruptcy_prob_facts,
    extract_burn_stats_facts,
    extract_debt_score_facts,
    extract_deep_scan_balance_facts,
    extract_drawdown_facts,
    extract_formula_facts,
    extract_fx_rate_facts,
    extract_historical_return_facts,
    extract_life_event_facts,
    extract_macro_facts,
    extract_market_facts,
    extract_market_history_facts,
    extract_no_facts,
    extract_portfolio_risk_facts,
    extract_prepay_vs_invest_facts,
    extract_runway_projection_facts,
    extract_stress_test_facts,
)
from vestry.agents.quant.facts import extract_quant_facts
from vestry.agents.scout.facts import extract_scout_facts
from vestry.agents.travel.facts import extract_travel_facts
from vestry.orchestrator.ask_user_question import ASK_USER_QUESTION_TOOL_NAME
from vestry.orchestrator.tool_contract import ToolFactSpec
from vestry.runtime.skills.constants import SKILL_TOOL_NAME

FactExtractor = Callable[[dict[str, Any]], list[dict[str, Any]]]
FactSource = Literal["quant", "calc", "scout"]


@dataclass(frozen=True, slots=True)
class ToolFactConfig:
    extractors: tuple[FactExtractor, ...]
    summary: str = ""
    fact_source_override: FactSource | None = None


TOOL_FACT_CONFIGS: dict[str, ToolFactConfig] = {
    "quant_deep_scan": ToolFactConfig(
        extractors=(extract_quant_facts, extract_deep_scan_balance_facts),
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
    "quant_get_goals": ToolFactConfig(
        extractors=(extract_no_facts,),
        summary="Listing goals",
    ),
    "ledger_recent_spending_read": ToolFactConfig(
        extractors=(extract_recent_spending_read_facts,),
        summary="Recent spending",
    ),
    "ledger_accounts_read": ToolFactConfig(
        extractors=(extract_accounts_read_facts,),
        summary="Ledger accounts",
    ),
    "ledger_subscriptions_read": ToolFactConfig(
        extractors=(extract_subscriptions_read_facts,),
        summary="Ledger subscriptions",
    ),
    "ledger_card_statement_read": ToolFactConfig(
        extractors=(extract_card_statement_read_facts,),
        summary="Card statement preview",
    ),
    "ledger_upcoming_payments_read": ToolFactConfig(
        extractors=(extract_upcoming_payments_read_facts,),
        summary="Upcoming payments",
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
    "market_quote_history": ToolFactConfig(
        extractors=(extract_market_facts, extract_market_history_facts),
        summary="Market quote and history",
        fact_source_override="scout",
    ),
    "market_historical_returns": ToolFactConfig(
        extractors=(extract_historical_return_facts,),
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
