"""Small canonical helpers shared by ledger-backed Quant reads."""

from __future__ import annotations

from typing import Any


def extract_liquid_assets_from_net_worth(
    net_worth: dict[str, Any] | None,
) -> float | None:
    """Return ledger-owned liquid assets without treating all assets as cash."""

    if not isinstance(net_worth, dict):
        return None
    financial_structure = net_worth.get("financial_structure")
    if isinstance(financial_structure, dict):
        liquid_assets = financial_structure.get("liquid_assets")
        if liquid_assets is not None:
            return float(liquid_assets)
    return None


def cash_flow_has_activity(cash_flow: list[dict[str, Any]]) -> bool:
    """Return whether a zero-filled cash-flow series contains posted activity."""

    return any(int(row["transaction_count"]) > 0 for row in cash_flow)


__all__ = ["cash_flow_has_activity", "extract_liquid_assets_from_net_worth"]
