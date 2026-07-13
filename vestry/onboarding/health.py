"""Deterministic first financial check-up produced at onboarding completion."""

from __future__ import annotations

from typing import Any

ESTIMATE = "user_estimate"
EXACT = "exact_balance"
PLAN = "planned_value"
DERIVED = "mixed_derived"


def _metric(value: float | None, *, status: str, source: str) -> dict[str, Any]:
    return {
        "value": round(value, 2) if value is not None else None,
        "status": status,
        "source": source,
    }


def _rate_status(rate: float | None) -> str:
    if rate is None:
        return "unavailable"
    if rate >= 0.20:
        return "healthy"
    if rate >= 0.10:
        return "fair"
    if rate >= 0:
        return "low"
    return "deficit"


def _card_status(utilization: float | None, revolving: bool) -> str:
    if utilization is None:
        status = "unavailable"
    elif utilization < 0.30:
        status = "healthy"
    elif utilization < 0.50:
        status = "elevated"
    elif utilization < 0.80:
        status = "high"
    else:
        status = "critical"
    if revolving:
        order = ["healthy", "elevated", "high", "critical"]
        if status in order:
            status = order[min(order.index(status) + 1, len(order) - 1)]
    return status


def _installment_status(share: float | None) -> str:
    if share is None:
        return "unavailable"
    if share < 0.10:
        return "healthy"
    if share < 0.20:
        return "elevated"
    return "high"


def build_initial_health_snapshot(
    *,
    baseline: dict[str, Any],
    accounts: dict[str, Any],
    budget: dict[str, Any],
) -> dict[str, Any]:
    """Return auditable metrics without double-counting card installments."""
    income = float(baseline.get("average_monthly_take_home_income") or 0)
    expenses = float(baseline.get("average_monthly_all_in_expenses") or 0)
    tag_percentages = baseline.get("expense_tag_percentages") or {}
    normal_ratio = (
        float(tag_percentages.get("Fixed Expenses") or 0)
        + float(tag_percentages.get("Daily Expenses") or 0)
    ) / 100

    cash_assets = sum(
        float(row.get("balance") or row.get("opening_balance") or 0)
        for row in accounts.get("cash_accounts") or []
    )
    cards = list(accounts.get("credit_cards") or [])
    card_exposure = sum(float(row.get("bank_total_exposure") or 0) for row in cards)
    card_limits = sum(float(row.get("credit_limit") or 0) for row in cards)
    revolving = any(
        row.get("repayment_behavior") in {"minimum", "custom"} for row in cards
    )

    installment_monthly = 0.0
    installment_remaining = 0.0
    for row in accounts.get("installments") or []:
        total = float(row.get("original_total_repayment_amount") or 0)
        count = max(int(row.get("installments_total") or 0), 0)
        paid = min(max(int(row.get("installments_paid") or 0), 0), count)
        monthly = total / count if count else 0
        installment_monthly += monthly
        installment_remaining += monthly * (count - paid)

    current_surplus = income - expenses
    current_savings_rate = current_surplus / income if income > 0 else None
    overall_coverage = cash_assets / expenses if expenses > 0 else None
    normal_expenses = expenses * normal_ratio
    normal_coverage = cash_assets / normal_expenses if normal_expenses > 0 else None
    stability = baseline.get("income_stability")
    coverage_target = 3 if stability == "stable" else 6
    if stability == "highly_variable" or income <= 0:
        coverage_target = 9

    planned_savings = float(budget.get("planned_monthly_savings") or 0)
    ordinary_budget = float(budget.get("ordinary_expense_budget") or 0)
    planned_balance = income - ordinary_budget - installment_monthly
    planned_savings_rate = planned_balance / income if income > 0 else None
    planned_savings_gap = planned_balance - planned_savings
    ordinary_cap = income - planned_savings - installment_monthly

    card_utilization = card_exposure / card_limits if card_limits > 0 else None
    card_status = _card_status(card_utilization, revolving)
    installment_share = installment_monthly / income if income > 0 else None
    normal_coverage_status = (
        "healthy"
        if normal_coverage is not None and normal_coverage >= coverage_target
        else "insufficient"
    )
    budget_status = "feasible" if ordinary_budget <= ordinary_cap else "negative"

    metrics = {
        "current_monthly_surplus": _metric(
            current_surplus,
            status="deficit" if current_surplus < 0 else "positive",
            source=ESTIMATE,
        ),
        "current_savings_rate": _metric(
            current_savings_rate,
            status=_rate_status(current_savings_rate),
            source=ESTIMATE,
        ),
        "cash_assets": _metric(cash_assets, status="reported", source=EXACT),
        "card_total_exposure": _metric(
            card_exposure,
            status=card_status,
            source=EXACT,
        ),
        "net_cash_position": _metric(
            cash_assets - card_exposure,
            status="positive" if cash_assets >= card_exposure else "negative",
            source=DERIVED,
        ),
        "overall_expense_coverage_months": _metric(
            overall_coverage,
            status="informational",
            source=DERIVED,
        ),
        "normal_expense_coverage_months": _metric(
            normal_coverage,
            status=normal_coverage_status,
            source=DERIVED,
        ),
        "normal_expense_coverage_target_months": _metric(
            float(coverage_target),
            status="target",
            source=PLAN,
        ),
        "card_utilization_rate": _metric(
            card_utilization,
            status=card_status,
            source=DERIVED,
        ),
        "installment_monthly_payment": _metric(
            installment_monthly,
            status=_installment_status(installment_share),
            source=DERIVED,
        ),
        "installment_remaining": _metric(
            installment_remaining,
            status="reported",
            source=DERIVED,
        ),
        "installment_income_share": _metric(
            installment_share,
            status=_installment_status(installment_share),
            source=DERIVED,
        ),
        "ordinary_expense_budget_cap": _metric(
            ordinary_cap,
            status=budget_status,
            source=DERIVED,
        ),
        "planned_monthly_balance": _metric(
            planned_balance,
            status=_rate_status(planned_savings_rate),
            source=PLAN,
        ),
        "planned_savings_rate": _metric(
            planned_savings_rate,
            status=_rate_status(planned_savings_rate),
            source=PLAN,
        ),
        "user_planned_savings": _metric(
            planned_savings,
            status="target",
            source=PLAN,
        ),
        "planned_savings_gap": _metric(
            planned_savings_gap,
            status="ahead" if planned_savings_gap >= 0 else "shortfall",
            source=DERIVED,
        ),
    }

    risks: list[dict[str, Any]] = []
    if current_surplus < 0:
        risks.append({"risk": "cash_flow_deficit", "severity": 5})
    if revolving or card_status in {"high", "critical"}:
        risks.append({"risk": "credit_card_pressure", "severity": 4})
    if normal_coverage_status == "insufficient":
        risks.append({"risk": "cash_coverage", "severity": 3})
    if budget_status == "negative":
        risks.append({"risk": "budget_infeasible", "severity": 2})
    if current_savings_rate is not None and current_savings_rate < 0.10:
        risks.append({"risk": "low_savings_rate", "severity": 1})
    risks.sort(key=lambda row: row["severity"], reverse=True)

    return {
        "metrics": metrics,
        "risks": risks,
        "first_action": (
            risks[0] if risks else {"risk": "maintain_course", "severity": 0}
        ),
        "source_legend": {
            ESTIMATE: "User estimate",
            EXACT: "Exact reported balance",
            PLAN: "Confirmed plan",
            DERIVED: "Derived from mixed inputs",
        },
    }
