"""Temporal semantics of ISO-encoded domain values at JSON boundaries.

Producers own these values. The annotations publish their existing date/time
meaning without parsing or validating an already serialized value again.
"""

from typing import Annotated, Literal

from pydantic import Field

BusinessDate = Annotated[str, Field(json_schema_extra={"format": "date"})]
Timestamp = Annotated[str, Field(json_schema_extra={"format": "date-time"})]
PeriodComparisonMode = Literal["prev_period", "yoy", "calendar_month"]
