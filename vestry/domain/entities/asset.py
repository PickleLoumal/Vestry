"""
Asset entities.

Represents financial assets and asset classes.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal


@dataclass
class AssetClass:
    """
    Asset class entity.

    Represents a category of assets (e.g., Stocks, Bonds, Cash).
    """

    name: str
    value: Decimal
    allocation: Decimal  # 0-1 representing percentage

    def allocation_percentage(self) -> float:
        """Return allocation as percentage (0-100)."""
        return float(self.allocation * 100)

    def is_overweight(self, target: Decimal) -> bool:
        """Check if this asset class is overweight vs target allocation."""
        return self.allocation > target

    def is_underweight(self, target: Decimal) -> bool:
        """Check if this asset class is underweight vs target allocation."""
        return self.allocation < target

    def drift_from_target(self, target: Decimal) -> Decimal:
        """Calculate drift from target allocation."""
        return self.allocation - target


@dataclass
class Asset:
    """
    Individual asset entity.

    Represents a specific financial asset (e.g., a stock, bond, or cash holding).
    """

    symbol: str
    name: str
    asset_class: str
    quantity: Decimal
    current_price: Decimal
    currency: str
    cost_basis: Decimal | None = None

    @property
    def market_value(self) -> Decimal:
        """Calculate current market value."""
        return self.quantity * self.current_price

    @property
    def gain_loss(self) -> Decimal | None:
        """Calculate unrealized gain/loss if cost basis is available."""
        if self.cost_basis is None:
            return None
        return self.market_value - self.cost_basis

    @property
    def gain_loss_percentage(self) -> float | None:
        """Calculate unrealized gain/loss percentage."""
        if self.cost_basis is None or self.cost_basis == 0:
            return None
        return float((self.market_value - self.cost_basis) / self.cost_basis * 100)

