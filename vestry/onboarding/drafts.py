"""Validation for the single form-driven onboarding draft."""

from __future__ import annotations

from decimal import Decimal
from typing import Any, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    field_validator,
    model_validator,
)

from vestry.onboarding.errors import InvalidStageDraftError
from vestry.presentation.schemas.accounts import AccountCreateRequest

_AGE_BANDS = {
    "18\u201324": "under_25",
    "25\u201334": "25_34",
    "35\u201344": "35_44",
    "45\u201354": "45_54",
    "55\u201364": "55_64",
    "65+": "65_plus",
}


class OnboardingCategoryNode(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=255)
    category_type: Literal["expense", "income"]
    children: list[OnboardingCategoryNode] = Field(default_factory=list)

    @field_validator("name")
    @classmethod
    def normalize_name(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("category name cannot be blank")
        return normalized

    @model_validator(mode="after")
    def limit_depth(self) -> OnboardingCategoryNode:
        if any(child.children for child in self.children):
            raise ValueError("categories support at most one parent level")
        if any(child.category_type != self.category_type for child in self.children):
            raise ValueError("parent and child category types must match")
        return self


class OnboardingDraft(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source: Literal["csv", "manual"]
    preferred_name: str = Field(min_length=1, max_length=100)
    age_band: Literal["under_25", "25_34", "35_44", "45_54", "55_64", "65_plus"]
    employment_status: Literal[
        "employed", "self_employed", "student", "retired", "not_working"
    ]
    reporting_currency: str = Field(min_length=3, max_length=3)
    average_monthly_take_home_income: Decimal = Field(ge=0)
    average_monthly_all_in_expenses: Decimal = Field(ge=0)
    income_stability: Literal["stable", "somewhat_variable", "highly_variable"]
    accounts: list[AccountCreateRequest] = Field(default_factory=list)
    categories: list[OnboardingCategoryNode] = Field(default_factory=list)
    csv_import_session_id: str | None = Field(default=None, min_length=1, max_length=64)

    @field_validator("preferred_name")
    @classmethod
    def normalize_name(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("preferred name cannot be blank")
        return normalized

    @field_validator("age_band", mode="before")
    @classmethod
    def normalize_age_band(cls, value: Any) -> Any:
        return _AGE_BANDS.get(str(value), value)

    @field_validator("reporting_currency")
    @classmethod
    def normalize_currency(cls, value: str) -> str:
        return value.upper()

    @model_validator(mode="after")
    def validate_source_setup(self) -> OnboardingDraft:
        if self.source == "manual":
            if not self.accounts:
                raise ValueError("manual setup requires at least one account")
            if not self.categories:
                raise ValueError("manual setup requires a category structure")
            if self.csv_import_session_id is not None:
                raise ValueError("manual setup cannot reference a CSV import")
        elif not self.csv_import_session_id:
            raise ValueError("CSV setup requires an analyzed import session")
        names = [account.name.strip().casefold() for account in self.accounts]
        if len(names) != len(set(names)):
            raise ValueError("account names must be unique")
        parent_identities = [
            (category.category_type, category.name.casefold())
            for category in self.categories
        ]
        if len(parent_identities) != len(set(parent_identities)):
            raise ValueError("top-level category names must be unique per type")
        for parent in self.categories:
            child_names = [child.name.casefold() for child in parent.children]
            if len(child_names) != len(set(child_names)):
                raise ValueError(f"category names below {parent.name!r} must be unique")
        return self


def validate_onboarding_draft(raw: dict[str, Any]) -> OnboardingDraft:
    try:
        return OnboardingDraft.model_validate(raw)
    except ValidationError as exc:
        raise InvalidStageDraftError(
            "Onboarding details are incomplete or invalid",
            validation_errors=exc.errors(
                include_url=False, include_context=False, include_input=False
            ),
        ) from exc
