"""Per-tool evidence configuration and extraction.

Single source of truth for ``TOOL_EVIDENCE_CONFIGS`` / ``_attach_evidence`` (re-exported
by ``tools/__init__`` for ``ot._attach_evidence`` / ``ot.TOOL_EVIDENCE_CONFIGS`` access).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from vestry.agents.ledger.evidence import (
    extract_accounts_read_evidence,
    extract_budget_plan_evidence,
    extract_card_statement_read_evidence,
    extract_recent_spending_read_evidence,
    extract_subscriptions_read_evidence,
    extract_upcoming_payments_read_evidence,
)
from vestry.agents.quant.engine_evidence import (
    extract_account_snapshot_evidence,
    extract_allocation_evidence,
    extract_anomaly_evidence,
    extract_balance_evidence,
    extract_bankruptcy_prob_evidence,
    extract_burn_stats_evidence,
    extract_debt_score_evidence,
    extract_deep_scan_balance_evidence,
    extract_drawdown_evidence,
    extract_formula_evidence,
    extract_fx_rate_evidence,
    extract_historical_return_evidence,
    extract_life_event_evidence,
    extract_macro_evidence,
    extract_market_evidence,
    extract_market_history_evidence,
    extract_no_evidence,
    extract_portfolio_risk_evidence,
    extract_prepay_vs_invest_evidence,
    extract_runway_projection_evidence,
    extract_stress_test_evidence,
)
from vestry.agents.quant.evidence import extract_quant_evidence
from vestry.agents.scout.evidence import extract_scout_evidence
from vestry.agents.travel.evidence import extract_travel_evidence
from vestry.attribution.source_locator import resolve_source_locator
from vestry.attribution.tool_evidence import (
    EvidenceObservation,
    observations_to_evidence,
    source_revision_for_tool_result,
    tool_result_payload_hash,
)
from vestry.logging import get_logger
from vestry.orchestrator.ask_user_question import ASK_USER_QUESTION_TOOL_NAME
from vestry.orchestrator.tool_contract import EvidenceSource, ToolEvidenceSpec
from vestry.runtime.skills.constants import SKILL_TOOL_NAME

EvidenceExtractor = Callable[[dict[str, Any]], list[EvidenceObservation]]
logger = get_logger(__name__)


@dataclass(frozen=True, slots=True)
class ToolEvidenceConfig:
    extractors: tuple[EvidenceExtractor, ...]
    summary: str = ""
    source_override: EvidenceSource | None = None


TOOL_EVIDENCE_CONFIGS: dict[str, ToolEvidenceConfig] = {
    "quant_deep_scan": ToolEvidenceConfig(
        extractors=(extract_quant_evidence, extract_deep_scan_balance_evidence),
        summary="Analyzing financials",
    ),
    "quant_get_balance": ToolEvidenceConfig(
        extractors=(extract_balance_evidence,),
        summary="Checking balance",
        source_override="quant",
    ),
    "quant_get_expenses": ToolEvidenceConfig(
        extractors=(extract_quant_evidence,),
        summary="Expense breakdown",
    ),
    "quant_get_income": ToolEvidenceConfig(
        extractors=(extract_quant_evidence,),
        summary="Income breakdown",
    ),
    "quant_get_cashflow": ToolEvidenceConfig(
        extractors=(extract_quant_evidence,),
        summary="Cash flow analysis",
    ),
    "quant_get_budget_diagnostics": ToolEvidenceConfig(
        extractors=(extract_quant_evidence,),
        summary="Budget diagnostics",
    ),
    "quant_simulate_spending": ToolEvidenceConfig(
        extractors=(extract_quant_evidence,),
        summary="Spending simulation",
    ),
    "quant_analyze_drawdown": ToolEvidenceConfig(
        extractors=(extract_drawdown_evidence,),
        summary="Drawdown analysis",
        source_override="calc",
    ),
    "quant_get_accounts": ToolEvidenceConfig(
        extractors=(extract_no_evidence,),
        summary="Account schema",
    ),
    "quant_account_snapshot": ToolEvidenceConfig(
        extractors=(extract_account_snapshot_evidence,),
        summary="Account snapshot",
        source_override="quant",
    ),
    "quant_get_goals": ToolEvidenceConfig(
        extractors=(extract_no_evidence,),
        summary="Listing goals",
    ),
    "ledger_recent_spending_read": ToolEvidenceConfig(
        extractors=(extract_recent_spending_read_evidence,),
        summary="Recent spending",
    ),
    "ledger_accounts_read": ToolEvidenceConfig(
        extractors=(extract_accounts_read_evidence,),
        summary="Ledger accounts",
    ),
    "ledger_subscriptions_read": ToolEvidenceConfig(
        extractors=(extract_subscriptions_read_evidence,),
        summary="Ledger subscriptions",
    ),
    "ledger_card_statement_read": ToolEvidenceConfig(
        extractors=(extract_card_statement_read_evidence,),
        summary="Card statement preview",
    ),
    "ledger_upcoming_payments_read": ToolEvidenceConfig(
        extractors=(extract_upcoming_payments_read_evidence,),
        summary="Upcoming payments",
    ),
    "budget_get_plan": ToolEvidenceConfig(
        extractors=(extract_budget_plan_evidence,),
        summary="Budget plan",
    ),
    "quant_eval_formula": ToolEvidenceConfig(
        extractors=(extract_formula_evidence,),
        summary="Formula evaluation",
    ),
    "market_snapshot": ToolEvidenceConfig(
        extractors=(extract_market_evidence, extract_scout_evidence),
        summary="Live market snapshot",
        source_override="scout",
    ),
    "market_fx_rates": ToolEvidenceConfig(
        extractors=(extract_fx_rate_evidence,),
        summary="FX rates",
        source_override="scout",
    ),
    "market_macro_indicators": ToolEvidenceConfig(
        extractors=(extract_macro_evidence,),
        summary="Macro indicators",
        source_override="scout",
    ),
    "market_quote_history": ToolEvidenceConfig(
        extractors=(extract_market_evidence, extract_market_history_evidence),
        summary="Market quote and history",
        source_override="scout",
    ),
    "market_historical_returns": ToolEvidenceConfig(
        extractors=(extract_historical_return_evidence,),
        summary="Historical return data",
        source_override="scout",
    ),
    "cashflow_project_runway": ToolEvidenceConfig(
        extractors=(extract_runway_projection_evidence,),
        summary="Runway projection",
        source_override="calc",
    ),
    "cashflow_simulate_life_event": ToolEvidenceConfig(
        extractors=(extract_life_event_evidence,),
        summary="Life event simulation",
        source_override="calc",
    ),
    "cashflow_bankruptcy_prob": ToolEvidenceConfig(
        extractors=(extract_bankruptcy_prob_evidence,),
        summary="Bankruptcy Monte Carlo",
        source_override="calc",
    ),
    "risk_portfolio_analysis": ToolEvidenceConfig(
        extractors=(extract_portfolio_risk_evidence,),
        summary="Portfolio risk metrics",
        source_override="calc",
    ),
    "risk_optimize_allocation": ToolEvidenceConfig(
        extractors=(extract_allocation_evidence,),
        summary="Allocation optimization",
        source_override="calc",
    ),
    "risk_stress_test": ToolEvidenceConfig(
        extractors=(extract_stress_test_evidence,),
        summary="Stress test",
        source_override="calc",
    ),
    "risk_analyze_drawdown": ToolEvidenceConfig(
        extractors=(extract_drawdown_evidence,),
        summary="Portfolio drawdown analysis",
        source_override="calc",
    ),
    "valuation_debt_score": ToolEvidenceConfig(
        extractors=(extract_debt_score_evidence,),
        summary="Debt quality score",
        source_override="calc",
    ),
    "valuation_prepay_vs_invest": ToolEvidenceConfig(
        extractors=(extract_prepay_vs_invest_evidence,),
        summary="Prepay vs invest comparison",
        source_override="calc",
    ),
    "scoring_anomaly_detection": ToolEvidenceConfig(
        extractors=(extract_anomaly_evidence,),
        summary="Anomaly detection",
        source_override="calc",
    ),
    "scoring_burn_stats": ToolEvidenceConfig(
        extractors=(extract_burn_stats_evidence,),
        summary="Burn rate statistics",
        source_override="quant",
    ),
    "travel_destination_cost_search": ToolEvidenceConfig(
        extractors=(extract_travel_evidence,),
        summary="Researching destination costs",
        source_override="scout",
    ),
    "travel_budget_builder": ToolEvidenceConfig(
        extractors=(extract_travel_evidence,),
        summary="Building travel budget",
        source_override="calc",
    ),
    "travel_scenario_compare": ToolEvidenceConfig(
        extractors=(extract_travel_evidence,),
        summary="Comparing travel scenarios",
        source_override="calc",
    ),
    "travel_budget_affordability_table": ToolEvidenceConfig(
        extractors=(extract_travel_evidence,),
        summary="Building travel affordability table",
        source_override="calc",
    ),
    "travel_recovery_plan": ToolEvidenceConfig(
        extractors=(extract_travel_evidence,),
        summary="Calculating travel recovery plan",
        source_override="calc",
    ),
    "tool_result_fetch": ToolEvidenceConfig(
        extractors=(extract_no_evidence,),
        summary="Fetch persisted tool result",
    ),
    "tool_search": ToolEvidenceConfig(
        extractors=(extract_no_evidence,),
        summary="Tool search",
    ),
    ASK_USER_QUESTION_TOOL_NAME: ToolEvidenceConfig(
        extractors=(extract_no_evidence,),
        summary="Ask user question",
    ),
    SKILL_TOOL_NAME: ToolEvidenceConfig(
        extractors=(extract_no_evidence,),
        summary="Learning skill",
    ),
}


def _attach_evidence(
    tool_name: str,
    payload: dict[str, Any],
) -> dict[str, Any]:
    """Extract strict evidence drafts from a tool's structured result."""
    config = TOOL_EVIDENCE_CONFIGS.get(tool_name)
    enriched = dict(payload)
    if config:
        observations: list[EvidenceObservation] = []
        for extractor in config.extractors:
            observations.extend(extractor(enriched))
        verifiable_observations: list[EvidenceObservation] = []
        for observation in observations:
            if observation.numeric_value is None or observation.derivation is not None:
                verifiable_observations.append(observation)
                continue
            try:
                resolve_source_locator(payload, observation.locator)
            except (IndexError, KeyError, TypeError):
                logger.warning(
                    "tool_evidence_unverifiable_observation_dropped",
                    tool_name=tool_name,
                    label=observation.label,
                    locator=observation.locator,
                )
                continue
            verifiable_observations.append(observation)
        observations = verifiable_observations
        if observations:
            source_revision = source_revision_for_tool_result(
                tool_name=tool_name,
                payload=payload,
            )
            source_content_hash = tool_result_payload_hash(
                tool_name=tool_name,
                payload=payload,
            )
            extracted_drafts = observations_to_evidence(
                observations,
                source_revision=source_revision,
                source_override=config.source_override,
            )
            drafts = tuple(
                draft.model_copy(
                    update={
                        "metadata": {
                            **draft.metadata,
                            "source_content_hash": source_content_hash,
                            "source_canonicalization_version": (
                                "tool-result-json-v1"
                            ),
                        }
                    }
                )
                for draft in extracted_drafts
            )
            enriched["evidence"] = [draft.model_dump(mode="json") for draft in drafts]
        if config.summary and not enriched.get("summary"):
            enriched["summary"] = config.summary
    enriched.setdefault("tool_name", tool_name)
    return enriched


# ---------------------------------------------------------------------------
# Tool definitions (JSON Schema for Responses API)
# ---------------------------------------------------------------------------


def _tool_display_name(name: str) -> str:
    return name.replace("_", " ").title()


def _evidence_spec_for_tool(tool_name: str) -> ToolEvidenceSpec:
    config = TOOL_EVIDENCE_CONFIGS.get(tool_name)
    if config is None:
        return ToolEvidenceSpec()
    return ToolEvidenceSpec(
        extractors=config.extractors,
        source_override=config.source_override,
        default_summary=config.summary,
    )
