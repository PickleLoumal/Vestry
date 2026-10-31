"""Shared typed envelope for canonical financial read tools."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Annotated, Any, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, Field, model_validator

from vestry.attribution.scope import canonical_scope_payload, scope_fingerprint


class FinancialCategoryRange(BaseModel):
    """Canonical category inclusion range, independent from output grouping."""

    model_config = ConfigDict(strict=True, extra="forbid")

    include: list[str] = Field(default_factory=list)
    exclude: list[str] = Field(default_factory=list)
    match: Literal["exact", "root"]
    view: Literal["root", "leaf", "full_path"]

    @model_validator(mode="after")
    def validate_labels(self) -> FinancialCategoryRange:
        for field_name in ("include", "exclude"):
            values = getattr(self, field_name)
            if any(not value.strip() for value in values):
                raise ValueError("financial category range labels must be non-empty")
            if len({value.casefold() for value in values}) != len(values):
                raise ValueError("financial category range labels must be unique")
        return self


class FinancialToolQueryScope(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    ledger_id: str = Field(min_length=1)
    entity_scope: str = Field(pattern=r"^ledger:.+")
    tool_name: str = Field(min_length=1)
    as_of: str = Field(min_length=1)
    timezone: str = Field(min_length=1)
    reporting_currency: str = Field(pattern=r"^[A-Z]{3}$")
    start_date: str | None = None
    end_date: str | None = None
    category_range: FinancialCategoryRange | None = None
    respect_ei_exclusion: bool | None = None
    arguments: dict[str, Any]
    scope_fingerprint: str = Field(pattern=r"^[a-f0-9]{64}$")

    @model_validator(mode="after")
    def validate_scope(self) -> FinancialToolQueryScope:
        if self.entity_scope != f"ledger:{self.ledger_id}":
            raise ValueError("financial query scope ledger identity mismatch")
        parsed_as_of = date.fromisoformat(self.as_of)
        parsed_start = date.fromisoformat(self.start_date) if self.start_date else None
        parsed_end = date.fromisoformat(self.end_date) if self.end_date else None
        if (
            parsed_start is not None
            and parsed_end is not None
            and parsed_start > parsed_end
        ):
            raise ValueError("financial query scope window is inverted")
        if parsed_end is not None and parsed_end > parsed_as_of:
            raise ValueError("financial query scope end_date exceeds as_of")
        try:
            ZoneInfo(self.timezone)
        except ZoneInfoNotFoundError as exc:
            raise ValueError("financial query scope timezone is invalid") from exc
        return self


class StrictFinancialModel(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")


class FinancialHealth(StrictFinancialModel):
    status: Literal["healthy", "partial", "empty", "unavailable"]
    available_sources: list[str] = Field(default_factory=list)
    failed_sources: list[str] = Field(default_factory=list)
    missing_data_types: list[str] = Field(default_factory=list)
    stale_data_warning: bool = False
    user_action_required: str | None = None
    error_details: dict[str, Any] = Field(default_factory=dict)


class FinancialToolResultEnvelope(BaseModel):
    """Shared identity and availability contract for normalized financial reads."""

    model_config = ConfigDict(strict=True, extra="forbid")

    availability: Literal["available", "partial", "empty", "unavailable"]
    query_scope: FinancialToolQueryScope
    scope_fingerprint: str = Field(pattern=r"^[a-f0-9]{64}$")
    summary_text: str = Field(min_length=1)
    reporting_currency: str = Field(pattern=r"^[A-Z]{3}$")
    health: FinancialHealth
    claim_constraints: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_scope_identity(self) -> FinancialToolResultEnvelope:
        expected_availability = {
            "healthy": "available",
            "partial": "partial",
            "empty": "empty",
            "unavailable": "unavailable",
        }[self.health.status]
        if self.availability != expected_availability:
            raise ValueError(
                "financial result availability differs from typed health status"
            )
        if self.reporting_currency != self.query_scope.reporting_currency:
            raise ValueError("financial result currency differs from query scope")
        return self


DecimalString = Annotated[
    str,
    Field(pattern=r"^-?(?:0|[1-9]\d*)(?:\.\d+)?(?:[eE][+-]?\d+)?$"),
]
FiniteNumber = int | float | Decimal | DecimalString

# Financial meaning is independent of the exact JSON encoding above. The
# native catalog reads these declarations before any records are populated.
FinancialAmount = Annotated[
    FiniteNumber,
    Field(json_schema_extra={"unit": "currency", "currency_field": "currency"}),
]
MonthlyFinancialAmount = Annotated[
    FinancialAmount, Field(json_schema_extra={"per_unit": "month"})
]
FinancialPercent = Annotated[FiniteNumber, Field(json_schema_extra={"unit": "percent"})]
FinancialRatio = Annotated[FiniteNumber, Field(json_schema_extra={"unit": "ratio"})]
CalendarMonths = Annotated[FiniteNumber, Field(json_schema_extra={"unit": "month"})]


def make_financial_query_scope(
    *,
    ledger_id: str,
    tool_name: str,
    as_of: str,
    timezone: str,
    reporting_currency: str,
    arguments: dict[str, Any],
    start_date: str | None = None,
    end_date: str | None = None,
    category_range: dict[str, Any] | None = None,
    respect_ei_exclusion: bool | None = None,
) -> dict[str, Any]:
    payload = canonical_scope_payload(
        {
            "ledger_id": ledger_id,
            "entity_scope": f"ledger:{ledger_id}",
            "tool_name": tool_name,
            "as_of": as_of,
            "timezone": timezone,
            "reporting_currency": reporting_currency.upper(),
            "start_date": start_date,
            "end_date": end_date,
            "category_range": category_range,
            "respect_ei_exclusion": respect_ei_exclusion,
            "arguments": arguments,
        }
    )
    payload["scope_fingerprint"] = scope_fingerprint(payload)
    return FinancialToolQueryScope.model_validate(payload).model_dump(mode="json")


__all__ = [
    "FinancialCategoryRange",
    "FinancialHealth",
    "FinancialToolQueryScope",
    "FinancialToolResultEnvelope",
    "FiniteNumber",
    "StrictFinancialModel",
    "make_financial_query_scope",
]
