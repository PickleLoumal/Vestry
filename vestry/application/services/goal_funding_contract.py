"""Canonical typed contracts for Goal funding previews and frozen commands."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from vestry.application.services.goal_command_contract import (
    GoalDecimal,
    GoalExpectedOperationalState,
)
from vestry.ledger.currencies import (
    normalize_currency_code,
    validate_currency_amount_precision,
)

GoalFundsDirection = Literal["contribution", "release"]
GoalMutableLifecycleState = Literal["draft", "active", "paused"]


class _ClosedContract(BaseModel):
    model_config = ConfigDict(strict=False, extra="forbid", frozen=True)


class GoalFundingBindingActionability(_ClosedContract):
    goal_id: str
    goal_title: str
    action: Literal["bind", "rebind", "unbind"]
    funding_mode: Literal["existing", "virtual"] | None = None
    plan_currency: str | None = None
    selected_account_id: str | None = None
    selected_account_name: str | None = None
    selected_account_currency: str | None = None
    current_binding_revision: int | None = Field(default=None, ge=1)
    current_funding_amount: GoalDecimal
    current_attributed_amount: GoalDecimal
    current_funding_source_revision: str | None = None
    expected_state: GoalExpectedOperationalState
    can_execute: bool
    blockers: list[str]


class GoalTransferPreview(_ClosedContract):
    goal_id: str
    goal_title: str
    definition_revision_id: str
    lifecycle_state: GoalMutableLifecycleState
    binding_revision: int = Field(ge=1)
    funding_account_id: str
    funding_amount: GoalDecimal
    direction: GoalFundsDirection
    source_account_id: str
    source_account_name: str
    source_currency: str
    source_available_balance: GoalDecimal
    destination_account_id: str
    destination_account_name: str
    destination_currency: str
    source_amount: GoalDecimal
    system_fx_rate: GoalDecimal
    estimated_settled_amount: GoalDecimal
    executed_fx_rate: GoalDecimal
    settled_amount: GoalDecimal
    is_cross_currency: bool
    requires_settlement_confirmation: bool
    rate_source: Literal["identity", "ledger_fx"]
    settlement_source: Literal[
        "identity",
        "system_quote",
        "user_rate_override",
        "user_settlement_override",
    ]
    quote_date: date
    fx_fee_amount: GoalDecimal | None = None
    fx_fee_currency: str | None = None


class GoalTransferWriteCommand(_ClosedContract):
    goal_id: str = Field(min_length=1, max_length=128)
    direction: GoalFundsDirection
    counterparty_account_id: str = Field(min_length=1, max_length=128)
    amount: GoalDecimal = Field(gt=0)
    expected_definition_revision_id: str = Field(min_length=1, max_length=128)
    expected_lifecycle_state: GoalMutableLifecycleState
    expected_funding_account_id: str = Field(min_length=1, max_length=128)
    expected_binding_revision: int = Field(ge=1)
    expected_funding_amount: GoalDecimal
    expected_source_available_balance: GoalDecimal
    expected_source_currency: str = Field(min_length=3, max_length=3)
    expected_destination_currency: str = Field(min_length=3, max_length=3)
    expected_quote_date: date
    expected_system_fx_rate: GoalDecimal = Field(gt=0)
    settled_amount: GoalDecimal | None = Field(default=None, gt=0)
    executed_fx_rate: GoalDecimal | None = Field(default=None, gt=0)
    fx_fee_amount: GoalDecimal | None = Field(default=None, ge=0)
    fx_fee_currency: str | None = Field(default=None, min_length=3, max_length=3)

    @model_validator(mode="after")
    def _normalize_money_identity(self) -> Self:
        source_currency = normalize_currency_code(self.expected_source_currency)
        destination_currency = normalize_currency_code(
            self.expected_destination_currency
        )
        object.__setattr__(self, "expected_source_currency", source_currency)
        object.__setattr__(
            self,
            "expected_destination_currency",
            destination_currency,
        )
        object.__setattr__(
            self,
            "amount",
            validate_currency_amount_precision(self.amount, source_currency),
        )
        funding_currency = (
            destination_currency
            if self.direction == "contribution"
            else source_currency
        )
        object.__setattr__(
            self,
            "expected_funding_amount",
            validate_currency_amount_precision(
                self.expected_funding_amount,
                funding_currency,
            ),
        )
        object.__setattr__(
            self,
            "expected_source_available_balance",
            validate_currency_amount_precision(
                self.expected_source_available_balance,
                source_currency,
            ),
        )
        if self.settled_amount is not None:
            object.__setattr__(
                self,
                "settled_amount",
                validate_currency_amount_precision(
                    self.settled_amount,
                    destination_currency,
                ),
            )
        if (self.fx_fee_amount is None) != (self.fx_fee_currency is None):
            raise ValueError(
                "fx_fee_amount and fx_fee_currency must be provided together"
            )
        if self.fx_fee_currency is not None:
            fee_currency = normalize_currency_code(self.fx_fee_currency)
            if fee_currency != source_currency:
                raise ValueError("FX fee must use the debited account currency")
            object.__setattr__(self, "fx_fee_currency", fee_currency)
            object.__setattr__(
                self,
                "fx_fee_amount",
                validate_currency_amount_precision(
                    self.fx_fee_amount,
                    fee_currency,
                ),
            )
        return self

    def executable_payload(self) -> dict[str, str | Decimal]:
        payload: dict[str, str | Decimal] = {
            "goal_id": self.goal_id,
            "amount": self.amount,
            (
                "source_account_id"
                if self.direction == "contribution"
                else "destination_account_id"
            ): self.counterparty_account_id,
        }
        for key in (
            "settled_amount",
            "executed_fx_rate",
            "fx_fee_amount",
            "fx_fee_currency",
        ):
            value = getattr(self, key)
            if value is not None:
                payload[key] = value
        return payload


class GoalTransferQuote(_ClosedContract):
    """One frozen transfer quote and its directly executable command."""

    preview: GoalTransferPreview
    write_payload: GoalTransferWriteCommand


class GoalArchiveFxOverride(_ClosedContract):
    settled_amount: GoalDecimal | None = Field(default=None, gt=0)
    executed_fx_rate: GoalDecimal | None = Field(default=None, gt=0)

    @model_validator(mode="after")
    def _not_empty(self) -> Self:
        if self.settled_amount is None and self.executed_fx_rate is None:
            raise ValueError("Goal archive FX override cannot be empty")
        return self


class GoalArchiveReturnLeg(_ClosedContract):
    source_id: str
    original_account_id: str | None = None
    original_account_name: str
    destination_account_id: str | None = None
    destination_account_name: str | None = None
    source_amount: GoalDecimal
    source_currency: str
    destination_currency: str | None = None
    system_fx_rate: GoalDecimal | None = None
    estimated_settled_amount: GoalDecimal | None = None
    executed_fx_rate: GoalDecimal | None = None
    settled_amount: GoalDecimal | None = None
    settlement_source: (
        Literal[
            "identity",
            "system_quote",
            "user_rate_override",
            "user_settlement_override",
        ]
        | None
    ) = None
    is_cross_currency: bool = False
    requires_settlement_confirmation: bool = False
    requires_replacement: bool = False


class GoalArchivePreview(_ClosedContract):
    goal_id: str
    goal_title: str
    definition_revision_id: str
    lifecycle_state: GoalMutableLifecycleState
    binding_revision: int = Field(ge=1)
    funding_account_id: str
    funding_mode: Literal["existing", "virtual"]
    current_amount: GoalDecimal
    currency: str
    quote_date: date
    can_archive: bool
    return_legs: list[GoalArchiveReturnLeg]
    blockers: list[str]


class GoalArchiveWriteCommand(_ClosedContract):
    goal_id: str = Field(min_length=1, max_length=128)
    replacement_account_ids: dict[str, str]
    fx_overrides: dict[str, GoalArchiveFxOverride]
    expected_definition_revision_id: str = Field(min_length=1, max_length=128)
    expected_lifecycle_state: GoalMutableLifecycleState
    expected_funding_account_id: str = Field(min_length=1, max_length=128)
    expected_binding_revision: int = Field(ge=1)
    expected_funding_amount: GoalDecimal
    expected_source_outstanding_amounts: dict[str, GoalDecimal]
    expected_replacement_currencies: dict[str, str]
    expected_quote_date: date
    expected_system_fx_rates: dict[str, GoalDecimal]

    @model_validator(mode="after")
    def _normalize_replacement_currencies(self) -> Self:
        object.__setattr__(
            self,
            "expected_replacement_currencies",
            {
                key: normalize_currency_code(value)
                for key, value in self.expected_replacement_currencies.items()
            },
        )
        if any(rate <= 0 for rate in self.expected_system_fx_rates.values()):
            raise ValueError("Expected Goal archive FX rates must be positive")
        return self

    def executable_payload(self) -> dict[str, object]:
        return {
            "goal_id": self.goal_id,
            "replacement_account_ids": dict(self.replacement_account_ids),
            "fx_overrides": {
                key: value.model_dump(mode="python", exclude_none=True)
                for key, value in self.fx_overrides.items()
            },
        }


class GoalArchiveActionability(_ClosedContract):
    """Funded-archive preview plus its frozen executable command."""

    preview: GoalArchivePreview
    write_payload: GoalArchiveWriteCommand | None
