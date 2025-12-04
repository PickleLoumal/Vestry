from __future__ import annotations
from typing import Any, Dict, List, Tuple

from vestry.agents.guardian.models import Issue, IssueSeverity
from vestry.agents.guardian.rules import check_required_keys, verify_expense_summary
from vestry.agents.guardian.auditor import Auditor
from vestry.infrastructure.clients.llm import AsyncLLMClient

class GuardianAgent:
    def __init__(self, llm_client: AsyncLLMClient | None = None):
        self.auditor = Auditor(llm_client)

    def verify_expense_summary(self, summary_rows: List[Tuple[str, str]]) -> List[str]:
        """Legacy wrapper for compatibility, returning strings."""
        issues = verify_expense_summary(summary_rows)
        return [f"{i.message}" for i in issues]

    def guard(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        """
        Pass-through with simple sanity checks.
        """
        # 1. Rule-based checks
        rule_issues = check_required_keys(payload, ["expenses"])
        
        # Convert to legacy string format for now to maintain compatibility
        legacy_issues = payload.get("issues", [])
        for issue in rule_issues:
             legacy_issues.append(issue.message)
             
        payload["issues"] = legacy_issues
        return payload

    async def audit(self, context: str, response: str) -> List[str]:
        """Run LLM-based audit."""
        result = await self.auditor.audit_response(context, response)
        return [i.message for i in result.issues]

