from __future__ import annotations
from typing import List, Tuple
from vestry.agents.guardian.models import Issue, IssueSeverity

def verify_expense_summary(summary_rows: List[Tuple[str, str]]) -> List[Issue]:
    """
    Validate expense summary rows from BQL result.
    Each row is (account, balance_str). Returns list of issues.
    """
    issues: List[Issue] = []
    for account, balance in summary_rows:
        if not account.startswith("Expenses:"):
             issues.append(Issue(
                 code="INVALID_ACCOUNT_TYPE",
                 message=f"Non-expense account in summary: {account}",
                 severity=IssueSeverity.WARNING,
                 context={"account": account}
             ))
        if not balance or balance == "0":
             issues.append(Issue(
                 code="ZERO_BALANCE",
                 message=f"Zero/empty balance for {account}",
                 severity=IssueSeverity.INFO,
                 context={"account": account}
             ))
    return issues

def check_required_keys(payload: dict, required_keys: List[str]) -> List[Issue]:
    issues = []
    for key in required_keys:
        if key not in payload:
            issues.append(Issue(
                code="MISSING_KEY",
                message=f"Missing required key: {key}",
                severity=IssueSeverity.CRITICAL,
                context={"key": key}
            ))
    return issues

