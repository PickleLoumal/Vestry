"""Typed Chat boundary for the canonical Goal read tools."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date
from typing import Annotated, Any, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import (
    BaseModel,
    ConfigDict,
    Discriminator,
    Field,
    RootModel,
    StrictStr,
    Tag,
    field_validator,
    model_validator,
)
from pydantic_core import to_jsonable_python

from vestry.application.services.goal_assessment import (
    validate_goal_health_series_query,
)
from vestry.attribution.scope import canonical_scope_payload, scope_fingerprint
from vestry.domain.financial_metrics import assert_finite_numbers
from vestry.presentation.schemas.goals import (
    GoalDecimal,
    GoalDefinitionInput,
    GoalFactorCatalogItem,
    GoalFreshness,
    GoalHealthCounts,
    GoalHealthSeriesResponse,
    GoalHealthSeriesScopePayload,
    GoalResponse,
)

GoalReadToolName = Literal[
    "goal_portfolio_read",
    "goal_definition_read",
    "goal_factor_catalog_read",
    "goal_health_series_read",
]


class GoalPortfolioQueryArguments(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    lifecycle_states: list[Literal["draft", "active", "paused", "archived"]] = Field(
        default_factory=lambda: ["active", "paused"],
        min_length=1,
        max_length=4,
        description=("Exact lifecycle states to read; defaults to active and paused."),
        json_schema_extra={
            "uniqueItems": True,
            "default": ["active", "paused"],
        },
    )

    @field_validator("lifecycle_states")
    @classmethod
    def validate_unique_lifecycle_states(
        cls,
        value: list[str],
    ) -> list[str]:
        if len(set(value)) != len(value):
            raise ValueError("lifecycle_states must be unique")
        return value


class GoalDefinitionQueryArguments(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    goal_id: StrictStr = Field(min_length=1, description="Goal identifier to read.")


class GoalFactorCatalogQueryArguments(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")


class GoalHealthSeriesQueryArguments(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    goal_ids: list[StrictStr] = Field(
        min_length=1,
        max_length=50,
        description="Ordered unique Goal identifiers to read.",
        json_schema_extra={"uniqueItems": True},
    )
    factor_keys: list[StrictStr] | None = Field(
        default=None,
        min_length=1,
        max_length=12,
        description="Optional unique exact catalog keys; omit for all factors.",
        json_schema_extra={"uniqueItems": True},
    )
    start_date: date = Field(
        strict=False,
        description="Inclusive series start date in YYYY-MM-DD form.",
    )
    end_date: date = Field(
        strict=False,
        description="Inclusive series end date in YYYY-MM-DD form.",
    )
    include_partial: bool = Field(
        default=True,
        description="Include the current explicitly partial period.",
    )

    @field_validator("goal_ids")
    @classmethod
    def validate_unique_goal_ids(cls, value: list[str]) -> list[str]:
        if len(set(value)) != len(value):
            raise ValueError("goal_ids must be unique")
        return value

    @field_validator("factor_keys")
    @classmethod
    def validate_unique_factor_keys(
        cls,
        value: list[str] | None,
    ) -> list[str] | None:
        if value is not None and len(set(value)) != len(value):
            raise ValueError("factor_keys must be unique")
        return value

    @model_validator(mode="after")
    def validate_canonical_query(self) -> GoalHealthSeriesQueryArguments:
        normalized_goal_ids, normalized_factor_keys = validate_goal_health_series_query(
            goal_ids=self.goal_ids,
            factor_keys=self.factor_keys,
            start_date=self.start_date,
            end_date=self.end_date,
        )
        self.goal_ids = list(normalized_goal_ids)
        self.factor_keys = (
            list(normalized_factor_keys) if self.factor_keys is not None else None
        )
        return self


GoalToolQueryArguments = (
    GoalPortfolioQueryArguments
    | GoalDefinitionQueryArguments
    | GoalFactorCatalogQueryArguments
    | GoalHealthSeriesQueryArguments
)


class _GoalProposalArguments(BaseModel):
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


class _GoalDefinitionProposalArguments(_GoalProposalArguments):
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


class GoalDefinitionCreateProposalArguments(_GoalDefinitionProposalArguments):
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


class GoalDefinitionReviseProposalArguments(_GoalDefinitionProposalArguments):
    action: Literal["revise"]
    goal_id: StrictStr = Field(min_length=1, max_length=128)


class GoalDefinitionProposalArguments(
    RootModel[
        Annotated[
            GoalDefinitionCreateProposalArguments
            | GoalDefinitionReviseProposalArguments,
            Field(discriminator="action"),
        ]
    ]
):
    """Action-discriminated Goal definition proposal arguments."""


class GoalLifecycleProposalArguments(_GoalProposalArguments):
    goal_id: StrictStr = Field(min_length=1, max_length=128)
    to_state: Literal["active", "paused", "archived"]
    reason: StrictStr | None = Field(default=None, max_length=2000)


class _GoalFundingBindingProposalArguments(_GoalProposalArguments):
    goal_id: StrictStr = Field(min_length=1, max_length=128)


class _GoalExistingFundingProposalArguments(_GoalFundingBindingProposalArguments):
    funding_mode: Literal["existing"]
    existing_account_id: StrictStr = Field(min_length=1, max_length=128)
    include_account_balance: bool | None = None


class _GoalVirtualFundingProposalArguments(_GoalFundingBindingProposalArguments):
    funding_mode: Literal["virtual"]


class GoalFundingBindExistingProposalArguments(_GoalExistingFundingProposalArguments):
    action: Literal["bind"]


class GoalFundingBindVirtualProposalArguments(_GoalVirtualFundingProposalArguments):
    action: Literal["bind"]


class GoalFundingRebindExistingProposalArguments(_GoalExistingFundingProposalArguments):
    action: Literal["rebind"]
    reason: StrictStr | None = Field(default=None, max_length=1000)
    funds_disposition: Literal["transfer", "return"]


class GoalFundingRebindVirtualProposalArguments(_GoalVirtualFundingProposalArguments):
    action: Literal["rebind"]
    reason: StrictStr | None = Field(default=None, max_length=1000)
    funds_disposition: Literal["transfer", "return"]


class GoalFundingUnbindProposalArguments(_GoalFundingBindingProposalArguments):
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
    Annotated[GoalFundingBindExistingProposalArguments, Tag("bind_existing")]
    | Annotated[GoalFundingBindVirtualProposalArguments, Tag("bind_virtual")]
    | Annotated[
        GoalFundingRebindExistingProposalArguments,
        Tag("rebind_existing"),
    ]
    | Annotated[
        GoalFundingRebindVirtualProposalArguments,
        Tag("rebind_virtual"),
    ]
    | Annotated[GoalFundingUnbindProposalArguments, Tag("unbind")],
    Discriminator(_funding_binding_variant),
]


class GoalFundingBindingProposalArguments(RootModel[GoalFundingBindingVariant]):
    """Action-and-mode-discriminated funding-binding proposal arguments."""


class _GoalFundsTransferProposalArguments(_GoalProposalArguments):
    goal_id: StrictStr = Field(min_length=1, max_length=128)
    amount: GoalDecimal = Field(
        gt=0,
        description="Positive canonical decimal string in debited currency.",
    )
    settled_amount: GoalDecimal | None = Field(default=None, gt=0)
    executed_fx_rate: GoalDecimal | None = Field(default=None, gt=0)


class _GoalFundsTransferWithFeeArguments(_GoalFundsTransferProposalArguments):
    fx_fee_amount: GoalDecimal = Field(ge=0)
    fx_fee_currency: StrictStr = Field(min_length=3, max_length=3)


class GoalFundsContributeProposalArguments(_GoalFundsTransferProposalArguments):
    action: Literal["contribute"]
    source_account_id: StrictStr = Field(min_length=1, max_length=128)


class GoalFundsContributeWithFeeProposalArguments(_GoalFundsTransferWithFeeArguments):
    action: Literal["contribute"]
    source_account_id: StrictStr = Field(min_length=1, max_length=128)


class GoalFundsReleaseProposalArguments(_GoalFundsTransferProposalArguments):
    action: Literal["release"]
    destination_account_id: StrictStr = Field(min_length=1, max_length=128)


class GoalFundsReleaseWithFeeProposalArguments(_GoalFundsTransferWithFeeArguments):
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
    Annotated[GoalFundsContributeProposalArguments, Tag("contribute_no_fee")]
    | Annotated[
        GoalFundsContributeWithFeeProposalArguments,
        Tag("contribute_fee"),
    ]
    | Annotated[GoalFundsReleaseProposalArguments, Tag("release_no_fee")]
    | Annotated[
        GoalFundsReleaseWithFeeProposalArguments,
        Tag("release_fee"),
    ],
    Discriminator(_funds_transfer_variant),
]


class GoalFundsTransferProposalArguments(RootModel[GoalFundsTransferVariant]):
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


class GoalArchiveProposalArguments(_GoalProposalArguments):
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
    def validate_mapping_keys(self) -> GoalArchiveProposalArguments:
        for mapping in (self.replacement_account_ids, self.fx_overrides):
            if any(not str(key).strip() for key in mapping):
                raise ValueError("Goal archive mapping keys cannot be blank")
        if any(
            not str(value).strip() for value in self.replacement_account_ids.values()
        ):
            raise ValueError("replacement account ids cannot be blank")
        return self


GoalProposalArguments = (
    GoalDefinitionProposalArguments
    | GoalLifecycleProposalArguments
    | GoalFundingBindingProposalArguments
    | GoalFundsTransferProposalArguments
    | GoalArchiveProposalArguments
)


class GoalToolQueryScope(BaseModel):
    """Identity of one Goal read against the active ledger."""

    model_config = ConfigDict(strict=True, extra="forbid")

    ledger_id: str = Field(min_length=1)
    entity_scope: str = Field(pattern=r"^ledger:.+")
    tool_name: GoalReadToolName
    as_of: str = Field(min_length=1)
    timezone: str = Field(min_length=1)
    reporting_currency: str = Field(pattern=r"^[A-Z]{3}$")
    goal_id: str | None = None
    goal_ids: list[str] | None = None
    start_date: str | None = None
    end_date: str | None = None
    arguments: GoalToolQueryArguments
    scope_fingerprint: str = Field(pattern=r"^[a-f0-9]{64}$")

    @model_validator(mode="before")
    @classmethod
    def parse_tool_arguments(cls, value: Any) -> Any:
        if not isinstance(value, dict):
            return value
        tool_name = value.get("tool_name")
        arguments = value.get("arguments")
        model = _ARGUMENT_MODELS.get(str(tool_name))
        if model is None:
            return value
        return {**value, "arguments": model.model_validate(arguments)}

    @model_validator(mode="after")
    def validate_identity(self) -> GoalToolQueryScope:
        if self.entity_scope != f"ledger:{self.ledger_id}":
            raise ValueError("Goal query scope ledger identity mismatch")
        if self.tool_name == "goal_definition_read" and not self.goal_id:
            raise ValueError("Goal definition scope requires goal_id")
        if self.tool_name == "goal_health_series_read" and not self.goal_ids:
            raise ValueError("Goal health-series scope requires goal_ids")
        expected_arguments_type = {
            "goal_portfolio_read": GoalPortfolioQueryArguments,
            "goal_definition_read": GoalDefinitionQueryArguments,
            "goal_factor_catalog_read": GoalFactorCatalogQueryArguments,
            "goal_health_series_read": GoalHealthSeriesQueryArguments,
        }[self.tool_name]
        if not isinstance(self.arguments, expected_arguments_type):
            raise ValueError("Goal query arguments do not match the tool contract")
        if (
            isinstance(self.arguments, GoalDefinitionQueryArguments)
            and self.arguments.goal_id != self.goal_id
        ):
            raise ValueError("Goal definition arguments and scope identity differ")
        if isinstance(self.arguments, GoalHealthSeriesQueryArguments):
            if self.arguments.goal_ids != self.goal_ids:
                raise ValueError(
                    "Goal health-series arguments and scope identity differ"
                )
            if self.arguments.start_date.isoformat() != self.start_date:
                raise ValueError("Goal health-series start date identity differs")
            if self.arguments.end_date.isoformat() != self.end_date:
                raise ValueError("Goal health-series end date identity differs")
        parsed_as_of = date.fromisoformat(self.as_of)
        parsed_start = date.fromisoformat(self.start_date) if self.start_date else None
        parsed_end = date.fromisoformat(self.end_date) if self.end_date else None
        if (
            parsed_start is not None
            and parsed_end is not None
            and parsed_start > parsed_end
        ):
            raise ValueError("Goal query scope window is inverted")
        if parsed_end is not None and parsed_end > parsed_as_of:
            raise ValueError("Goal query scope end_date exceeds as_of")
        try:
            ZoneInfo(self.timezone)
        except ZoneInfoNotFoundError as exc:
            raise ValueError("Goal query scope timezone is invalid") from exc
        expected = scope_fingerprint(
            self.model_dump(mode="json", exclude={"scope_fingerprint"})
        )
        if self.scope_fingerprint != expected:
            raise ValueError("Goal query scope fingerprint mismatch")
        return self


class _GoalToolResult(BaseModel):
    model_config = ConfigDict(strict=False, extra="forbid")

    tool_name: GoalReadToolName
    availability: Literal["available", "partial", "unavailable"]
    query_scope: GoalToolQueryScope
    summary_text: str = Field(min_length=1)

    @model_validator(mode="after")
    def validate_scope(self) -> _GoalToolResult:
        if self.tool_name != self.query_scope.tool_name:
            raise ValueError("Goal result tool identity mismatch")
        return self


class GoalPortfolioToolResult(_GoalToolResult):
    tool_name: Literal["goal_portfolio_read"]
    goals: list[GoalResponse]
    total: int = Field(ge=0)
    health_goal_total: int = Field(ge=0)
    health_counts: GoalHealthCounts
    as_of: date
    freshness: GoalFreshness

    @model_validator(mode="after")
    def validate_total(self) -> GoalPortfolioToolResult:
        if self.total != len(self.goals):
            raise ValueError("Goal portfolio total does not match returned Goals")
        arguments = self.query_scope.arguments
        if not isinstance(arguments, GoalPortfolioQueryArguments):
            raise ValueError("Goal portfolio query arguments are invalid")
        requested_states = set(arguments.lifecycle_states)
        if any(goal.lifecycle_state not in requested_states for goal in self.goals):
            raise ValueError(
                "Goal portfolio contains lifecycle states outside the query scope"
            )
        assessed = [goal for goal in self.goals if goal.assessment is not None]
        if self.health_goal_total != len(assessed):
            raise ValueError(
                "Goal portfolio health total does not match assessed Goals"
            )
        expected_counts = {
            "healthy": 0,
            "at_risk": 0,
            "critical": 0,
            "unknown": 0,
        }
        for goal in assessed:
            assessment = goal.assessment
            assert assessment is not None
            expected_counts[assessment.health.value] += 1
        if self.health_counts.model_dump(mode="json") != expected_counts:
            raise ValueError("Goal portfolio health counts do not match assessed Goals")
        return self


class GoalDefinitionToolResult(_GoalToolResult):
    tool_name: Literal["goal_definition_read"]
    goal: GoalResponse | None
    found: bool

    @model_validator(mode="after")
    def validate_found(self) -> GoalDefinitionToolResult:
        if self.found != (self.goal is not None):
            raise ValueError("Goal definition found state does not match payload")
        if self.found and self.availability == "unavailable":
            raise ValueError("A found Goal cannot be unavailable")
        if not self.found and self.availability != "available":
            raise ValueError("A completed Goal lookup with no match must be available")
        if self.goal is not None and self.goal.id != self.query_scope.goal_id:
            raise ValueError("Goal definition identity differs from query scope")
        return self


class GoalFactorCatalogToolResult(_GoalToolResult):
    tool_name: Literal["goal_factor_catalog_read"]
    catalog_version: str = Field(min_length=1)
    factors: list[GoalFactorCatalogItem]
    count: int = Field(ge=0)

    @model_validator(mode="after")
    def validate_count(self) -> GoalFactorCatalogToolResult:
        if self.count != len(self.factors):
            raise ValueError(
                "Goal factor catalog count does not match returned factors"
            )
        return self


class GoalHealthSeriesToolResult(_GoalToolResult):
    tool_name: Literal["goal_health_series_read"]
    series: list[GoalHealthSeriesResponse]
    grain: Literal["month"]
    scope_payload: GoalHealthSeriesScopePayload
    scope_fingerprint: str = Field(pattern=r"^[a-f0-9]{64}$")
    as_of: date
    freshness: GoalFreshness

    @model_validator(mode="after")
    def validate_goal_identities(self) -> GoalHealthSeriesToolResult:
        returned = [item.goal_id for item in self.series]
        if returned != self.query_scope.goal_ids:
            raise ValueError("Goal health-series identities differ from query scope")
        arguments = self.query_scope.arguments
        if not isinstance(arguments, GoalHealthSeriesQueryArguments):
            raise ValueError("Goal health-series query arguments are invalid")
        producer = self.scope_payload
        expected_factor_keys = arguments.factor_keys or []
        expected_scope = {
            "ledger_id": self.query_scope.ledger_id,
            "goal_ids": arguments.goal_ids,
            "factor_keys": expected_factor_keys,
            "start_date": arguments.start_date.isoformat(),
            "end_date": arguments.end_date.isoformat(),
            "as_of": self.query_scope.as_of,
            "include_partial": arguments.include_partial,
            "grain": self.grain,
            "reporting_currency": self.query_scope.reporting_currency,
            "timezone": self.query_scope.timezone,
        }
        actual_scope = {
            "ledger_id": producer.ledger_id,
            "goal_ids": producer.goal_ids,
            "factor_keys": producer.factor_keys,
            "start_date": producer.start_date.isoformat(),
            "end_date": producer.end_date.isoformat(),
            "as_of": producer.as_of.isoformat(),
            "include_partial": producer.include_partial,
            "grain": producer.grain,
            "reporting_currency": producer.reporting_currency,
            "timezone": producer.timezone,
        }
        if actual_scope != expected_scope:
            raise ValueError(
                "Goal health-series producer scope differs from query scope"
            )
        if self.as_of != producer.as_of:
            raise ValueError(
                "Goal health-series result as_of differs from producer scope"
            )
        expected = scope_fingerprint(self.scope_payload.model_dump(mode="json"))
        if self.scope_fingerprint != expected:
            raise ValueError("Goal health-series producer scope fingerprint mismatch")
        return self


class GoalPortfolioMaterializedToolResult(GoalPortfolioToolResult):
    evidence: list[dict[str, Any]]
    summary: str = Field(min_length=1)


class GoalDefinitionMaterializedToolResult(GoalDefinitionToolResult):
    evidence: list[dict[str, Any]]
    summary: str = Field(min_length=1)


class GoalFactorCatalogMaterializedToolResult(GoalFactorCatalogToolResult):
    evidence: list[dict[str, Any]]
    summary: str = Field(min_length=1)


class GoalHealthSeriesMaterializedToolResult(GoalHealthSeriesToolResult):
    evidence: list[dict[str, Any]]
    summary: str = Field(min_length=1)


_RESULT_MODELS: dict[str, type[_GoalToolResult]] = {
    "goal_portfolio_read": GoalPortfolioToolResult,
    "goal_definition_read": GoalDefinitionToolResult,
    "goal_factor_catalog_read": GoalFactorCatalogToolResult,
    "goal_health_series_read": GoalHealthSeriesToolResult,
}

_MATERIALIZED_RESULT_MODELS: dict[str, type[_GoalToolResult]] = {
    "goal_portfolio_read": GoalPortfolioMaterializedToolResult,
    "goal_definition_read": GoalDefinitionMaterializedToolResult,
    "goal_factor_catalog_read": GoalFactorCatalogMaterializedToolResult,
    "goal_health_series_read": GoalHealthSeriesMaterializedToolResult,
}

_ARGUMENT_MODELS: dict[str, type[BaseModel]] = {
    "goal_portfolio_read": GoalPortfolioQueryArguments,
    "goal_definition_read": GoalDefinitionQueryArguments,
    "goal_factor_catalog_read": GoalFactorCatalogQueryArguments,
    "goal_health_series_read": GoalHealthSeriesQueryArguments,
}

_PROPOSAL_ARGUMENT_MODELS: dict[str, type[BaseModel]] = {
    "propose_goal_definition_change": GoalDefinitionProposalArguments,
    "propose_goal_lifecycle_transition": GoalLifecycleProposalArguments,
    "propose_goal_funding_binding_change": GoalFundingBindingProposalArguments,
    "propose_goal_funds_transfer": GoalFundsTransferProposalArguments,
    "propose_goal_archive": GoalArchiveProposalArguments,
}


def _canonical_json_schema(schema: dict[str, Any]) -> dict[str, Any]:
    """Inline Pydantic refs while preserving canonical JSON Schema unions."""

    definitions = dict(schema.get("$defs") or {})

    def normalize(value: Any, *, union_variant: bool = False) -> Any:
        if isinstance(value, list):
            return [normalize(item, union_variant=union_variant) for item in value]
        if not isinstance(value, dict):
            return value
        reference = value.get("$ref")
        if isinstance(reference, str) and reference.startswith("#/$defs/"):
            definition_name = reference.rsplit("/", 1)[-1]
            resolved = definitions.get(definition_name)
            if not isinstance(resolved, dict):
                raise ValueError(f"Unresolved Goal tool schema ref: {reference}")
            return normalize(
                {**resolved, **{k: v for k, v in value.items() if k != "$ref"}},
                union_variant=union_variant,
            )
        normalized: dict[str, Any] = {}
        for key, item in value.items():
            if key == "$defs":
                continue
            if key == "discriminator":
                continue
            if key == "oneOf" and isinstance(item, list):
                normalized["anyOf"] = [
                    normalize(variant, union_variant=True) for variant in item
                ]
                continue
            if key == "const" and union_variant:
                normalized["enum"] = [item]
                continue
            # JSON Schema's title annotation is a string. A property named
            # "title" maps to its own schema object and must remain callable.
            if key == "title" and isinstance(item, str):
                continue
            normalized[key] = normalize(item, union_variant=union_variant)
        return normalized

    result = normalize(schema)
    if not isinstance(result, dict):
        raise TypeError("Goal tool schema must be an object")
    variants = result.get("anyOf")
    if (
        result.get("type") is None
        and isinstance(variants, list)
        and variants
        and all(
            isinstance(variant, dict) and variant.get("type") == "object"
            for variant in variants
        )
    ):
        # Function parameters are always a JSON object on provider APIs. Keep
        # the discriminated union constraints while declaring that root type.
        result["type"] = "object"
    if result.get("type") == "object" and "anyOf" not in result:
        result.setdefault("additionalProperties", False)
    return result


def goal_tool_input_schema(tool_name: str) -> dict[str, Any]:
    try:
        model = _ARGUMENT_MODELS[tool_name]
    except KeyError as exc:
        raise ValueError(f"Unsupported Goal read tool: {tool_name}") from exc
    return _canonical_json_schema(model.model_json_schema(mode="validation"))


def goal_proposal_input_schema(tool_name: str) -> dict[str, Any]:
    try:
        model = _PROPOSAL_ARGUMENT_MODELS[tool_name]
    except KeyError as exc:
        raise ValueError(f"Unsupported Goal proposal tool: {tool_name}") from exc
    return _canonical_json_schema(model.model_json_schema(mode="validation"))


def validate_goal_tool_arguments(
    tool_name: str,
    payload: Any,
) -> GoalToolQueryArguments:
    if not isinstance(payload, dict):
        raise TypeError("Goal tool arguments must be an object")
    try:
        model = _ARGUMENT_MODELS[tool_name]
    except KeyError as exc:
        raise ValueError(f"Unsupported Goal read tool: {tool_name}") from exc
    return model.model_validate(payload)


def validate_goal_proposal_arguments(
    tool_name: str,
    payload: Any,
) -> GoalProposalArguments:
    if not isinstance(payload, dict):
        raise TypeError("Goal proposal arguments must be an object")
    try:
        model = _PROPOSAL_ARGUMENT_MODELS[tool_name]
    except KeyError as exc:
        raise ValueError(f"Unsupported Goal proposal tool: {tool_name}") from exc
    return model.model_validate(payload)


def goal_tool_output_schema(tool_name: str) -> dict[str, Any]:
    try:
        model = _RESULT_MODELS[tool_name]
    except KeyError as exc:
        raise ValueError(f"Unsupported Goal read tool: {tool_name}") from exc
    return model.model_json_schema()


def goal_tool_materialized_output_schema(tool_name: str) -> dict[str, Any]:
    try:
        model = _MATERIALIZED_RESULT_MODELS[tool_name]
    except KeyError as exc:
        raise ValueError(f"Unsupported Goal read tool: {tool_name}") from exc
    return model.model_json_schema()


def validate_goal_tool_result(tool_name: str, payload: Any) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise TypeError("Goal tool result must be an object")
    assert_finite_numbers(payload, path="result")
    try:
        model = _RESULT_MODELS[tool_name]
    except KeyError as exc:
        raise ValueError(f"Unsupported Goal read tool: {tool_name}") from exc
    validated = model.model_validate(payload)
    return to_jsonable_python(
        validated.model_dump(mode="json"),
        temporal_mode="iso8601",
        timedelta_mode="iso8601",
    )


def validate_goal_materialized_tool_result(
    tool_name: str,
    payload: Any,
) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise TypeError("Materialized Goal tool result must be an object")
    assert_finite_numbers(payload, path="result")
    try:
        model = _MATERIALIZED_RESULT_MODELS[tool_name]
    except KeyError as exc:
        raise ValueError(f"Unsupported Goal read tool: {tool_name}") from exc
    validated = model.model_validate(payload)
    return to_jsonable_python(
        validated.model_dump(mode="json"),
        temporal_mode="iso8601",
        timedelta_mode="iso8601",
    )


def make_goal_query_scope(
    *,
    ledger_id: str,
    tool_name: GoalReadToolName,
    as_of: str,
    timezone: str,
    reporting_currency: str,
    arguments: GoalToolQueryArguments,
    goal_id: str | None = None,
    goal_ids: list[str] | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
) -> dict[str, Any]:
    payload = canonical_scope_payload(
        {
            "ledger_id": ledger_id,
            "entity_scope": f"ledger:{ledger_id}",
            "tool_name": tool_name,
            "as_of": as_of,
            "timezone": timezone,
            "reporting_currency": reporting_currency.upper(),
            "goal_id": goal_id,
            "goal_ids": goal_ids,
            "start_date": start_date,
            "end_date": end_date,
            "arguments": arguments.model_dump(mode="json"),
        }
    )
    payload["scope_fingerprint"] = scope_fingerprint(payload)
    return GoalToolQueryScope.model_validate(payload).model_dump(mode="json")


__all__ = [
    "GoalArchiveProposalArguments",
    "GoalDefinitionProposalArguments",
    "GoalFundingBindingProposalArguments",
    "GoalFundsTransferProposalArguments",
    "GoalLifecycleProposalArguments",
    "GoalToolQueryScope",
    "goal_proposal_input_schema",
    "goal_tool_input_schema",
    "goal_tool_materialized_output_schema",
    "goal_tool_output_schema",
    "make_goal_query_scope",
    "validate_goal_materialized_tool_result",
    "validate_goal_proposal_arguments",
    "validate_goal_tool_arguments",
    "validate_goal_tool_result",
]
