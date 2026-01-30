"""
Pydantic schemas for Quant MCP tool inputs.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class QuantDeepScanInput(BaseModel):
    cash_flow_series: list[float] | None = None
    current_cash: float = 0.0
    cash_flow_months: int = 12
    shock_income_drop_pct: float = 0.2
    shock_expense_increase_pct: float = 0.15
    fx_rates: dict[str, float] | None = None


class QuantSimulateSpendingInput(BaseModel):
    expense_amount: float
    expense_currency: str = "HKD"
    fx_rate: float = 1.0
    safety_margin_pct: float = 0.05
    source: str = "sql"


class ToolOutput(BaseModel):
    output: Any
