"""Shared typed input contract for subscription schedule revisions."""

from __future__ import annotations

from datetime import date
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from vestry.ledger.business_date import normalize_timezone_name

FrequencyType = Literal["weekly", "monthly", "quarterly", "yearly"]
DayMode = Literal["day_of_month", "end_of_month"]


class ScheduleBase(BaseModel):
    model_config = ConfigDict(strict=False, extra="forbid")

    effective_from: date
    timezone: str = Field(min_length=1, max_length=64)

    @field_validator("timezone")
    @classmethod
    def validate_timezone(cls, value: str) -> str:
        return normalize_timezone_name(value)


class WeeklyScheduleInput(ScheduleBase):
    frequency: Literal["weekly"]
    weekday: int = Field(ge=0, le=6)


class CalendarScheduleBase(ScheduleBase):
    day_mode: DayMode
    day_of_month: int | None = Field(default=None, ge=1, le=31)

    @model_validator(mode="after")
    def validate_day_rule(self):
        if self.day_mode == "day_of_month" and self.day_of_month is None:
            raise ValueError("day_of_month is required for day_of_month schedules")
        if self.day_mode == "end_of_month" and self.day_of_month is not None:
            raise ValueError("end_of_month schedules cannot include day_of_month")
        return self


class MonthlyScheduleInput(CalendarScheduleBase):
    frequency: Literal["monthly"]


class QuarterlyScheduleInput(CalendarScheduleBase):
    frequency: Literal["quarterly"]
    quarter_phase_month: int = Field(ge=1, le=3)


class YearlyScheduleInput(CalendarScheduleBase):
    frequency: Literal["yearly"]
    month_of_year: int = Field(ge=1, le=12)


SubscriptionScheduleInput = Annotated[
    WeeklyScheduleInput
    | MonthlyScheduleInput
    | QuarterlyScheduleInput
    | YearlyScheduleInput,
    Field(discriminator="frequency"),
]


def subscription_schedule_tool_schema() -> dict[str, Any]:
    """Exact JSON Schema used by tool boundaries that accept a schedule rule."""
    base_properties = {
        "effective_from": {"type": "string", "pattern": r"^\d{4}-\d{2}-\d{2}$"},
        "timezone": {"type": "string", "minLength": 1},
    }
    calendar_properties = {
        **base_properties,
        "day_mode": {
            "type": "string",
            "enum": ["day_of_month", "end_of_month"],
        },
        "day_of_month": {"type": "integer", "minimum": 1, "maximum": 31},
    }

    def schedule_variant(
        frequency: FrequencyType,
        properties: dict[str, Any],
        required: list[str],
    ) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                **properties,
                "frequency": {"type": "string", "enum": [frequency]},
            },
            "required": ["frequency", "effective_from", "timezone", *required],
            "additionalProperties": False,
        }

    return {
        "oneOf": [
            schedule_variant(
                "weekly",
                {
                    **base_properties,
                    "weekday": {"type": "integer", "minimum": 0, "maximum": 6},
                },
                ["weekday"],
            ),
            schedule_variant("monthly", calendar_properties, ["day_mode"]),
            schedule_variant(
                "quarterly",
                {
                    **calendar_properties,
                    "quarter_phase_month": {
                        "type": "integer",
                        "minimum": 1,
                        "maximum": 3,
                    },
                },
                ["day_mode", "quarter_phase_month"],
            ),
            schedule_variant(
                "yearly",
                {
                    **calendar_properties,
                    "month_of_year": {
                        "type": "integer",
                        "minimum": 1,
                        "maximum": 12,
                    },
                },
                ["day_mode", "month_of_year"],
            ),
        ]
    }


def schedule_from_occurrence_date(
    *,
    frequency: FrequencyType,
    effective_from: date,
    timezone: str,
) -> dict[str, Any]:
    """Create a typed rule from one confirmed contractual occurrence date."""
    payload: dict[str, Any] = {
        "frequency": frequency,
        "effective_from": effective_from,
        "timezone": timezone,
    }
    if frequency == "weekly":
        payload["weekday"] = effective_from.weekday()
    else:
        payload.update({"day_mode": "day_of_month", "day_of_month": effective_from.day})
        if frequency == "quarterly":
            payload["quarter_phase_month"] = ((effective_from.month - 1) % 3) + 1
        elif frequency == "yearly":
            payload["month_of_year"] = effective_from.month
    from pydantic import TypeAdapter

    return (
        TypeAdapter(SubscriptionScheduleInput)
        .validate_python(payload)
        .model_dump(mode="json")
    )
