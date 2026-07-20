from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, field_validator

from vestry.ledger.business_date import DEFAULT_LEDGER_TIMEZONE, normalize_timezone_name


class UserLoginRequest(BaseModel):
    model_config = ConfigDict(strict=False)

    username: str = Field(min_length=1, max_length=80)
    password: str = Field(min_length=8)


class UserMeResponse(BaseModel):
    model_config = ConfigDict(strict=False)

    authenticated: bool
    id: str
    username: str
    display_name: str | None = None
    avatar_url: str | None = None
    is_admin: bool
    timezone: str = DEFAULT_LEDGER_TIMEZONE
    expires_in_seconds: int | None = None


class UserProfileUpdateRequest(BaseModel):
    model_config = ConfigDict(strict=False)

    username: str = Field(min_length=1, max_length=80)
    display_name: str | None = Field(default=None, max_length=120)
    avatar_url: str | None = Field(default=None, max_length=1000)
    timezone: str | None = Field(default=None, max_length=64)

    @field_validator("timezone")
    @classmethod
    def validate_timezone(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return normalize_timezone_name(value)
