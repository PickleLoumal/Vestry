"""Public Goal domain contract."""

from __future__ import annotations

from datetime import date, datetime
from enum import StrEnum
from typing import Any, Literal, Self

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    model_validator,
)

from vestry.application.services.goal_command_contract import (
    GoalDecimal,
    GoalExpectedOperationalState,
)
from vestry.application.services.goal_funding_contract import (
    GoalArchiveFxOverride,
    GoalArchiveWriteCommand,
    GoalTransferWriteCommand,
)
from vestry.domain.goals import aggregate_goal_health
from vestry.ledger.currencies import (
    normalize_currency_code,
    validate_currency_amount_precision,
)


class GoalLifecycleState(StrEnum):
    DRAFT = "draft"
    ACTIVE = "active"
    PAUSED = "paused"
    ARCHIVED = "archived"


class GoalPriority(StrEnum):
    NONE = "none"
    URGENT = "urgent"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


class GoalFactorDirection(StrEnum):
    AT_LEAST = "at_least"
    AT_MOST = "at_most"


class GoalFactorRole(StrEnum):
    PRIMARY = "primary"
    SUPPORTING = "supporting"


class GoalHealthEffect(StrEnum):
    REQUIRED = "required"
    INFORMATIONAL = "informational"


class GoalHealth(StrEnum):
    HEALTHY = "healthy"
    AT_RISK = "at_risk"
    CRITICAL = "critical"
    UNKNOWN = "unknown"


class GoalCompleteness(StrEnum):
    COMPLETE = "complete"
    PARTIAL = "partial"
    NONE = "none"


class GoalDataAvailability(StrEnum):
    AVAILABLE = "available"
    PARTIAL = "partial"
    UNAVAILABLE = "unavailable"


class GoalFundingMode(StrEnum):
    EXISTING = "existing"
    VIRTUAL = "virtual"


class GoalFundingStatus(StrEnum):
    OPEN_ENDED = "open_ended"
    BELOW_TARGET = "below_target"
    FUNDED = "funded"


class GoalFreshnessStatus(StrEnum):
    FRESH = "fresh"
    STALE = "stale"


class GoalAssessmentOrigin(StrEnum):
    LIVE = "live"
    CLOSED_PERIOD_SNAPSHOT = "closed_period_snapshot"


class GoalPeriodState(StrEnum):
    CLOSED = "closed"
    CURRENT_PARTIAL = "current_partial"


class GoalObservationValueKind(StrEnum):
    AS_OF_POSITION = "as_of_position"
    CLOSED_PERIOD_ACTUAL = "closed_period_actual"
    CURRENT_PERIOD_ACTUAL = "current_period_actual"
    # Persisted pre-v4 tool/proposal snapshots retain their original meaning.
    CURRENT_PERIOD_RUN_RATE = "current_period_run_rate"


class GoalObservationSpecialState(StrEnum):
    NOT_DEPLETING = "not_depleting"


class GoalObservationUnavailableReason(StrEnum):
    MISSING_FX_RATES = "missing_fx_rates"
    POSITION_BASIS_UNAVAILABLE = "position_basis_unavailable"
    CASHFLOW_BUCKETS_UNAVAILABLE = "cashflow_buckets_unavailable"
    NON_POSITIVE_INCOME = "non_positive_income"
    NON_POSITIVE_EXPENSE_BASIS = "non_positive_expense_basis"
    REPORTING_CURRENCY_MISMATCH = "reporting_currency_mismatch"


class GoalFreshness(BaseModel):
    model_config = ConfigDict(strict=False, extra="forbid")

    status: GoalFreshnessStatus
    as_of: date
    captured_at: datetime
    evaluator_version: str


class GoalFactorScope(BaseModel):
    model_config = ConfigDict(strict=False, extra="forbid")

    type: Literal["ledger"] = "ledger"


class GoalFactorWindow(BaseModel):
    model_config = ConfigDict(strict=False, extra="forbid")

    kind: Literal["current_position", "calendar_month", "trailing_months"]
    months: int | None = Field(default=None, ge=1, le=24)

    @model_validator(mode="after")
    def _validate_months(self) -> Self:
        if self.kind == "trailing_months" and self.months is None:
            raise ValueError("trailing_months requires months")
        if self.kind != "trailing_months" and self.months is not None:
            raise ValueError("months is valid only for trailing_months")
        return self


class GoalFactorRuleInput(BaseModel):
    model_config = ConfigDict(strict=False, extra="forbid")

    metric_key: str = Field(min_length=1, max_length=64)
    enabled: bool = True
    scope: GoalFactorScope = Field(default_factory=GoalFactorScope)
    window: GoalFactorWindow
    presentation_role: GoalFactorRole = GoalFactorRole.SUPPORTING
    health_effect: GoalHealthEffect = GoalHealthEffect.REQUIRED
    direction: GoalFactorDirection
    healthy_boundary: GoalDecimal = Field(max_digits=24, decimal_places=6)
    critical_boundary: GoalDecimal = Field(max_digits=24, decimal_places=6)


class GoalFactorRuleResponse(GoalFactorRuleInput):
    id: str
    identity_key: str
    label: str
    unit: str
    position: int


class GoalFundingPlanInput(BaseModel):
    """Revisioned funding intent; account binding is an operational command."""

    model_config = ConfigDict(strict=False, extra="forbid")

    currency: str = Field(min_length=3, max_length=3)
    target_amount: GoalDecimal | None = Field(
        default=None,
        gt=0,
        max_digits=24,
        decimal_places=4,
    )

    start_date: date | None = Field(
        default=None,
        description="Start of the contribution plan; this does not schedule transfers.",
    )
    target_date: date | None = Field(
        default=None, description="Deadline for the funding target."
    )
    monthly_contribution: GoalDecimal | None = Field(
        default=None, gt=0, max_digits=24, decimal_places=4
    )

    @model_validator(mode="after")
    def _normalize_currency(self) -> Self:
        self.currency = normalize_currency_code(self.currency)
        if self.target_amount is not None:
            self.target_amount = validate_currency_amount_precision(
                self.target_amount,
                self.currency,
            )
        schedule = (self.start_date, self.target_date, self.monthly_contribution)
        if any(value is not None for value in schedule):
            if any(value is None for value in schedule) or self.target_amount is None:
                raise ValueError(
                    "A contribution plan requires start_date, target_date, "
                    "monthly_contribution and target_amount"
                )
            if self.target_date <= self.start_date:
                raise ValueError("target_date must be after start_date")
            self.monthly_contribution = validate_currency_amount_precision(
                self.monthly_contribution, self.currency
            )
        return self


class _GoalFundingBindingRequestBase(BaseModel):
    model_config = ConfigDict(strict=False, extra="forbid")

    funding_mode: GoalFundingMode
    existing_account_id: str | None = Field(default=None, max_length=128)
    include_account_balance: bool | None = None
    expected_state: GoalExpectedOperationalState
    idempotency_key: str = Field(min_length=8, max_length=255)

    @model_validator(mode="after")
    def _validate_funding_mode(self) -> Self:
        if self.funding_mode == GoalFundingMode.EXISTING:
            if not (self.existing_account_id or "").strip():
                raise ValueError("existing_account_id is required for existing funding")
        else:
            if self.existing_account_id is not None:
                raise ValueError("existing_account_id is invalid for virtual funding")
            if self.include_account_balance not in {None, False}:
                raise ValueError(
                    "include_account_balance is invalid for virtual funding"
                )
        return self


class GoalFundingBindRequest(_GoalFundingBindingRequestBase):
    @model_validator(mode="after")
    def _require_no_binding_revision(self) -> Self:
        if self.expected_state.funding_binding_revision is not None:
            raise ValueError("Funding bind requires no active binding revision")
        return self


class GoalFundingRebindRequest(_GoalFundingBindingRequestBase):
    reason: str | None = Field(default=None, max_length=1000)
    funds_disposition: Literal["transfer", "return"]
    expected_funding_source_revision: str = Field(min_length=1, max_length=128)

    @model_validator(mode="after")
    def _require_binding_revision(self) -> Self:
        if self.expected_state.funding_binding_revision is None:
            raise ValueError("Funding rebind requires an active binding revision")
        return self


class GoalFundingUnbindRequest(BaseModel):
    model_config = ConfigDict(strict=False, extra="forbid")

    reason: str | None = Field(default=None, max_length=1000)
    expected_state: GoalExpectedOperationalState
    idempotency_key: str = Field(min_length=8, max_length=255)

    @model_validator(mode="after")
    def _require_binding_revision(self) -> Self:
        if self.expected_state.funding_binding_revision is None:
            raise ValueError("Funding unbind requires an active binding revision")
        return self


class GoalFundingBalanceInclusionRequest(BaseModel):
    model_config = ConfigDict(strict=False, extra="forbid")

    include_account_balance: bool
    expected_state: GoalExpectedOperationalState
    idempotency_key: str = Field(min_length=8, max_length=255)

    @model_validator(mode="after")
    def _require_binding_revision(self) -> Self:
        if self.expected_state.funding_binding_revision is None:
            raise ValueError(
                "Balance inclusion change requires an active binding revision"
            )
        return self


class GoalFundingBindingPreviewRequest(BaseModel):
    model_config = ConfigDict(strict=False, extra="forbid")

    action: Literal["bind", "rebind", "unbind"]
    funding_mode: GoalFundingMode | None = None
    existing_account_id: str | None = Field(default=None, max_length=128)
    include_account_balance: bool | None = None
    funds_disposition: Literal["transfer", "return"] | None = None

    @model_validator(mode="after")
    def _validate_funding_mode(self) -> Self:
        if self.action == "unbind":
            if (
                self.funding_mode is not None
                or self.existing_account_id is not None
                or self.include_account_balance is not None
                or self.funds_disposition is not None
            ):
                raise ValueError(
                    "Funding unbind preview does not accept a replacement binding"
                )
            return self
        if self.funding_mode is None:
            raise ValueError("funding_mode is required for bind and rebind")
        if self.funding_mode == GoalFundingMode.EXISTING:
            if not (self.existing_account_id or "").strip():
                raise ValueError("existing_account_id is required for existing funding")
        elif self.existing_account_id is not None:
            raise ValueError("existing_account_id is invalid for virtual funding")
        if (
            self.funding_mode == GoalFundingMode.VIRTUAL
            and self.include_account_balance
        ):
            raise ValueError("include_account_balance is invalid for virtual funding")
        if self.action == "rebind" and self.funds_disposition is None:
            raise ValueError("funds_disposition is required for funding rebind")
        if self.action == "bind" and self.funds_disposition is not None:
            raise ValueError("funds_disposition is invalid for initial funding bind")
        return self


class GoalDefinitionInput(BaseModel):
    model_config = ConfigDict(strict=False, extra="forbid")

    title: str = Field(min_length=1, max_length=255)
    purpose: str | None = Field(default=None, max_length=2000)
    priority: GoalPriority = GoalPriority.NONE
    effective_from: date
    factors: list[GoalFactorRuleInput] = Field(default_factory=list, max_length=12)
    funding_plan: GoalFundingPlanInput | None = None

    @model_validator(mode="after")
    def _validate_definition(self) -> Self:
        if not self.factors and self.funding_plan is None:
            raise ValueError("A Goal requires at least one factor or a funding plan")
        enabled_factors = [factor for factor in self.factors if factor.enabled]
        primary_count = sum(
            factor.presentation_role == GoalFactorRole.PRIMARY
            for factor in enabled_factors
        )
        if enabled_factors and primary_count != 1:
            raise ValueError(
                "Factor-backed Goals require exactly one enabled primary "
                "presentation factor"
            )
        if enabled_factors and not any(
            factor.health_effect == GoalHealthEffect.REQUIRED
            for factor in enabled_factors
        ):
            raise ValueError(
                "Factor-backed Goals require at least one enabled required factor"
            )
        if not enabled_factors and self.funding_plan is None:
            raise ValueError("A Goal requires enabled factors or a funding plan")
        identities = [
            (
                factor.metric_key,
                factor.scope.type,
                factor.window.kind,
                factor.window.months,
            )
            for factor in self.factors
        ]
        if len(set(identities)) != len(identities):
            raise ValueError(
                "A Goal definition cannot repeat the same factor and window"
            )
        return self


class GoalCreateRequest(BaseModel):
    model_config = ConfigDict(strict=False, extra="forbid")

    idempotency_key: str = Field(min_length=8, max_length=255)
    definition: GoalDefinitionInput


class GoalDefinitionRevisionRequest(BaseModel):
    model_config = ConfigDict(strict=False, extra="forbid")

    idempotency_key: str = Field(min_length=8, max_length=255)
    expected_state: GoalExpectedOperationalState
    definition: GoalDefinitionInput


class GoalLifecycleTransitionRequest(BaseModel):
    model_config = ConfigDict(strict=False, extra="forbid")

    to_state: GoalLifecycleState
    reason: str | None = Field(default=None, max_length=1000)
    expected_state: GoalExpectedOperationalState
    idempotency_key: str = Field(min_length=8, max_length=255)


class GoalDefinitionResponse(BaseModel):
    model_config = ConfigDict(strict=False, extra="forbid")

    id: str
    revision_number: int
    title: str
    purpose: str | None = None
    priority: GoalPriority
    effective_from: date
    factors: list[GoalFactorRuleResponse]
    funding_plan: GoalFundingPlanInput | None = None
    metadata: dict[str, Any]
    recorded_at: datetime


class GoalObservationDerivation(BaseModel):
    model_config = ConfigDict(strict=False, extra="forbid")

    operation: str
    expression: str
    inputs: dict[str, GoalDecimal]
    evaluator_version: str


class GoalObservationScopePayload(BaseModel):
    model_config = ConfigDict(strict=False, extra="forbid")

    scope_kind: Literal["goal_factor_observation"]
    ledger_id: str
    metric_key: str
    unit: str
    reporting_currency: str
    scope: GoalFactorScope
    window: GoalFactorWindow
    window_start: date
    window_end: date
    period_state: GoalPeriodState
    evaluator_version: str


class GoalAssessmentScopeFactor(BaseModel):
    model_config = ConfigDict(strict=False, extra="forbid")

    factor_rule_id: str
    identity_key: str
    unit: str
    healthy_boundary: GoalDecimal
    critical_boundary: GoalDecimal
    direction: GoalFactorDirection
    health_effect: GoalHealthEffect


class GoalAssessmentScopePayload(BaseModel):
    model_config = ConfigDict(strict=False, extra="forbid")

    scope_kind: Literal["goal_assessment"]
    ledger_id: str
    goal_id: str
    definition_revision_id: str
    period_end: date
    period_state: GoalPeriodState
    evaluator_version: str
    factor_rules: list[GoalAssessmentScopeFactor]


class GoalHealthSeriesScopePayload(BaseModel):
    model_config = ConfigDict(strict=False, extra="forbid")

    scope_kind: Literal["goal_health_series_batch"]
    ledger_id: str
    timezone: str
    reporting_currency: str
    goal_ids: list[str]
    factor_keys: list[str]
    start_date: date
    end_date: date
    as_of: date
    include_partial: bool
    grain: Literal["month"]
    evaluator_version: str


class GoalMetricSeriesScopePayload(BaseModel):
    model_config = ConfigDict(strict=False, extra="forbid")

    scope_kind: Literal["goal_metric_series"]
    ledger_id: str
    timezone: str
    reporting_currency: str
    goal_id: str
    factor_rule_ids: list[str]
    start_date: date
    end_date: date
    as_of: date
    include_partial: bool
    grain: Literal["month"]
    evaluator_version: str


class GoalFactorObservationResponse(BaseModel):
    model_config = ConfigDict(strict=False, extra="forbid")

    id: str | None = None
    metric_key: str
    window_start: date
    window_end: date
    canonical_value: GoalDecimal | None = None
    value_kind: GoalObservationValueKind
    special_state: GoalObservationSpecialState | None = None
    period_state: GoalPeriodState
    unit: str
    measure: str
    aggregation: str
    availability: GoalDataAvailability
    is_partial: bool
    unavailable_reason: GoalObservationUnavailableReason | None = None
    unavailable_details: GoalObservationUnavailableDetails | None = None
    source_kind: str
    source_record_key: str
    source_revision: str
    source_locator: str
    scope_payload: GoalObservationScopePayload
    scope_fingerprint: str
    evaluator_version: str
    calculated_at: datetime
    captured_at: datetime
    derivation: GoalObservationDerivation | None = None


class GoalMissingFxRate(BaseModel):
    model_config = ConfigDict(strict=False, extra="forbid")

    from_currency: str = Field(alias="from")
    to_currency: str = Field(alias="to")


class GoalObservationUnavailableDetails(BaseModel):
    model_config = ConfigDict(strict=False, extra="forbid")

    missing_fx_rates: list[GoalMissingFxRate] = Field(default_factory=list)
    basis_locator: str | None = None
    expected_currency: str | None = None
    actual_currency: str | None = None


class GoalFactorAssessmentResponse(BaseModel):
    model_config = ConfigDict(strict=False, extra="forbid")

    factor_rule_id: str
    metric_key: str
    label: str
    health: GoalHealth
    signed_gap: GoalDecimal | None = None
    shortfall_to_healthy: GoalDecimal | None = None
    normalized_margin: GoalDecimal | None = None
    observation: GoalFactorObservationResponse


class GoalHealthInputResponse(BaseModel):
    """Compact ordered inputs sufficient to replay aggregate Goal health."""

    model_config = ConfigDict(strict=False, extra="forbid")

    factor_rule_id: str
    metric_key: str
    health: GoalHealth
    health_effect: GoalHealthEffect
    availability: GoalDataAvailability
    is_partial: bool
    source_record_key: str
    source_revision: str


def _validate_goal_aggregate_contract(
    *,
    scope_payload: GoalAssessmentScopePayload,
    health_inputs: list[GoalHealthInputResponse],
    health: GoalHealth,
    completeness: GoalCompleteness,
    availability: GoalDataAvailability,
    weakest_factor_rule_id: str | None,
) -> None:
    scope_rules = scope_payload.factor_rules
    if [item.factor_rule_id for item in health_inputs] != [
        item.factor_rule_id for item in scope_rules
    ]:
        raise ValueError(
            "Goal health_inputs must preserve the complete assessment-scope order"
        )
    for health_input, scope_rule in zip(
        health_inputs,
        scope_rules,
        strict=True,
    ):
        if health_input.health_effect != scope_rule.health_effect:
            raise ValueError(
                "Goal health input effect differs from its assessment scope"
            )

    replay_health, replay_completeness, weakest_index = aggregate_goal_health(
        [(item.health.value, item.health_effect.value) for item in health_inputs]
    )
    if replay_completeness == "complete" and any(
        item.health_effect == GoalHealthEffect.REQUIRED
        and (item.is_partial or item.availability == GoalDataAvailability.PARTIAL)
        for item in health_inputs
    ):
        replay_completeness = "partial"
    replay_weakest = (
        health_inputs[weakest_index].factor_rule_id
        if weakest_index is not None
        else None
    )
    input_availability = [item.availability for item in health_inputs]
    if not input_availability or all(
        item == GoalDataAvailability.UNAVAILABLE for item in input_availability
    ):
        replay_availability = "unavailable"
    elif any(item != GoalDataAvailability.AVAILABLE for item in input_availability):
        replay_availability = "partial"
    else:
        replay_availability = "available"
    if health.value != replay_health:
        raise ValueError("Goal aggregate health is not replayable from health_inputs")
    if completeness.value != replay_completeness:
        raise ValueError(
            "Goal aggregate completeness is not replayable from health_inputs"
        )
    if availability.value != replay_availability:
        raise ValueError(
            "Goal aggregate availability is not replayable from health_inputs"
        )
    if weakest_factor_rule_id != replay_weakest:
        raise ValueError("Goal weakest factor is not replayable from health_inputs")


class GoalAssessmentResponse(BaseModel):
    model_config = ConfigDict(strict=False, extra="forbid")

    assessed_at: datetime
    data_as_of: date
    evaluator_version: str
    availability: GoalDataAvailability
    scope_payload: GoalAssessmentScopePayload
    scope_fingerprint: str
    health: GoalHealth
    completeness: GoalCompleteness
    weakest_factor_rule_id: str | None = None
    health_inputs: list[GoalHealthInputResponse]
    factors: list[GoalFactorAssessmentResponse]

    @model_validator(mode="after")
    def _validate_aggregate(self) -> Self:
        _validate_goal_aggregate_contract(
            scope_payload=self.scope_payload,
            health_inputs=self.health_inputs,
            health=self.health,
            completeness=self.completeness,
            availability=self.availability,
            weakest_factor_rule_id=self.weakest_factor_rule_id,
        )
        input_ids = {item.factor_rule_id for item in self.health_inputs}
        factor_ids = [item.factor_rule_id for item in self.factors]
        if len(factor_ids) != len(set(factor_ids)) or set(factor_ids) != input_ids:
            raise ValueError(
                "Current Goal assessment factors must match all health_inputs"
            )
        return self


class GoalFundingAccountResponse(BaseModel):
    model_config = ConfigDict(strict=False, extra="forbid")

    id: str
    name: str
    currency_code: str
    is_virtual: bool
    current_balance: GoalDecimal


class GoalFundingSourceResponse(BaseModel):
    model_config = ConfigDict(strict=False, extra="forbid")

    source_id: str
    account_id: str | None = None
    account_name: str
    contributed_amount: GoalDecimal
    outstanding_amount: GoalDecimal


class GoalFundingProgressScopePayload(BaseModel):
    model_config = ConfigDict(strict=False, extra="forbid")

    scope_kind: Literal["goal_funding_progress"]
    ledger_id: str
    goal_id: str
    definition_revision_id: str
    binding_revision: int
    funding_account_id: str
    currency: str
    as_of: date
    evaluator_version: str


class GoalFundingResponse(BaseModel):
    model_config = ConfigDict(strict=False, extra="forbid")

    binding_revision: int
    funding_mode: GoalFundingMode
    funding_account: GoalFundingAccountResponse
    current_amount: GoalDecimal
    attributed_amount: GoalDecimal
    include_account_balance: bool
    status: GoalFundingStatus
    source_breakdown: list[GoalFundingSourceResponse] = Field(default_factory=list)
    availability: GoalDataAvailability
    as_of: date
    captured_at: datetime
    source_record_key: str
    source_revision: str
    scope_payload: GoalFundingProgressScopePayload
    scope_fingerprint: str
    evaluator_version: str


class GoalFundingMovementResponse(BaseModel):
    model_config = ConfigDict(strict=False, extra="forbid")

    occurrence_key: str
    movement_kind: Literal["contribution", "release", "migration", "return"]
    binding_revision: int
    transaction_id: str
    date: date
    amount: GoalDecimal
    currency: str
    settled_amount: GoalDecimal
    settled_currency: str
    source_account_id: str
    source_account_name: str
    destination_account_id: str
    destination_account_name: str


class GoalFundingHistoryScopePayload(BaseModel):
    model_config = ConfigDict(strict=False, extra="forbid")

    scope_kind: Literal["goal_funding_history"]
    ledger_id: str
    goal_id: str
    as_of: date
    evaluator_version: str


class GoalFundingHistoryResponse(BaseModel):
    model_config = ConfigDict(strict=False, extra="forbid")

    goal_id: str
    movements: list[GoalFundingMovementResponse]
    availability: GoalDataAvailability
    as_of: date
    captured_at: datetime
    source_record_key: str
    source_revision: str
    scope_payload: GoalFundingHistoryScopePayload
    scope_fingerprint: str
    evaluator_version: str


class GoalResponse(BaseModel):
    model_config = ConfigDict(strict=False, extra="forbid")

    id: str
    lifecycle_state: GoalLifecycleState
    allowed_lifecycle_targets: list[GoalLifecycleState]
    definition: GoalDefinitionResponse
    assessment: GoalAssessmentResponse | None = None
    funding: GoalFundingResponse | None = None
    created_at: datetime
    updated_at: datetime


class GoalHealthCounts(BaseModel):
    model_config = ConfigDict(strict=False, extra="forbid")

    healthy: int = Field(ge=0)
    at_risk: int = Field(ge=0)
    critical: int = Field(ge=0)
    unknown: int = Field(ge=0)


class GoalPortfolioResponse(BaseModel):
    model_config = ConfigDict(strict=False, extra="forbid")

    goals: list[GoalResponse]
    total: int
    health_goal_total: int
    health_counts: GoalHealthCounts
    as_of: date
    freshness: GoalFreshness


class GoalMutationResponse(BaseModel):
    model_config = ConfigDict(strict=False, extra="forbid")

    success: bool
    goal: GoalResponse
    message: str
    command_receipt: GoalCommandReceiptResponse


class GoalCommandReceiptResponse(BaseModel):
    model_config = ConfigDict(strict=False, extra="forbid")

    idempotency_key: str
    command_kind: Literal[
        "create",
        "definition_revision",
        "lifecycle_transition",
        "funding_bind",
        "funding_rebind",
        "funding_unbind",
        "funding_balance_inclusion",
        "funded_archive",
    ]
    payload_fingerprint: str
    replayed: bool
    completed_at: datetime


class GoalHealthSeriesPoint(BaseModel):
    model_config = ConfigDict(strict=False, extra="forbid")

    snapshot_id: str | None = None
    origin: GoalAssessmentOrigin
    period_start: date
    period_end: date
    period_state: GoalPeriodState
    definition_revision_id: str
    definition_effective_from: date
    evaluator_version: str
    availability: GoalDataAvailability
    scope_payload: GoalAssessmentScopePayload
    scope_fingerprint: str
    source_revision: str
    captured_at: datetime
    health: GoalHealth
    completeness: GoalCompleteness
    weakest_factor_rule_id: str | None = None
    health_inputs: list[GoalHealthInputResponse]
    factor_rules: list[GoalFactorRuleResponse]
    factors: list[GoalFactorAssessmentResponse]

    @model_validator(mode="after")
    def _validate_aggregate(self) -> Self:
        _validate_goal_aggregate_contract(
            scope_payload=self.scope_payload,
            health_inputs=self.health_inputs,
            health=self.health,
            completeness=self.completeness,
            availability=self.availability,
            weakest_factor_rule_id=self.weakest_factor_rule_id,
        )
        input_ids = {item.factor_rule_id for item in self.health_inputs}
        rule_ids = [item.id for item in self.factor_rules]
        factor_ids = [item.factor_rule_id for item in self.factors]
        if len(rule_ids) != len(set(rule_ids)) or len(factor_ids) != len(
            set(factor_ids)
        ):
            raise ValueError("Goal health-series factor identities must be unique")
        if set(rule_ids) != set(factor_ids) or not set(rule_ids).issubset(input_ids):
            raise ValueError(
                "Goal health-series details must be a consistent health_inputs subset"
            )
        return self


class GoalHealthSeriesResponse(BaseModel):
    model_config = ConfigDict(strict=False, extra="forbid")

    goal_id: str
    title: str
    lifecycle_state: GoalLifecycleState
    priority: GoalPriority
    current_or_last_health: GoalHealth | None = None
    weakest_factor_rule_id: str | None = None
    point_count: int = Field(ge=0)
    points: list[GoalHealthSeriesPoint]

    @model_validator(mode="after")
    def _validate_point_count(self) -> Self:
        if self.point_count != len(self.points):
            raise ValueError("Goal health-series point count does not match points")
        return self


class GoalHealthSeriesBatchResponse(BaseModel):
    model_config = ConfigDict(strict=False, extra="forbid")

    series: list[GoalHealthSeriesResponse]
    grain: Literal["month"]
    scope_payload: GoalHealthSeriesScopePayload
    scope_fingerprint: str
    as_of: date
    freshness: GoalFreshness


class GoalMetricSeriesPoint(BaseModel):
    model_config = ConfigDict(strict=False, extra="forbid")

    period_end: date
    period_state: GoalPeriodState
    observation: GoalFactorObservationResponse


class GoalMetricFactorSeries(BaseModel):
    model_config = ConfigDict(strict=False, extra="forbid")

    factor_rule_id: str
    metric_key: str
    label: str
    unit: str
    points: list[GoalMetricSeriesPoint]


class GoalMetricSeriesResponse(BaseModel):
    model_config = ConfigDict(strict=False, extra="forbid")

    goal_id: str
    title: str
    series: list[GoalMetricFactorSeries]
    grain: Literal["month"]
    scope_payload: GoalMetricSeriesScopePayload
    scope_fingerprint: str
    as_of: date
    freshness: GoalFreshness


class GoalFactorCatalogItem(BaseModel):
    model_config = ConfigDict(strict=False, extra="forbid")

    key: str
    label: str
    unit_kind: Literal["reporting_currency", "percent", "months"]
    measure: Literal[
        "net_worth_amount",
        "liquid_assets_amount",
        "cash_flow_amount",
        "savings_rate_percent",
        "coverage_duration_months",
        "runway_duration_months",
    ]
    aggregation: Literal[
        "closing_position",
        "average_monthly_income",
        "average_monthly_expense",
        "average_monthly_net_cash_flow",
        "ratio_of_average_monthly_flows",
        "closing_liquid_assets_over_average_monthly_expense",
        "closing_liquid_assets_over_average_monthly_net_burn",
    ]
    direction: GoalFactorDirection
    supported_scopes: list[Literal["ledger"]]
    supported_windows: list[
        Literal["current_position", "calendar_month", "trailing_months"]
    ]
    historical_resolver: Literal[
        "ledger_position",
        "ledger_cashflow",
        "ledger_position_and_cashflow",
    ]
    partial_period_policy: Literal[
        "as_of_position", "current_month_actual", "current_month_run_rate"
    ]
    evaluator_version: str
    description: str


class GoalFactorCatalogResponse(BaseModel):
    model_config = ConfigDict(strict=False, extra="forbid")

    catalog_version: str
    factors: list[GoalFactorCatalogItem]


class GoalContributionRequest(BaseModel):
    model_config = ConfigDict(strict=False, extra="forbid")

    write_payload: GoalTransferWriteCommand
    idempotency_key: str = Field(min_length=8, max_length=255)

    @model_validator(mode="after")
    def _validate_direction(self) -> Self:
        if self.write_payload.direction != "contribution":
            raise ValueError("Contribution requires a contribution write payload")
        return self


class GoalContributionPreviewRequest(BaseModel):
    model_config = ConfigDict(strict=False, extra="forbid")

    source_account_id: str = Field(min_length=1, max_length=128)
    amount: GoalDecimal = Field(gt=0)
    settled_amount: GoalDecimal | None = Field(default=None, gt=0)
    executed_fx_rate: GoalDecimal | None = Field(default=None, gt=0)
    fx_fee_amount: GoalDecimal | None = Field(default=None, ge=0)
    fx_fee_currency: str | None = Field(default=None, min_length=3, max_length=3)


class GoalReleaseRequest(BaseModel):
    model_config = ConfigDict(strict=False, extra="forbid")

    write_payload: GoalTransferWriteCommand
    idempotency_key: str = Field(min_length=8, max_length=255)

    @model_validator(mode="after")
    def _validate_direction(self) -> Self:
        if self.write_payload.direction != "release":
            raise ValueError("Release requires a release write payload")
        return self


class GoalReleasePreviewRequest(BaseModel):
    model_config = ConfigDict(strict=False, extra="forbid")

    destination_account_id: str = Field(min_length=1, max_length=128)
    amount: GoalDecimal = Field(gt=0)
    settled_amount: GoalDecimal | None = Field(default=None, gt=0)
    executed_fx_rate: GoalDecimal | None = Field(default=None, gt=0)
    fx_fee_amount: GoalDecimal | None = Field(default=None, ge=0)
    fx_fee_currency: str | None = Field(default=None, min_length=3, max_length=3)


class GoalFundsMutationResponse(BaseModel):
    model_config = ConfigDict(strict=False, extra="forbid")

    success: bool
    goal: GoalResponse
    transaction: dict[str, Any]
    message: str


class GoalArchivePreviewRequest(BaseModel):
    model_config = ConfigDict(strict=False, extra="forbid")

    replacement_account_ids: dict[str, str] = Field(default_factory=dict)
    fx_overrides: dict[str, GoalArchiveFxOverride] = Field(default_factory=dict)


class GoalArchiveRequest(BaseModel):
    model_config = ConfigDict(strict=False, extra="forbid")

    write_payload: GoalArchiveWriteCommand
    idempotency_key: str = Field(min_length=8, max_length=255)
