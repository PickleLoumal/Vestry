"""Canonical account classification semantics for financial metrics."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import Field

AccountType = Annotated[
    Literal["asset", "liability", "credit_card"],
    Field(
        description=(
            "Stored account classification, independent of the account name and "
            "balance sign. A credit card with a positive balance remains credit_card."
        )
    ),
]

DebtClass = Literal["mortgage", "other", "unclassified"]

DEBT_CLASSES = frozenset({"mortgage", "other", "unclassified"})


def account_classifications(
    account_type: str,
    *,
    is_liquid: bool | None,
    debt_class: str | None,
) -> tuple[bool, DebtClass | None]:
    """Validate and normalize the one applicable classification dimension."""

    if account_type == "asset":
        if debt_class is not None:
            raise ValueError("debt_class applies only to liability accounts")
        return True if is_liquid is None else is_liquid, None
    if account_type == "liability":
        debt = debt_class or "unclassified"
        if debt not in DEBT_CLASSES:
            raise ValueError("debt_class is invalid")
        if is_liquid:
            raise ValueError("is_liquid applies only to asset accounts")
        return False, debt
    if account_type == "credit_card":
        if is_liquid or debt_class is not None:
            raise ValueError("credit-card accounts do not use asset/debt classes")
        return False, None
    raise ValueError("account_type must be 'asset', 'liability', or 'credit_card'")


__all__ = [
    "DEBT_CLASSES",
    "AccountType",
    "DebtClass",
    "account_classifications",
]
