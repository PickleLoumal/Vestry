"""One subscription date and frequency own every recurring charge date."""

from __future__ import annotations

from datetime import date

from pydantic import BaseModel, ConfigDict, Field, field_validator

from vestry.ledger.business_date import ledger_business_date, normalize_timezone_name
from vestry.ledger.subscription_recurrence import ScheduleFrequency


class SubscriptionScheduleInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    frequency: ScheduleFrequency
    subscription_date: date = Field(default_factory=ledger_business_date)
    timezone: str = Field(min_length=1, max_length=64)

    @field_validator("timezone")
    @classmethod
    def validate_timezone(cls, value: str) -> str:
        return normalize_timezone_name(value)
