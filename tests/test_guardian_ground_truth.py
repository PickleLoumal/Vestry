from __future__ import annotations

from vestry.agents.guardian.ground_truth import build_registry


def test_build_registry_uses_quant_base_currency_labels() -> None:
    registry = build_registry(
        quant_data={
            "metrics": {
                "net_worth": {
                    "base_currency": "USD",
                    "net_worth": 1000,
                    "total_assets": 1400,
                    "total_liabilities": 400,
                    "financial_structure": {
                        "liquid_assets": 600,
                    },
                },
                "cash_flow": [
                    {"period": "2026-03", "income": 300, "expense": 200, "net": 100}
                ],
                "avg_monthly_income": 300,
                "avg_monthly_expense": 200,
                "avg_monthly_net_flow": 100,
                "shock_case": {
                    "baseline_income": 300,
                    "baseline_expense": 200,
                    "shock_income": 210,
                    "shock_expense": 260,
                    "shock_burn": 50,
                    "income_drop_pct": 30,
                    "expense_increase_pct": 30,
                    "recovery_months": 4,
                },
            }
        }
    )

    entries = {entry.label: entry for entry in registry}
    assert entries["Net Worth"].unit == "USD"
    assert entries["Net Worth"].display_value == "USD 1,000"
    assert entries["Income (2026-03)"].unit == "USD"
    assert entries["Avg Monthly Expense"].display_value == "USD 200"
    assert entries["Shock Burn"].display_value == "USD 50"
