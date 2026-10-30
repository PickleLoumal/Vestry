"""Goal command intent uses the same definitions, funding terms and lifecycle as the domain API."""
from __future__ import annotations

from collections.abc import Mapping
from typing import Annotated, Any, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Discriminator,
    Field,
    RootModel,
    StrictStr,
    Tag,
    model_validator,
)

from vestry.presentation.schemas.goals import (
    GoalDecimal,
    GoalDefinitionInput,
)


class _GoalCommandParameters(BaseModel):
    model_config = ConfigDict(
        strict=True,
        extra="forbid",
        str_strip_whitespace=True,
    )

    memo: StrictStr | None = Field(
        default=None,
        max_length=2000,
        description="Optional short explanation shown on the proposal card.",
    )


class _GoalDefinitionCommandParameters(_GoalCommandParameters):
    definition: GoalDefinitionInput


class GoalCreationExistingFundingBinding(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    funding_mode: Literal["existing"]
    existing_account_id: StrictStr = Field(min_length=1, max_length=128)
    include_account_balance: bool


class GoalCreationVirtualFundingBinding(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    funding_mode: Literal["virtual"]


class GoalCreationFundingBinding(
    RootModel[
        Annotated[
            GoalCreationExistingFundingBinding | GoalCreationVirtualFundingBinding,
            Field(discriminator="funding_mode"),
        ]
    ]
):
    """Funding binding included in the same Goal creation approval."""


class GoalDefinitionCreateCommandParameters(_GoalDefinitionCommandParameters):
    action: Literal["create"]
    funding_binding: GoalCreationFundingBinding | None = Field(
        default=None,
        description=(
            "Include the chosen funding account in this creation proposal. "
            "One approval creates and binds atomically; it does not transfer money."
        ),
    )

    @model_validator(mode="after")
    def _require_funding_plan(self):
        if self.funding_binding is not None and self.definition.funding_plan is None:
            raise ValueError("A funding binding requires a funding plan")
        return self


class GoalDefinitionReviseCommandParameters(_GoalDefinitionCommandParameters):
    action: Literal["revise"]
    goal_id: StrictStr = Field(min_length=1, max_length=128)


class GoalDefinitionCommandParameters(
    RootModel[
        Annotated[
            GoalDefinitionCreateCommandParameters
            | GoalDefinitionReviseCommandParameters,
            Field(discriminator="action"),
        ]
    ]
):
    """Action-discriminated Goal definition proposal arguments."""


class GoalLifecycleCommandParameters(_GoalCommandParameters):
    goal_id: StrictStr = Field(min_length=1, max_length=128)
    to_state: Literal["active", "paused", "archived"]
    reason: StrictStr | None = Field(default=None, max_length=2000)


class _GoalFundingBindingCommandParameters(_GoalCommandParameters):
    goal_id: StrictStr = Field(min_length=1, max_length=128)


class _GoalExistingFundingCommandParameters(_GoalFundingBindingCommandParameters):
    funding_mode: Literal["existing"]
    existing_account_id: StrictStr = Field(min_length=1, max_length=128)
    include_account_balance: bool | None = None


class _GoalVirtualFundingCommandParameters(_GoalFundingBindingCommandParameters):
    funding_mode: Literal["virtual"]


class GoalFundingBindExistingCommandParameters(_GoalExistingFundingCommandParameters):
    action: Literal["bind"]


class GoalFundingBindVirtualCommandParameters(_GoalVirtualFundingCommandParameters):
    action: Literal["bind"]


class GoalFundingRebindExistingCommandParameters(_GoalExistingFundingCommandParameters):
    action: Literal["rebind"]
    reason: StrictStr | None = Field(default=None, max_length=1000)
    funds_disposition: Literal["transfer", "return"]


class GoalFundingRebindVirtualCommandParameters(_GoalVirtualFundingCommandParameters):
    action: Literal["rebind"]
    reason: StrictStr | None = Field(default=None, max_length=1000)
    funds_disposition: Literal["transfer", "return"]


class GoalFundingUnbindCommandParameters(_GoalFundingBindingCommandParameters):
    action: Literal["unbind"]
    reason: StrictStr | None = Field(default=None, max_length=1000)


def _funding_binding_variant(value: Any) -> str:
    if isinstance(value, Mapping):
        payload = value
    elif isinstance(value, BaseModel):
        payload = value.model_dump()
    else:
        return "invalid"
    action = payload.get("action")
    if action == "unbind":
        return "unbind"
    return f"{action}_{payload.get('funding_mode')}"


GoalFundingBindingVariant = Annotated[
    Annotated[GoalFundingBindExistingCommandParameters, Tag("bind_existing")]
    | Annotated[GoalFundingBindVirtualCommandParameters, Tag("bind_virtual")]
    | Annotated[
        GoalFundingRebindExistingCommandParameters,
        Tag("rebind_existing"),
    ]
    | Annotated[
        GoalFundingRebindVirtualCommandParameters,
        Tag("rebind_virtual"),
    ]
    | Annotated[GoalFundingUnbindCommandParameters, Tag("unbind")],
    Discriminator(_funding_binding_variant),
]


class GoalFundingBindingCommandParameters(RootModel[GoalFundingBindingVariant]):
    """Action-and-mode-discriminated funding-binding proposal arguments."""


class _GoalFundsTransferCommandParameters(_GoalCommandParameters):
    goal_id: StrictStr = Field(min_length=1, max_length=128)
    amount: GoalDecimal = Field(
        gt=0,
        description="Positive canonical decimal string in debited currency.",
    )
    settled_amount: GoalDecimal | None = Field(default=None, gt=0)
    executed_fx_rate: GoalDecimal | None = Field(default=None, gt=0)


class _GoalFundsTransferWithFeeArguments(_GoalFundsTransferCommandParameters):
    fx_fee_amount: GoalDecimal = Field(ge=0)
    fx_fee_currency: StrictStr = Field(min_length=3, max_length=3)


class GoalFundsContributeCommandParameters(_GoalFundsTransferCommandParameters):
    action: Literal["contribute"]
    source_account_id: StrictStr = Field(min_length=1, max_length=128)


class GoalFundsContributeWithFeeCommandParameters(_GoalFundsTransferWithFeeArguments):
    action: Literal["contribute"]
    source_account_id: StrictStr = Field(min_length=1, max_length=128)


class GoalFundsReleaseCommandParameters(_GoalFundsTransferCommandParameters):
    action: Literal["release"]
    destination_account_id: StrictStr = Field(min_length=1, max_length=128)


class GoalFundsReleaseWithFeeCommandParameters(_GoalFundsTransferWithFeeArguments):
    action: Literal["release"]
    destination_account_id: StrictStr = Field(min_length=1, max_length=128)


def _funds_transfer_variant(value: Any) -> str:
    if isinstance(value, Mapping):
        payload = value
    elif isinstance(value, BaseModel):
        payload = value.model_dump()
    else:
        return "invalid"
    has_fee = (
        payload.get("fx_fee_amount") is not None
        or payload.get("fx_fee_currency") is not None
    )
    return f"{payload.get('action')}_{'fee' if has_fee else 'no_fee'}"


GoalFundsTransferVariant = Annotated[
    Annotated[GoalFundsContributeCommandParameters, Tag("contribute_no_fee")]
    | Annotated[
        GoalFundsContributeWithFeeCommandParameters,
        Tag("contribute_fee"),
    ]
    | Annotated[GoalFundsReleaseCommandParameters, Tag("release_no_fee")]
    | Annotated[
        GoalFundsReleaseWithFeeCommandParameters,
        Tag("release_fee"),
    ],
    Discriminator(_funds_transfer_variant),
]


class GoalFundsTransferCommandParameters(RootModel[GoalFundsTransferVariant]):
    """Action-and-fee-shape-discriminated Goal funds transfer arguments."""


class _GoalArchiveFxOverrideArguments(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    executed_fx_rate: GoalDecimal | None = Field(default=None, gt=0)


class GoalArchiveSettlementOverrideArguments(_GoalArchiveFxOverrideArguments):
    settled_amount: GoalDecimal = Field(gt=0)


class GoalArchiveRateOverrideArguments(_GoalArchiveFxOverrideArguments):
    executed_fx_rate: GoalDecimal = Field(gt=0)


def _archive_fx_override_variant(value: Any) -> str:
    if isinstance(value, Mapping):
        payload = value
    elif isinstance(value, BaseModel):
        payload = value.model_dump()
    else:
        return "invalid"
    return "settlement" if payload.get("settled_amount") is not None else "rate"


GoalArchiveFxOverrideVariant = Annotated[
    Annotated[GoalArchiveSettlementOverrideArguments, Tag("settlement")]
    | Annotated[GoalArchiveRateOverrideArguments, Tag("rate")],
    Discriminator(_archive_fx_override_variant),
]


class GoalArchiveFxOverrideArguments(RootModel[GoalArchiveFxOverrideVariant]):
    """Structurally complete FX settlement override."""


class GoalArchiveCommandParameters(_GoalCommandParameters):
    goal_id: StrictStr = Field(min_length=1, max_length=128)
    replacement_account_ids: dict[StrictStr, StrictStr] = Field(
        default_factory=dict,
        description=(
            "Source-id to replacement real destination asset-account mapping."
        ),
    )
    fx_overrides: dict[StrictStr, GoalArchiveFxOverrideArguments] = Field(
        default_factory=dict,
        description="Source-id or original-account-id keyed FX settlements.",
    )

    @model_validator(mode="after")
    def validate_mapping_keys(self) -> GoalArchiveCommandParameters:
        for mapping in (self.replacement_account_ids, self.fx_overrides):
            if any(not str(key).strip() for key in mapping):
                raise ValueError("Goal archive mapping keys cannot be blank")
        if any(
            not str(value).strip() for value in self.replacement_account_ids.values()
        ):
            raise ValueError("replacement account ids cannot be blank")
        return self


GoalCommandParameters = (
    GoalDefinitionCommandParameters
    | GoalLifecycleCommandParameters
    | GoalFundingBindingCommandParameters
    | GoalFundsTransferCommandParameters
    | GoalArchiveCommandParameters
)


