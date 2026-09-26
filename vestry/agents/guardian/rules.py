"""Live deterministic validation rules used by the Guardian agent."""

from __future__ import annotations

from vestry.agents.guardian.models import Issue, IssueSeverity


def verify_expense_summary(summary_rows: list[tuple[str, str]]) -> list[Issue]:
    """
    Validate expense summary rows from analytics query results.
    Each row is (account, balance_str). Returns list of issues.
    """
    issues: list[Issue] = []
    for account, balance in summary_rows:
        if not account.startswith("Expenses:"):
            issues.append(
                Issue(
                    code="INVALID_ACCOUNT_TYPE",
                    message=f"Non-expense account in summary: {account}",
                    severity=IssueSeverity.WARNING,
                    context={"account": account},
                )
            )
        if not balance or balance == "0":
            issues.append(
                Issue(
                    code="ZERO_BALANCE",
                    message=f"Zero/empty balance for {account}",
                    severity=IssueSeverity.INFO,
                    context={"account": account},
                )
            )
    return issues
