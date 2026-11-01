"""Single source of truth for ToolDef evidence specifications.

Live handlers return normalized domain payloads. Runtime attaches evidence
exactly once from these specs. Domain queries own their extractors in the VQL catalog.
"""

from __future__ import annotations

from dataclasses import dataclass

from vestry.application.services.ledger_evidence import (
    extract_credit_card_proposal_evidence,
)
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
)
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
    "vql_propose": ToolEvidenceConfig(
        extractors=(extract_credit_card_proposal_evidence,),
        summary="Prepared domain changes and captured ledger facts",
        requires_evidence=False,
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
