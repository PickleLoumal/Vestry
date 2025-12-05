"""
Portfolio entity.

Represents a collection of assets with portfolio-level operations.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal

from vestry.domain.entities.asset import Asset, AssetClass


@dataclass
class Portfolio:
    """
    Portfolio entity.

    Represents a complete financial portfolio with assets and computed metrics.
    """

    name: str
    assets: list[Asset] = field(default_factory=list)
    base_currency: str = "USD"

    @property
    def total_value(self) -> Decimal:
        """Calculate total portfolio value."""
        return sum((a.market_value for a in self.assets), Decimal("0"))

    @property
    def total_cost_basis(self) -> Decimal | None:
        """Calculate total cost basis if available for all assets."""
        if any(a.cost_basis is None for a in self.assets):
            return None
        return sum((a.cost_basis for a in self.assets if a.cost_basis), Decimal("0"))

    @property
    def total_gain_loss(self) -> Decimal | None:
        """Calculate total unrealized gain/loss."""
        cost = self.total_cost_basis
        if cost is None:
            return None
        return self.total_value - cost

    def get_asset_class_breakdown(self) -> list[AssetClass]:
        """Calculate allocation breakdown by asset class."""
        if not self.assets or self.total_value == 0:
            return []

        class_values: dict[str, Decimal] = {}
        for asset in self.assets:
            class_values[asset.asset_class] = (
                class_values.get(asset.asset_class, Decimal("0")) + asset.market_value
            )

        return [
            AssetClass(
                name=name,
                value=value,
                allocation=value / self.total_value,
            )
            for name, value in sorted(class_values.items(), key=lambda x: -x[1])
        ]

    def add_asset(self, asset: Asset) -> None:
        """Add an asset to the portfolio."""
        self.assets.append(asset)

    def remove_asset(self, symbol: str) -> bool:
        """Remove an asset by symbol. Returns True if found and removed."""
        for i, asset in enumerate(self.assets):
            if asset.symbol == symbol:
                self.assets.pop(i)
                return True
        return False

    def get_asset(self, symbol: str) -> Asset | None:
        """Get an asset by symbol."""
        for asset in self.assets:
            if asset.symbol == symbol:
                return asset
        return None
