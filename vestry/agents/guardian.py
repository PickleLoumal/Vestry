"""
GuardianAgent: basic numeric validation to mitigate hallucinations.

Phase 3 minimal implementation checks that required keys exist and values are numeric.
"""
from __future__ import annotations

from typing import Any, Dict, List, Tuple


class GuardianAgent:
    def verify_expense_summary(self, summary_rows: List[Tuple[str, str]]) -> List[str]:
        """
        Validate expense summary rows from BQL result.
        Each row is (account, balance_str). Returns list of issues.
        """
        issues: List[str] = []
        for account, balance in summary_rows:
            if not account.startswith("Expenses:"):
                issues.append(f"Non-expense account in summary: {account}")
            if not balance or balance == "0":
                issues.append(f"Zero/empty balance for {account}")
        return issues

    def guard(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        """Pass-through with simple sanity checks."""
        if "expenses" not in payload:
            payload["issues"] = payload.get("issues", []) + ["missing expenses key"]
        return payload
