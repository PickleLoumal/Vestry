"""
Guardian Rules Engine (v2.0 - Financial Compliance).

Provides rule-based compliance checks for financial decisions.
Rules are organized by domain and implemented as Python helpers.

Rule Categories:
- Data Validation: Schema and format checks
- Tax Compliance: Wash sale, capital gains timing
- Risk Management: Concentration, liquidity thresholds
- Regulatory: SEC disclosure, fiduciary requirements
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from enum import Enum
from typing import Any

from vestry.agents.guardian.models import Issue, IssueSeverity


# =============================================================================
# Rule Types and Configuration
# =============================================================================


class RuleCategory(str, Enum):
    """Categories of compliance rules."""

    DATA_VALIDATION = "data_validation"
    TAX_COMPLIANCE = "tax_compliance"
    RISK_MANAGEMENT = "risk_management"
    REGULATORY = "regulatory"


@dataclass
class RuleResult:
    """Result of a single rule check."""

    rule_id: str
    passed: bool
    issues: list[Issue]
    metadata: dict[str, Any] | None = None


# =============================================================================
# Data Validation Rules (Original)
# =============================================================================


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


def check_required_keys(payload: dict, required_keys: list[str]) -> list[Issue]:
    """Check that all required keys are present in payload."""
    issues = []
    for key in required_keys:
        if key not in payload:
            issues.append(
                Issue(
                    code="MISSING_KEY",
                    message=f"Missing required key: {key}",
                    severity=IssueSeverity.CRITICAL,
                    context={"key": key},
                )
            )
    return issues


# =============================================================================
# Tax Compliance Rules (NEW)
# =============================================================================


def check_wash_sale_rule(
    sell_ticker: str,
    sell_date: date,
    recent_purchases: list[dict[str, Any]],
    wash_sale_window_days: int = 30,
) -> RuleResult:
    """
    Check for potential wash sale rule violations.

    IRS Rule: Cannot claim loss if substantially identical security
    was purchased within 30 days before or after the sale.

    Args:
        sell_ticker: Ticker of security being sold
        sell_date: Date of proposed sale
        recent_purchases: List of recent purchases with keys:
            - ticker: str
            - date: date
            - shares: Decimal
        wash_sale_window_days: Window in days (default 30)

    Returns:
        RuleResult with pass/fail and any issues
    """
    issues: list[Issue] = []
    window_start = sell_date - timedelta(days=wash_sale_window_days)
    window_end = sell_date + timedelta(days=wash_sale_window_days)

    violating_purchases = []

    for purchase in recent_purchases:
        p_ticker = purchase.get("ticker", "")
        p_date = purchase.get("date")

        # Check if same or substantially identical security
        if _is_substantially_identical(sell_ticker, p_ticker):
            if isinstance(p_date, str):
                p_date = datetime.fromisoformat(p_date).date()

            if window_start <= p_date <= window_end:
                violating_purchases.append(
                    {
                        "ticker": p_ticker,
                        "date": str(p_date),
                        "shares": str(purchase.get("shares", "unknown")),
                    }
                )

    if violating_purchases:
        issues.append(
            Issue(
                code="WASH_SALE_VIOLATION",
                message=(
                    f"Potential wash sale: {sell_ticker} was purchased within "
                    f"{wash_sale_window_days} days of proposed sale date."
                ),
                severity=IssueSeverity.CRITICAL,
                context={
                    "sell_ticker": sell_ticker,
                    "sell_date": str(sell_date),
                    "violating_purchases": violating_purchases,
                    "window_days": wash_sale_window_days,
                },
            )
        )

    return RuleResult(
        rule_id="WASH_SALE_RULE",
        passed=len(issues) == 0,
        issues=issues,
        metadata={"purchases_checked": len(recent_purchases)},
    )


def _is_substantially_identical(ticker1: str, ticker2: str) -> bool:
    """
    Check if two securities are substantially identical.

    For now, uses simple ticker matching. In production, would need
    to check for:
    - Same underlying (e.g., GOOGL vs GOOG)
    - ETFs tracking same index
    - Options on same underlying
    """
    # Normalize tickers
    t1 = ticker1.upper().strip()
    t2 = ticker2.upper().strip()

    # Direct match
    if t1 == t2:
        return True

    # Google share classes
    google_tickers = {"GOOGL", "GOOG"}
    if t1 in google_tickers and t2 in google_tickers:
        return True

    # Add more substantially identical mappings as needed
    # E.g., S&P 500 ETFs: SPY, VOO, IVV

    return False


def check_short_term_capital_gains(
    purchase_date: date,
    sell_date: date,
    long_term_threshold_days: int = 365,
) -> RuleResult:
    """
    Check if sale would result in short-term capital gains.

    Args:
        purchase_date: Original purchase date
        sell_date: Proposed sale date
        long_term_threshold_days: Days to qualify for long-term (default 365)

    Returns:
        RuleResult with holding period info
    """
    issues: list[Issue] = []
    holding_days = (sell_date - purchase_date).days

    if holding_days < long_term_threshold_days:
        issues.append(
            Issue(
                code="SHORT_TERM_GAINS",
                message=(
                    f"Holding period of {holding_days} days qualifies for "
                    f"short-term capital gains tax (higher rate)."
                ),
                severity=IssueSeverity.WARNING,
                context={
                    "holding_days": holding_days,
                    "days_until_long_term": long_term_threshold_days - holding_days,
                    "long_term_date": str(
                        purchase_date + timedelta(days=long_term_threshold_days)
                    ),
                },
            )
        )

    return RuleResult(
        rule_id="SHORT_TERM_CAPITAL_GAINS",
        passed=len(issues) == 0,
        issues=issues,
        metadata={
            "holding_days": holding_days,
            "is_long_term": holding_days >= long_term_threshold_days,
        },
    )


# =============================================================================
# Risk Management Rules (NEW)
# =============================================================================


def check_concentration_risk(
    asset_value: Decimal,
    total_net_worth: Decimal,
    asset_volatility_beta: float = 1.0,
    threshold_percent: float = 15.0,
) -> RuleResult:
    """
    Check for single-asset concentration risk.

    Formula: Risk_Score = (Asset_Value / Net_Worth) * Volatility_Factor

    Args:
        asset_value: Value of the concentrated asset
        total_net_worth: Total portfolio net worth
        asset_volatility_beta: Asset's beta (volatility factor)
        threshold_percent: Maximum acceptable concentration %

    Returns:
        RuleResult with concentration metrics
    """
    issues: list[Issue] = []

    if total_net_worth <= 0:
        issues.append(
            Issue(
                code="INVALID_NET_WORTH",
                message="Net worth must be positive for concentration check",
                severity=IssueSeverity.CRITICAL,
            )
        )
        return RuleResult(
            rule_id="CONCENTRATION_RISK",
            passed=False,
            issues=issues,
        )

    concentration_pct = float(asset_value / total_net_worth) * 100
    risk_score = concentration_pct * asset_volatility_beta

    if risk_score > threshold_percent:
        severity = (
            IssueSeverity.CRITICAL
            if risk_score > threshold_percent * 2
            else IssueSeverity.WARNING
        )
        issues.append(
            Issue(
                code="HIGH_CONCENTRATION",
                message=(
                    f"Asset concentration of {concentration_pct:.1f}% "
                    f"(risk-adjusted: {risk_score:.1f}%) exceeds {threshold_percent}% threshold."
                ),
                severity=severity,
                context={
                    "concentration_percent": round(concentration_pct, 2),
                    "risk_score": round(risk_score, 2),
                    "threshold": threshold_percent,
                    "beta": asset_volatility_beta,
                },
            )
        )

    return RuleResult(
        rule_id="CONCENTRATION_RISK",
        passed=len(issues) == 0,
        issues=issues,
        metadata={
            "concentration_percent": round(concentration_pct, 2),
            "risk_score": round(risk_score, 2),
            "threshold": threshold_percent,
        },
    )


def check_liquidity_buffer(
    cash_reserves: Decimal,
    monthly_burn_rate: Decimal,
    minimum_runway_months: int = 6,
) -> RuleResult:
    """
    Check if cash reserves meet minimum liquidity requirements.

    Args:
        cash_reserves: Available liquid cash
        monthly_burn_rate: Monthly expenses
        minimum_runway_months: Required months of runway

    Returns:
        RuleResult with runway calculation
    """
    issues: list[Issue] = []

    if monthly_burn_rate <= 0:
        return RuleResult(
            rule_id="LIQUIDITY_BUFFER",
            passed=True,
            issues=[],
            metadata={"runway_months": float("inf")},
        )

    runway_months = float(cash_reserves / monthly_burn_rate)

    if runway_months < minimum_runway_months:
        severity = (
            IssueSeverity.CRITICAL
            if runway_months < 3
            else IssueSeverity.WARNING
        )
        issues.append(
            Issue(
                code="INSUFFICIENT_LIQUIDITY",
                message=(
                    f"Current runway of {runway_months:.1f} months is below "
                    f"recommended {minimum_runway_months} months."
                ),
                severity=severity,
                context={
                    "runway_months": round(runway_months, 1),
                    "minimum_required": minimum_runway_months,
                    "shortfall_amount": float(
                        (minimum_runway_months * monthly_burn_rate) - cash_reserves
                    ),
                },
            )
        )

    return RuleResult(
        rule_id="LIQUIDITY_BUFFER",
        passed=len(issues) == 0,
        issues=issues,
        metadata={
            "runway_months": round(runway_months, 1),
            "minimum_required": minimum_runway_months,
        },
    )


# =============================================================================
# Regulatory Rules (NEW)
# =============================================================================


def check_sec_disclosure_requirements(
    is_insider: bool,
    position_type: str | None = None,
    shares_to_sell: int | None = None,
    company_market_cap: Decimal | None = None,
) -> RuleResult:
    """
    Check SEC disclosure requirements for insiders.

    Args:
        is_insider: Whether user is company insider (10% holder, officer, director)
        position_type: 'officer', 'director', '10_percent_holder', or None
        shares_to_sell: Number of shares in proposed transaction
        company_market_cap: Company market cap (for Rule 144 volume limits)

    Returns:
        RuleResult with applicable disclosure requirements
    """
    issues: list[Issue] = []
    disclaimers: list[str] = []

    if is_insider:
        # Rule 144 general disclosure
        disclaimers.append("SEC_RULE_144")
        issues.append(
            Issue(
                code="INSIDER_DISCLOSURE_REQUIRED",
                message=(
                    "As a company insider, SEC Rule 144 disclosure requirements apply. "
                    "Consult with compliance before trading."
                ),
                severity=IssueSeverity.WARNING,
                context={
                    "position_type": position_type,
                    "applicable_rules": ["SEC Rule 144", "Form 4 Filing"],
                },
            )
        )

        # Form 4 filing requirement for officers/directors
        if position_type in ("officer", "director"):
            issues.append(
                Issue(
                    code="FORM_4_REQUIRED",
                    message=(
                        "As an officer/director, Form 4 must be filed within 2 business days "
                        "of any transaction."
                    ),
                    severity=IssueSeverity.WARNING,
                    context={"filing_deadline": "2 business days"},
                )
            )

    # General investment advice disclaimer
    disclaimers.append("NOT_INVESTMENT_ADVICE")
    issues.append(
        Issue(
            code="DISCLAIMER_REQUIRED",
            message=(
                "This analysis is for informational purposes only and does not constitute "
                "investment advice. Consult a qualified financial advisor."
            ),
            severity=IssueSeverity.INFO,
            context={"disclaimer_type": "standard"},
        )
    )

    return RuleResult(
        rule_id="SEC_DISCLOSURE",
        passed=True,  # Disclosure rules are informational, not blocking
        issues=issues,
        metadata={"disclaimers": disclaimers, "is_insider": is_insider},
    )


# =============================================================================
# Aggregate Rule Runner
# =============================================================================


def run_rsu_compliance_checks(
    ticker: str,
    sell_date: date,
    recent_purchases: list[dict[str, Any]],
    asset_value: Decimal,
    total_net_worth: Decimal,
    cash_reserves: Decimal,
    monthly_burn_rate: Decimal,
    is_insider: bool = False,
    asset_beta: float = 1.0,
) -> list[RuleResult]:
    """
    Run all compliance checks relevant to RSU vesting decisions.

    Args:
        ticker: Stock ticker
        sell_date: Proposed sale date
        recent_purchases: List of recent purchases for wash sale check
        asset_value: Value of RSU position
        total_net_worth: Total portfolio value
        cash_reserves: Current liquid cash
        monthly_burn_rate: Monthly expenses
        is_insider: Whether user is company insider
        asset_beta: Volatility factor for concentration risk

    Returns:
        List of all rule check results
    """
    results = []

    # Wash sale check
    results.append(
        check_wash_sale_rule(ticker, sell_date, recent_purchases)
    )

    # Concentration risk
    results.append(
        check_concentration_risk(
            asset_value,
            total_net_worth,
            asset_beta,
        )
    )

    # Liquidity check
    results.append(
        check_liquidity_buffer(cash_reserves, monthly_burn_rate)
    )

    # SEC disclosure
    results.append(
        check_sec_disclosure_requirements(is_insider)
    )

    return results


def aggregate_rule_results(results: list[RuleResult]) -> tuple[bool, list[Issue]]:
    """
    Aggregate multiple rule results into overall pass/fail and issue list.

    Args:
        results: List of RuleResult objects

    Returns:
        Tuple of (all_passed, all_issues)
    """
    all_passed = all(r.passed for r in results)
    all_issues = []
    for r in results:
        all_issues.extend(r.issues)
    return all_passed, all_issues
