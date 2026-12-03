"""Typed business intent for native ledger commands."""

from datetime import date
from decimal import Decimal
from typing import Annotated, ClassVar, Literal
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    RootModel,
    create_model,
    field_validator,
    model_validator,
)

from vestry.application.services.transaction_provenance import (
    TransactionSource,
)
from vestry.presentation.schemas.accounts import (
    AccountCreateRequest,
    AccountUpdateRequest,
)
from vestry.presentation.schemas.budgets import BudgetPlanAmounts, BudgetPlanSaveRequest
from vestry.presentation.schemas.categories import CategoryCreateRequest
from vestry.presentation.schemas.transactions import (
    TransactionCreateFields,
    TransactionCreateRequest,
    TransactionDraftFields,
    TransactionUpdateRequest,
)


class CommandParameters(BaseModel):
    model_config = ConfigDict(extra="forbid")


class LedgerHistoryRepair(CommandParameters):
    as_of: date
    coverage_start: date
    remove_matched_compensations: bool = False

    @model_validator(mode="after")
    def chronology(self):
        if self.coverage_start > self.as_of:
            raise ValueError("coverage_start must not be after as_of")
        return self


class TransactionSourceRow(TransactionDraftFields):
    model_config = ConfigDict(loc_by_alias=False)

    sources: list[TransactionSource] = Field(
        default_factory=list,
        description=(
            "All external records represented by this transaction, primary first. "
            "Paired records retain their own account and original fields."
        ),
    )
    balance_effect: Literal["movement", "backfill"] = Field(
        default="movement",
        description=(
            "Movement changes balances. Backfill preserves dated balance "
            "observations and requires source records."
        ),
    )


class TransactionWriteRow(TransactionCreateFields, TransactionSourceRow):
    """A source-linked transaction ready for booking."""


class TransactionRows(CommandParameters):
    rows: list[TransactionWriteRow] = Field(min_length=1)


class TransactionInsertRow(TransactionCreateRequest, TransactionSourceRow):
    """Direct writes own retry and settlement metadata; proposals derive it."""


class TransactionInsert(CommandParameters):
    rows: list[TransactionInsertRow] = Field(min_length=1)
    ledger_id: str | None = None


class AccountInsert(CommandParameters):
    rows: list[AccountCreateRequest] = Field(min_length=1)
    ledger_id: str | None = None


class CategoryInsert(CommandParameters):
    rows: list[CategoryCreateRequest] = Field(min_length=1)
    ledger_id: str | None = None


class AccountCreate(CommandParameters):
    action: Literal["create"]
    fields: AccountCreateRequest


class AccountUpdate(CommandParameters):
    action: Literal["update"]
    account_id: str = Field(min_length=1)
    fields: AccountUpdateRequest = Field(json_schema_extra={"minProperties": 1})

    @model_validator(mode="after")
    def changed_fields(self):
        if not self.fields.model_fields_set:
            raise ValueError("Choose at least one account field to update")
        return self


class AccountDelete(CommandParameters):
    action: Literal["delete"]
    account_id: str = Field(min_length=1)


class AccountChange(
    RootModel[
        Annotated[
            AccountCreate | AccountUpdate | AccountDelete, Field(discriminator="action")
        ]
    ]
):
    pass


class AccountBalanceTarget(CommandParameters):
    account_id: str = Field(min_length=1)
    target_balance: Decimal
    date: date
    notes: str | None = None


class AccountReconcile(CommandParameters):
    items: list[AccountBalanceTarget] = Field(min_length=1)
    memo: str = ""

    @model_validator(mode="after")
    def unique_accounts(self):
        if len({item.account_id for item in self.items}) != len(self.items):
            raise ValueError(
                "Each account may appear only once per reconciliation batch"
            )
        return self


class PaymentWrite(CommandParameters):
    account_id: str
    statement_id: str
    mode: Literal["minimum", "full", "custom"]
    custom_amount: Decimal | None = Field(default=None, gt=0)
    funding_account_id: str
    funding_amount: Decimal | None = Field(default=None, gt=0)
    payment_date: date
    memo: str = ""

    @model_validator(mode="after")
    def custom_payment(self):
        if (self.mode == "custom") != (self.custom_amount is not None):
            raise ValueError("custom_amount is required exactly when mode is custom")
        return self


class SourceBoundCommand(CommandParameters):
    source_relation: ClassVar[tuple[str, str]]
    source_result_id: str = Field(
        min_length=1,
        description=(
            "result_id of the required VQL read; "
            "the server binds its original snapshot."
        ),
    )


class PaymentStatement(PaymentWrite, SourceBoundCommand):
    """Read account.payment_options and pass its result_id as source_result_id."""

    source_relation = ("account", "payment_options")


class CategoryAllocation(CommandParameters):
    category_id: str
    amount: Decimal = Field(ge=0)


class TagAllocation(CommandParameters):
    tag: str
    amount: Decimal = Field(ge=0)


class BudgetScenario(BudgetPlanAmounts, CommandParameters):
    title: str
    rationale: str = ""
    allocations: list[CategoryAllocation]
    tag_allocations: list[TagAllocation]


class BudgetPlan(SourceBoundCommand):
    """Read budget.definition and pass its result_id as source_result_id."""

    source_relation = ("budget", "definition")
    scope: Literal["this_month", "from_month"] | None = Field(
        default=None,
        description=(
            "The user's chosen effective period. When omitted, the card asks "
            "the user to choose before execution."
        ),
    )
    memo: str = ""
    scenarios: list[BudgetScenario] = Field(min_length=1)


class BudgetCommit(BudgetPlanSaveRequest, CommandParameters):
    allocations: list[CategoryAllocation] = Field(default_factory=list)
    tag_allocations: list[TagAllocation] = Field(default_factory=list)


class AccountMutation(
    RootModel[Annotated[AccountUpdate | AccountDelete, Field(discriminator="action")]]
):
    pass


class TransactionIdentity(CommandParameters):
    transaction_id: UUID


class TransactionRestore(TransactionIdentity):
    journal_entry_id: UUID


class TransactionRevise(TransactionIdentity):
    patch: TransactionUpdateRequest

    @model_validator(mode="after")
    def changed_fields(self):
        if not self.patch.model_fields_set:
            raise ValueError("Choose at least one transaction field to update")
        return self


TRANSACTION_EDITABLE_FIELDS: tuple[str, ...] = (
    "description",
    "notes",
    "amount",
    "currency",
    "settled_amount",
    "settled_currency",
    "fx_fee_amount",
    "fx_fee_currency",
    "category_id",
    "source_account_id",
    "destination_account_id",
    "date",
    "transaction_date",
    "type",
    "tags",
)


TransactionChangePatch = create_model(
    "TransactionChangePatch",
    __config__=TransactionUpdateRequest.model_config,
    **{
        key: (field.annotation, field)
        for key, field in TransactionUpdateRequest.model_fields.items()
        if (field.alias or key)
        in {
            *TRANSACTION_EDITABLE_FIELDS,
            "exclude_from_budget",
            "exclude_from_ei",
        }
    },
)


class TransactionChangeArguments(BaseModel):
    model_config = ConfigDict(extra="forbid")
    transaction_id: UUID
    expected_journal_entry_id: UUID
    patch: TransactionChangePatch

    @field_validator("patch")
    @classmethod
    def require_changes(cls, patch):
        if not patch.model_fields_set:
            raise ValueError("Provide at least one changed field")
        for key in patch.model_fields_set:
            if getattr(patch, key) is None and key not in {
                "notes",
                "category_id",
                "destination_account_id",
                "settled_amount",
                "settled_currency",
                "fx_fee_amount",
                "fx_fee_currency",
            }:
                raise ValueError(f"{key} cannot be cleared")
        TransactionUpdateRequest.model_validate(
            patch.model_dump(exclude_unset=True, by_alias=True)
        )
        return patch
