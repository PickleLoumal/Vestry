"""Exact decimal values shared by financial domain read contracts."""

from decimal import Decimal, InvalidOperation
from typing import Annotated, Any

from pydantic import BeforeValidator


def _exact_decimal_from_json(value: Any) -> Any:
    """Accept the JSON string form a mode="json" dump produces for Decimal.

    Domain results cross JSON persistence and transport boundaries. A strict
    Decimal field must recognize that exact string round-trip. Floats stay
    rejected: they are never an exact financial quantity.
    """

    if isinstance(value, str):
        try:
            return Decimal(value)
        except InvalidOperation as exc:
            raise ValueError("value is not an exact decimal string") from exc
    return value


ExactDecimal = Annotated[Decimal, BeforeValidator(_exact_decimal_from_json)]
