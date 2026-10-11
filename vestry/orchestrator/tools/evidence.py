"""Single source of truth for ToolDef evidence specifications.

Live handlers return normalized domain payloads. Runtime attaches evidence
exactly once from these specs. ``_attach_evidence`` is the direct materializer
used by extractor-level tests and offline verification, not a handler path.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from vestry.agents.ledger.evidence import (
    extract_account_snapshot_evidence,
    extract_accounts_read_evidence,
    extract_bookkeeping_defaults_evidence,
    extract_budget_history_evidence,
    extract_budget_plan_definition_evidence,
    extract_budget_plan_evidence,
    extract_card_statement_read_evidence,
    extract_categories_read_evidence,
    extract_credit_card_payment_options_evidence,
    extract_credit_card_proposal_evidence,
    extract_installments_read_evidence,
    extract_merchant_spending_summary_evidence,
    extract_subscriptions_read_evidence,
    extract_transactions_query_evidence,
    extract_upcoming_payments_read_evidence,
)
from vestry.agents.quant.balance_evidence import (
    extract_balance_evidence,
)
from vestry.agents.quant.evidence import extract_goal_evidence, extract_quant_evidence
from vestry.market.evidence import (
    extract_fx_rate_evidence,
    extract_macro_evidence,
    extract_market_evidence,
    extract_market_history_evidence,
)
from vestry.orchestrator.ask_user_question import ASK_USER_QUESTION_TOOL_NAME
from vestry.orchestrator.tool_contract import (
    EvidenceEmptyResultPredicate,
    EvidenceExtractor,
    EvidenceSource,
    ToolEvidenceSpec,
    ToolOutputContractError,
)
from vestry.orchestrator.tool_evidence_runtime import attach_tool_evidence
from vestry.runtime.skills.constants import SKILL_TOOL_NAME


@dataclass(frozen=True, slots=True)
class ToolEvidenceConfig:
    extractors: tuple[EvidenceExtractor, ...]
    summary: str = ""
    source_override: EvidenceSource | None = None
    fail_on_unresolved_locator: bool = True
    requires_evidence: bool = True
    is_empty_result: EvidenceEmptyResultPredicate | None = None


TOOL_EVIDENCE_CONFIGS: dict[str, ToolEvidenceConfig] = {
    "propose_credit_card_statement_control": ToolEvidenceConfig(
        extractors=(extract_credit_card_proposal_evidence,),
        summary="Statement control proposal and current ledger facts; awaiting approval",
    ),
    "propose_credit_card_payment": ToolEvidenceConfig(
        extractors=(extract_credit_card_proposal_evidence,),
        summary="Prepared statement-payment proposal; awaiting approval",
    ),
    "bookkeeping_suggest_defaults": ToolEvidenceConfig(
        extractors=(extract_bookkeeping_defaults_evidence,),
        summary="Checking recent transaction patterns",
        fail_on_unresolved_locator=True,
    ),
    "quant_deep_scan": ToolEvidenceConfig(
        extractors=(extract_quant_evidence,),
        summary="Analyzing financials",
        fail_on_unresolved_locator=True,
    ),
    "quant_get_balance": ToolEvidenceConfig(
        extractors=(extract_balance_evidence,),
        summary="Checking balance",
        source_override="quant",
        fail_on_unresolved_locator=True,
    ),
    "quant_get_expenses": ToolEvidenceConfig(
        extractors=(extract_quant_evidence,),
        summary="Expense breakdown",
        fail_on_unresolved_locator=True,
    ),
    "quant_get_income": ToolEvidenceConfig(
        extractors=(extract_quant_evidence,),
        summary="Income breakdown",
        fail_on_unresolved_locator=True,
    ),
    "quant_get_cashflow": ToolEvidenceConfig(
        extractors=(extract_quant_evidence,),
        summary="Cash flow analysis",
        fail_on_unresolved_locator=True,
    ),
    "budget_history_read": ToolEvidenceConfig(
        extractors=(extract_budget_history_evidence,),
        summary="Budget history",
        source_override="ledger",
        fail_on_unresolved_locator=True,
    ),
    "quant_account_snapshot": ToolEvidenceConfig(
        extractors=(extract_account_snapshot_evidence,),
        summary="Account snapshot",
        source_override="quant",
        fail_on_unresolved_locator=True,
    ),
    "goal_portfolio_read": ToolEvidenceConfig(
        extractors=(extract_goal_evidence,),
        summary="Reading Goal portfolio",
        fail_on_unresolved_locator=True,
    ),
    "goal_definition_read": ToolEvidenceConfig(
        extractors=(extract_goal_evidence,),
        summary="Reading Goal definition",
        fail_on_unresolved_locator=True,
    ),
    "goal_factor_catalog_read": ToolEvidenceConfig(
        extractors=(),
        summary="Reading Goal factor catalog",
        requires_evidence=False,
    ),
    "goal_health_series_read": ToolEvidenceConfig(
        extractors=(extract_goal_evidence,),
        summary="Reading Goal health history",
        fail_on_unresolved_locator=True,
    ),
    "ledger_transactions_query": ToolEvidenceConfig(
        extractors=(extract_transactions_query_evidence,),
        summary="Querying ledger transactions",
        fail_on_unresolved_locator=True,
    ),
    "ledger_categories_read": ToolEvidenceConfig(
        extractors=(extract_categories_read_evidence,),
        summary="Ledger categories",
        fail_on_unresolved_locator=True,
    ),
    "ledger_accounts_read": ToolEvidenceConfig(
        extractors=(extract_accounts_read_evidence,),
        summary="Ledger accounts",
        fail_on_unresolved_locator=True,
    ),
    "ledger_merchant_spending_summary": ToolEvidenceConfig(
        extractors=(extract_merchant_spending_summary_evidence,),
        summary="Merchant spending",
        fail_on_unresolved_locator=True,
    ),
    "ledger_subscriptions_read": ToolEvidenceConfig(
        extractors=(extract_subscriptions_read_evidence,),
        summary="Ledger subscriptions",
        fail_on_unresolved_locator=True,
    ),
    "ledger_installments_read": ToolEvidenceConfig(
        extractors=(extract_installments_read_evidence,),
        summary="Ledger installment plans",
        fail_on_unresolved_locator=True,
    ),
    "subscription_search": ToolEvidenceConfig(
        extractors=(extract_subscriptions_read_evidence,),
        summary="Matching subscriptions",
        fail_on_unresolved_locator=True,
    ),
    "ledger_card_statement_read": ToolEvidenceConfig(
        extractors=(extract_card_statement_read_evidence,),
        summary="Credit-card statements available to Chat",
        fail_on_unresolved_locator=True,
    ),
    "ledger_credit_card_payment_options_read": ToolEvidenceConfig(
        extractors=(extract_credit_card_payment_options_evidence,),
        summary="Credit-card payment options",
        fail_on_unresolved_locator=True,
    ),
    "ledger_upcoming_payments_read": ToolEvidenceConfig(
        extractors=(extract_upcoming_payments_read_evidence,),
        summary="Upcoming payments",
        fail_on_unresolved_locator=True,
    ),
    "budget_get_plan": ToolEvidenceConfig(
        extractors=(extract_budget_plan_definition_evidence,),
        summary="Budget plan",
        fail_on_unresolved_locator=True,
    ),
    "budget_analyze_execution": ToolEvidenceConfig(
        extractors=(extract_budget_plan_evidence,),
        summary="Budget execution",
        fail_on_unresolved_locator=True,
    ),
    "market_fx_rates": ToolEvidenceConfig(
        extractors=(extract_fx_rate_evidence,),
        summary="FX rates",
        source_override="market",
    ),
    "market_macro_indicators": ToolEvidenceConfig(
        extractors=(extract_macro_evidence,),
        summary="Macro indicators",
        source_override="market",
    ),
    "market_quote_history": ToolEvidenceConfig(
        extractors=(extract_market_evidence, extract_market_history_evidence),
        summary="Market quote and history",
        source_override="market",
    ),
    "tool_result_fetch": ToolEvidenceConfig(
        extractors=(),
        summary="Fetch persisted tool result",
        requires_evidence=False,
    ),
    "tool_search": ToolEvidenceConfig(
        extractors=(),
        summary="Tool search",
        requires_evidence=False,
    ),
    ASK_USER_QUESTION_TOOL_NAME: ToolEvidenceConfig(
        extractors=(),
        summary="Ask user question",
        requires_evidence=False,
    ),
    SKILL_TOOL_NAME: ToolEvidenceConfig(
        extractors=(),
        summary="Learning skill",
        requires_evidence=False,
    ),
}


def _attach_evidence(
    tool_name: str,
    payload: dict[str, Any],
) -> dict[str, Any]:
    """Materialize one payload directly from the canonical ToolDef spec."""
    config = TOOL_EVIDENCE_CONFIGS.get(tool_name)
    if config is None:
        enriched = dict(payload)
        enriched.setdefault("tool_name", tool_name)
        return enriched
    try:
        return attach_tool_evidence(
            tool_name,
            payload,
            ToolEvidenceSpec(
                extractors=config.extractors,
                source_override=config.source_override,
                default_summary=config.summary,
                fail_on_unresolved_locator=config.fail_on_unresolved_locator,
                requires_evidence=config.requires_evidence,
                is_empty_result=config.is_empty_result,
            ),
        )
    except ToolOutputContractError:
        raise
    except Exception as exc:
        raise ToolOutputContractError(
            tool_name,
            stage="evidence_attachment",
            cause=exc,
        ) from exc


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
        fail_on_unresolved_locator=config.fail_on_unresolved_locator,
        requires_evidence=config.requires_evidence,
        is_empty_result=config.is_empty_result,
    )
