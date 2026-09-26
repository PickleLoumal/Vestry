from __future__ import annotations

from vestry.agents.quant.analytics import extract_liquid_assets_from_net_worth


def test_liquidity_helper_preserves_explicit_zero() -> None:
    liquid_assets = extract_liquid_assets_from_net_worth(
        {
            "total_assets": 1_000_000.0,
            "financial_structure": {"liquid_assets": 0.0},
        }
    )

    assert liquid_assets == 0.0
    assert extract_liquid_assets_from_net_worth({"total_assets": 1_000_000.0}) is None
