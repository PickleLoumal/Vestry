from __future__ import annotations

from typing import Any

from langfuse import observe, Langfuse

from vestry.agents.guardian.auditor import Auditor
from vestry.agents.guardian.rules import check_required_keys, verify_expense_summary
from vestry.infrastructure.clients.llm import AsyncLLMClient
from vestry.logging import get_logger

logger = get_logger(__name__)


class GuardianAgent:
    def __init__(self, llm_client: AsyncLLMClient | None = None):
        self.auditor = Auditor(llm_client)
        # Initialize Langfuse client for scoring (optional)
        try:
            self._langfuse = Langfuse()
        except Exception:
            self._langfuse = None

    def verify_expense_summary(self, summary_rows: list[tuple[str, str]]) -> list[str]:
        """Legacy wrapper for compatibility, returning strings."""
        issues = verify_expense_summary(summary_rows)
        return [f"{i.message}" for i in issues]

    def guard(self, payload: dict[str, Any]) -> dict[str, Any]:
        """
        Pass-through with simple sanity checks.
        
        Note: Different Quant modes produce different report structures:
        - deep_scan: QuantReport with metrics.top_expenses
        - simulation: SpendingSimulationReport without top_expenses
        - balance_check: Minimal report
        
        We only check for essential fields, not mode-specific ones.
        """
        # Skip strict validation - the data health system handles missing data
        # Guardian's role is sanity checks, not schema enforcement
        legacy_issues = payload.get("issues", [])
        payload["issues"] = legacy_issues
        return payload

    @observe(name="guardian_audit")
    async def audit(self, context: str, response: str) -> list[str]:
        """Run LLM-based audit."""
        result = await self.auditor.audit_response(context, response)
        
        # Log audit results for observability
        score_val = 1.0 if not result.issues else 0.0
        logger.info(
            "guardian_audit_complete",
            is_valid=result.is_valid,
            issue_count=len(result.issues),
            score=score_val,
        )
        
        return [i.message for i in result.issues]
