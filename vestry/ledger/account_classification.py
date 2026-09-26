"""Canonical account classification semantics for financial metrics."""

from __future__ import annotations

from typing import Literal

LiquidityClass = Literal[
    "cash",
    "marketable",
    "restricted",
    "illiquid",
    "unclassified",
]
DebtClass = Literal["mortgage", "other", "unclassified"]

LIQUIDITY_CLASSES = frozenset(
    {"cash", "marketable", "restricted", "illiquid", "unclassified"}
)
DEBT_CLASSES = frozenset({"mortgage", "other", "unclassified"})


def is_liquid_asset(liquidity_class: str | None) -> bool:
    """Unset asset classifications default to liquid, including migrated rows.

    This determines liquidity only; an unset class does not assert that the
    account is specifically cash rather than a marketable investment.
    """

    if liquidity_class is not None and liquidity_class not in LIQUIDITY_CLASSES:
        raise ValueError("liquidity_class is invalid")
    return liquidity_class in {None, "unclassified", "cash", "marketable"}


def account_classifications(
    account_type: str,
    *,
    liquidity_class: str | None,
    debt_class: str | None,
) -> tuple[LiquidityClass | None, DebtClass | None]:
    """Validate and normalize the one applicable classification dimension."""

    if account_type == "asset":
        liquidity = liquidity_class or "unclassified"
        if liquidity not in LIQUIDITY_CLASSES:
            raise ValueError("liquidity_class is invalid")
        if debt_class is not None:
            raise ValueError("debt_class applies only to liability accounts")
        return liquidity, None
    if account_type == "liability":
        debt = debt_class or "unclassified"
        if debt not in DEBT_CLASSES:
            raise ValueError("debt_class is invalid")
        if liquidity_class is not None:
            raise ValueError("liquidity_class applies only to asset accounts")
        return None, debt
    if account_type == "credit_card":
        if liquidity_class is not None or debt_class is not None:
            raise ValueError("credit-card accounts do not use asset/debt classes")
        return None, None
    raise ValueError("account_type must be 'asset', 'liability', or 'credit_card'")


__all__ = [
    "DEBT_CLASSES",
    "LIQUIDITY_CLASSES",
    "DebtClass",
    "LiquidityClass",
    "account_classifications",
    "is_liquid_asset",
]
