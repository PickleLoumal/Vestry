"""Shared frozen identity for every non-create Goal command."""

from __future__ import annotations

import re
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    PlainSerializer,
    WithJsonSchema,
)

GOAL_DECIMAL_PATTERN = r"^-?(?:0|[1-9]\d*)(?:\.\d+)?$"
_goal_decimal_re = re.compile(GOAL_DECIMAL_PATTERN)


def _parse_goal_decimal(value: object) -> Decimal:
    if isinstance(value, Decimal):
        parsed = value
    elif isinstance(value, str) and _goal_decimal_re.fullmatch(value):
        parsed = Decimal(value)
    else:
        raise ValueError("Goal quantities must be canonical plain decimal strings")
    if not parsed.is_finite():
        raise ValueError("Goal quantities must be finite")
    return parsed


GoalDecimal = Annotated[
    Decimal,
    BeforeValidator(_parse_goal_decimal),
    PlainSerializer(
        lambda value: format(value, "f"),
        return_type=str,
        when_used="json",
    ),
    WithJsonSchema({"type": "string", "pattern": GOAL_DECIMAL_PATTERN}),
]


class GoalExpectedOperationalState(BaseModel):
    """Operational state a command must still observe while holding its lock."""

    model_config = ConfigDict(strict=False, extra="forbid", frozen=True)

    definition_revision_id: str
    lifecycle_state: Literal["draft", "active", "paused", "archived"]
    funding_binding_revision: int | None = Field(default=None, ge=1)
