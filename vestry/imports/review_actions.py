"""Typed, versioned actions proposed by CSV Review Intelligence.

The model can only author these proposal values.  Applying one remains an
explicit CSV review acceptance operation and never writes directly to Ledger.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from enum import Enum
from typing import Annotated, Any, Literal, TypeAlias
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    TypeAdapter,
    field_serializer,
    field_validator,
    model_validator,
)

from vestry.application.services.subscription_schedule_contract import (
    SubscriptionScheduleInput,
)

CSV_REVIEW_ACTION_CONTRACT_VERSION = "csv-review-action-v1"


class CsvReviewActionKind(str, Enum):
    CLASSIFY_ROW = "classify_row"
    SET_DISPOSITION = "set_disposition"
    SET_CURRENCY = "set_currency"
    SET_SETTLEMENT = "set_settlement"
    DECIDE_DUPLICATE = "decide_duplicate"
    REVIEW_RECURRING = "review_recurring"
    UPDATE_MAPPING = "update_mapping"
    CONFIRM_ENTITIES = "confirm_entities"


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


def _is_none(value: object) -> bool:
    return value is None


RecurringReviewField: TypeAlias = Literal[
    "recurring_type",
    "schedule",
    "frequency",
    "amount_basis",
    "amount",
    "fee_basis",
    "fee_amount",
    "installments_total",
    "installments_paid",
]
SubscriptionRecurringReviewField: TypeAlias = Literal[
    "recurring_type",
    "schedule",
]
InstallmentRecurringReviewField: TypeAlias = Literal[
    "recurring_type",
    "frequency",
    "amount_basis",
    "amount",
    "fee_basis",
    "fee_amount",
    "installments_total",
    "installments_paid",
]
NotRecurringReviewField: TypeAlias = Literal["recurring_type"]
CANONICAL_RECURRING_REVIEW_FIELDS: tuple[RecurringReviewField, ...] = (
    "recurring_type",
    "schedule",
    "frequency",
    "amount_basis",
    "amount",
    "fee_basis",
    "fee_amount",
    "installments_total",
    "installments_paid",
)
RecurringClassification: TypeAlias = Literal[
    "subscription",
    "installment",
    "not_recurring",
]
InstallmentFrequency: TypeAlias = Literal["weekly", "monthly", "yearly"]
RecurringAmountBasis: TypeAlias = Literal[
    "repayment_total",
    "repayment_per_period",
    "principal_total",
    "principal_per_period",
]
RecurringFeeBasis: TypeAlias = Literal["none", "total", "per_period"]
PositiveDecimalString: TypeAlias = Annotated[
    str,
    Field(pattern=r"^\d+(?:\.\d+)?$"),
]

_RECURRING_FIELDS_BY_CLASSIFICATION: dict[
    RecurringClassification,
    frozenset[RecurringReviewField],
] = {
    "subscription": frozenset({"recurring_type", "schedule"}),
    "installment": frozenset(
        {
            "recurring_type",
            "frequency",
            "amount_basis",
            "amount",
            "fee_basis",
            "fee_amount",
            "installments_total",
            "installments_paid",
        }
    ),
    "not_recurring": frozenset({"recurring_type"}),
}


def validate_recurring_confirmed_fields(
    values: tuple[RecurringReviewField, ...] | list[RecurringReviewField],
    *,
    classification: RecurringClassification,
) -> tuple[RecurringReviewField, ...]:
    """Validate the complete, explicit field-confirmation snapshot."""

    fields = tuple(values)
    if len(fields) != len(set(fields)):
        raise ValueError("Recurring confirmed_fields must be unique")
    unsupported = set(fields) - _RECURRING_FIELDS_BY_CLASSIFICATION[classification]
    if unsupported:
        raise ValueError(
            f"{classification} cannot confirm fields: {', '.join(sorted(unsupported))}"
        )
    return fields


class _RecurringReviewDetails(_StrictModel):
    name: Annotated[str, Field(min_length=1)] | None = Field(
        default=None,
        exclude_if=_is_none,
    )
    currency: Annotated[str, Field(pattern=r"^[A-Z]{3}$")] | None = Field(
        default=None,
        exclude_if=_is_none,
    )

    @field_validator("currency")
    @classmethod
    def _canonical_optional_currency(cls, value: str | None) -> str | None:
        return value.strip().upper() if value is not None else None

class SubscriptionRecurringReviewDetails(_RecurringReviewDetails):
    amount: PositiveDecimalString | None = Field(default=None, exclude_if=_is_none)
    schedule: SubscriptionScheduleInput | None = Field(
        default=None,
        exclude_if=_is_none,
    )

    @field_validator("amount")
    @classmethod
    def _positive_amount(cls, value: str | None) -> str | None:
        if value is not None and Decimal(value) <= 0:
            raise ValueError("amount must be greater than zero")
        return value


class InstallmentRecurringReviewDetails(_RecurringReviewDetails):
    frequency: InstallmentFrequency | None = Field(
        default=None,
        exclude_if=_is_none,
    )
    amount_basis: RecurringAmountBasis | None = Field(
        default=None,
        exclude_if=_is_none,
    )
    amount: PositiveDecimalString | None = Field(default=None, exclude_if=_is_none)
    fee_basis: RecurringFeeBasis | None = Field(
        default=None,
        exclude_if=_is_none,
    )
    fee_amount: PositiveDecimalString | None = Field(
        default=None,
        exclude_if=_is_none,
    )
    installments_total: Annotated[int, Field(ge=2)] | None = Field(
        default=None,
        exclude_if=_is_none,
    )
    installments_paid: Annotated[int, Field(ge=0)] | None = Field(
        default=None,
        exclude_if=_is_none,
    )
    start_date: Annotated[
        str,
        Field(pattern=r"^\d{4}-\d{2}-\d{2}$"),
    ] | None = Field(default=None, exclude_if=_is_none)

    @field_validator("amount", "fee_amount")
    @classmethod
    def _positive_decimal(cls, value: str | None) -> str | None:
        if value is not None and Decimal(value) <= 0:
            raise ValueError("Recurring monetary values must be greater than zero")
        return value

    @field_validator("start_date")
    @classmethod
    def _valid_start_date(cls, value: str | None) -> str | None:
        if value is not None:
            date.fromisoformat(value)
        return value

    @model_validator(mode="after")
    def _validate_installment_relationships(self) -> InstallmentRecurringReviewDetails:
        if (
            self.installments_total is not None
            and self.installments_paid is not None
            and self.installments_paid >= self.installments_total
        ):
            raise ValueError(
                "installments_paid must be between 0 and total minus 1"
            )
        if self.fee_basis == "none" and self.fee_amount is not None:
            raise ValueError("fee_amount must be omitted when fee_basis is none")
        return self


class NotRecurringReviewDetails(_StrictModel):
    pass


class AccountReference(_StrictModel):
    reference_kind: Literal["existing_account"]
    id: Annotated[str, Field(min_length=1)]
    name: Annotated[str, Field(min_length=1)]
    currency: str

    @field_validator("currency")
    @classmethod
    def _canonical_currency(cls, value: str) -> str:
        normalized = value.strip().upper()
        if len(normalized) != 3:
            raise ValueError("Account currency must be a three-letter code")
        return normalized


class CategoryReference(_StrictModel):
    reference_kind: Literal["existing_category"]
    id: Annotated[str, Field(min_length=1)]
    name: Annotated[str, Field(min_length=1)]
    path: Annotated[tuple[str, ...], Field(min_length=1)]
    transaction_type: Literal["expense", "income"]


class PendingAccountReference(_StrictModel):
    reference_kind: Literal["pending_account"]
    proposal_key: Annotated[str, Field(min_length=1)]
    name: Annotated[str, Field(min_length=1)]
    currency: str
    account_type: Literal["asset", "liability", "credit_card"]
    card_last4: Annotated[str, Field(pattern=r"^\d{4}$")] | None = None
    card_network: Annotated[str, Field(min_length=1)] | None = None
    statement_day: Annotated[int, Field(ge=1, le=31)] | None = None
    payment_due_day: Annotated[int, Field(ge=1, le=31)] | None = None

    @field_validator("currency")
    @classmethod
    def _canonical_currency(cls, value: str) -> str:
        normalized = value.strip().upper()
        if len(normalized) != 3:
            raise ValueError("Account currency must be a three-letter code")
        return normalized


class PendingCategoryReference(_StrictModel):
    reference_kind: Literal["pending_category"]
    proposal_key: Annotated[str, Field(min_length=1)]
    name: Annotated[str, Field(min_length=1)]
    path: Annotated[tuple[str, ...], Field(min_length=1)]
    transaction_type: Literal["expense", "income"]

    @model_validator(mode="after")
    def _leaf_matches_name(self) -> PendingCategoryReference:
        if self.path[-1] != self.name:
            raise ValueError("Pending category name must match the path leaf")
        return self


EntityReference: TypeAlias = Annotated[
    AccountReference
    | PendingAccountReference
    | CategoryReference
    | PendingCategoryReference,
    Field(discriminator="reference_kind"),
]


class ClassifyRowAction(_StrictModel):
    kind: Literal[CsvReviewActionKind.CLASSIFY_ROW]
    transaction_type: Literal["expense", "income", "transfer"]
    source_account: AccountReference | None = None
    category: CategoryReference | None = None
    destination_account: AccountReference | None = None


class SetDispositionAction(_StrictModel):
    kind: Literal[CsvReviewActionKind.SET_DISPOSITION]
    decision: Literal["include", "exclude"]


class SetCurrencyAction(_StrictModel):
    kind: Literal[CsvReviewActionKind.SET_CURRENCY]
    currency: str

    @field_validator("currency")
    @classmethod
    def _canonical_currency(cls, value: str) -> str:
        normalized = value.strip().upper()
        if len(normalized) != 3:
            raise ValueError("Currency must be a three-letter code")
        return normalized


class SetSettlementAction(_StrictModel):
    kind: Literal[CsvReviewActionKind.SET_SETTLEMENT]
    settled_amount: Annotated[Decimal, Field(gt=0)]
    settled_currency: str
    confirmed: Literal[True]

    @field_validator("settled_currency")
    @classmethod
    def _canonical_currency(cls, value: str) -> str:
        normalized = value.strip().upper()
        if len(normalized) != 3:
            raise ValueError("Settlement currency must be a three-letter code")
        return normalized

    @field_serializer("settled_amount", when_used="json")
    def _serialize_amount(self, value: Decimal) -> str:
        return format(value, "f")


class DecideDuplicateAction(_StrictModel):
    kind: Literal[CsvReviewActionKind.DECIDE_DUPLICATE]
    match_transaction_id: str
    decision: Literal["confirmed_duplicate", "not_duplicate"]


class ReviewRecurringAction(_StrictModel):
    """Runtime base for the classification-discriminated recurring actions."""

    kind: Literal[CsvReviewActionKind.REVIEW_RECURRING]
    candidate_id: Annotated[str, Field(min_length=1)]
    classification: RecurringClassification
    confirmed_fields: tuple[RecurringReviewField, ...]

    @model_validator(mode="after")
    def _validate_confirmed_fields(self) -> ReviewRecurringAction:
        validate_recurring_confirmed_fields(
            self.confirmed_fields,
            classification=self.classification,
        )
        return self


class ReviewSubscriptionRecurringAction(ReviewRecurringAction):
    classification: Literal["subscription"]
    details: SubscriptionRecurringReviewDetails
    confirmed_fields: tuple[SubscriptionRecurringReviewField, ...]


class ReviewInstallmentRecurringAction(ReviewRecurringAction):
    classification: Literal["installment"]
    details: InstallmentRecurringReviewDetails
    confirmed_fields: tuple[InstallmentRecurringReviewField, ...]


class ReviewNotRecurringAction(ReviewRecurringAction):
    classification: Literal["not_recurring"]
    details: NotRecurringReviewDetails
    confirmed_fields: tuple[NotRecurringReviewField, ...]


ReviewRecurringActionValue: TypeAlias = Annotated[
    ReviewSubscriptionRecurringAction
    | ReviewInstallmentRecurringAction
    | ReviewNotRecurringAction,
    Field(discriminator="classification"),
]

_REVIEW_RECURRING_ACTION_ADAPTER = TypeAdapter(ReviewRecurringActionValue)


def parse_recurring_review_details(
    classification: RecurringClassification,
    value: dict[str, Any] | BaseModel,
) -> (
    SubscriptionRecurringReviewDetails
    | InstallmentRecurringReviewDetails
    | NotRecurringReviewDetails
):
    """Validate one classification-specific recurring details payload."""

    payload = (
        value.model_dump(mode="json", exclude_none=True)
        if isinstance(value, BaseModel)
        else value
    )
    model = {
        "subscription": SubscriptionRecurringReviewDetails,
        "installment": InstallmentRecurringReviewDetails,
        "not_recurring": NotRecurringReviewDetails,
    }[classification]
    return model.model_validate(payload)


def build_review_recurring_action(
    *,
    candidate_id: str,
    classification: RecurringClassification,
    details: dict[str, Any] | BaseModel,
    confirmed_fields: tuple[RecurringReviewField, ...] | list[RecurringReviewField],
) -> ReviewRecurringAction:
    """Build the exact recurring action variant from a canonical snapshot."""

    details_payload = (
        details.model_dump(mode="json", exclude_none=True)
        if isinstance(details, BaseModel)
        else details
    )
    return _REVIEW_RECURRING_ACTION_ADAPTER.validate_python(
        {
            "kind": CsvReviewActionKind.REVIEW_RECURRING,
            "candidate_id": candidate_id,
            "classification": classification,
            "details": details_payload,
            "confirmed_fields": confirmed_fields,
        },
        strict=False,
    )


class UpdateMappingAction(_StrictModel):
    kind: Literal[CsvReviewActionKind.UPDATE_MAPPING]
    mapping: dict[str, Any]
    reanalyze: Literal[True]


class EntityAssignment(_StrictModel):
    row_id: UUID
    field: Literal["account", "counter_account", "category"]
    source_value: Annotated[str, Field(min_length=1)]
    entity: EntityReference

    @model_validator(mode="after")
    def _entity_matches_assignment_field(self) -> EntityAssignment:
        if self.field == "category" and not isinstance(
            self.entity, (CategoryReference, PendingCategoryReference)
        ):
            raise ValueError("Category assignments require a category reference")
        if self.field != "category" and not isinstance(
            self.entity, (AccountReference, PendingAccountReference)
        ):
            raise ValueError("Account assignments require an account reference")
        return self


class ConfirmEntitiesAction(_StrictModel):
    kind: Literal[CsvReviewActionKind.CONFIRM_ENTITIES]
    entity_kind: Literal["account", "category"]
    assignments: Annotated[tuple[EntityAssignment, ...], Field(min_length=1)]

    @model_validator(mode="after")
    def _assignments_match_entity_kind(self) -> ConfirmEntitiesAction:
        identities: set[tuple[UUID, str, str]] = set()
        for assignment in self.assignments:
            expected = "category" if assignment.field == "category" else "account"
            if expected != self.entity_kind:
                raise ValueError(
                    "Entity confirmation kind must match every assignment field"
                )
            identity = (
                assignment.row_id,
                assignment.field,
                assignment.source_value,
            )
            if identity in identities:
                raise ValueError("Entity confirmation assignments must be unique")
            identities.add(identity)
        return self


CsvReviewAction: TypeAlias = (
    ClassifyRowAction
    | SetDispositionAction
    | SetCurrencyAction
    | SetSettlementAction
    | DecideDuplicateAction
    | ReviewRecurringActionValue
    | UpdateMappingAction
    | ConfirmEntitiesAction
)

_CSV_REVIEW_ACTION_ADAPTER = TypeAdapter(CsvReviewAction)


def parse_csv_review_action(value: Any) -> CsvReviewAction:
    """Validate a JSON/persistence value against the sole action union."""

    return _CSV_REVIEW_ACTION_ADAPTER.validate_python(value, strict=False)


def dump_csv_review_action(action: CsvReviewAction) -> dict[str, Any]:
    """Serialize exact decimals and discriminators for JSON persistence."""

    return action.model_dump(mode="json")


class ReviewScope(_StrictModel):
    kind: Literal[
        "row",
        "row_group",
        "session",
        "duplicate_match",
        "recurring_candidate",
    ]
    row_ids: tuple[UUID, ...]
    target_id: str | None

    @model_validator(mode="after")
    def _validate_shape(self) -> ReviewScope:
        if len(self.row_ids) != len(set(self.row_ids)):
            raise ValueError("Review scope row_ids must be unique")
        if self.kind == "session":
            if self.row_ids or self.target_id is not None:
                raise ValueError("Session review scope cannot name rows or a target")
        elif self.kind == "row":
            if len(self.row_ids) != 1 or self.target_id is not None:
                raise ValueError("Row review scope requires exactly one row")
        elif self.kind == "row_group":
            if len(self.row_ids) < 2:
                raise ValueError("Row-group review scope requires at least two rows")
        elif self.kind in {
            "duplicate_match",
            "recurring_candidate",
        } and (not self.row_ids or not str(self.target_id or "").strip()):
            raise ValueError(
                f"{self.kind} review scope requires rows and a target id"
            )
        return self


class ReviewBasis(_StrictModel):
    fingerprint: str
    snapshot: dict[str, Any]


class ReviewRequiredInput(_StrictModel):
    reason_code: Annotated[str, Field(min_length=1)]
    fields: tuple[str, ...]
    prompt: Annotated[str, Field(min_length=1)]


__all__ = [
    "CANONICAL_RECURRING_REVIEW_FIELDS",
    "CSV_REVIEW_ACTION_CONTRACT_VERSION",
    "AccountReference",
    "CategoryReference",
    "ClassifyRowAction",
    "ConfirmEntitiesAction",
    "CsvReviewAction",
    "CsvReviewActionKind",
    "DecideDuplicateAction",
    "EntityAssignment",
    "EntityReference",
    "InstallmentRecurringReviewDetails",
    "InstallmentRecurringReviewField",
    "NotRecurringReviewDetails",
    "NotRecurringReviewField",
    "PendingAccountReference",
    "PendingCategoryReference",
    "PositiveDecimalString",
    "RecurringClassification",
    "RecurringReviewField",
    "ReviewBasis",
    "ReviewInstallmentRecurringAction",
    "ReviewNotRecurringAction",
    "ReviewRecurringAction",
    "ReviewRecurringActionValue",
    "ReviewRequiredInput",
    "ReviewScope",
    "ReviewSubscriptionRecurringAction",
    "SetCurrencyAction",
    "SetDispositionAction",
    "SetSettlementAction",
    "SubscriptionRecurringReviewDetails",
    "SubscriptionRecurringReviewField",
    "UpdateMappingAction",
    "build_review_recurring_action",
    "dump_csv_review_action",
    "parse_csv_review_action",
    "parse_recurring_review_details",
    "validate_recurring_confirmed_fields",
]
