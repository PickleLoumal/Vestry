from __future__ import annotations

from uuid import UUID

import pytest

from tests.test_csv_review_resolution_agent import JevFixture, runtime
from vestry.domain.fx import MissingFxRatesError
from vestry.imports.analysis import CsvImportAnalysisContext
from vestry.imports.contracts import (
    CsvImportRow,
    CsvReviewResolutionItemStatus,
)
from vestry.imports.ledger_precheck import ledger_rejected_issue
from vestry.imports.matching import ExistingAccount, ExistingCategory
from vestry.imports.review_actions import ClassifyRowAction, SetCurrencyAction
from vestry.imports.review_capabilities import (
    ReviewCapabilityId,
    ReviewSignal,
    ReviewSignalKind,
    resolve_review_capability,
)
from vestry.imports.review_resolver import resolve_selected_review_rows


@pytest.mark.parametrize(
    ("error", "reason_code", "field", "owner"),
    (
        (
            ValueError("source_account_id is required"),
            "source_account_required",
            "account",
            "source_account_currency",
        ),
        (
            ValueError("source_account_id and destination_account_id are required"),
            "destination_account_required",
            "counter_account",
            "transfer_relationship",
        ),
        (
            ValueError("Category type does not match transaction type"),
            "category_type_mismatch",
            "category",
            "category",
        ),
        (
            ValueError(
                "Cross-currency transfer requires the actual received amount in "
                "the destination account"
            ),
            "exact_settlement_required",
            "settled_amount",
            "fx_settlement",
        ),
        (
            ValueError("Posting currency must match the account default currency"),
            "account_currency_mismatch",
            "currency",
            "source_account_currency",
        ),
        (
            ValueError("Unsupported entry_kind: mystery"),
            "invalid_transaction_type",
            "transaction_type",
            "type_semantic",
        ),
        (
            MissingFxRatesError([{"from": "HKD", "to": "CNY"}]),
            "missing_historical_fx_rate",
            "executed_fx_rate",
            "fx_settlement",
        ),
        (
            ValueError("JPY supports 0 minor units"),
            "amount_precision",
            "amount",
            "ledger_precision",
        ),
        (
            RuntimeError("database connection unavailable"),
            "ledger_rejected_unknown",
            "commit",
            "ledger_precision",
        ),
    ),
)
def test_ledger_rejection_has_stable_reason_and_owner(
    error: Exception,
    reason_code: str,
    field: str,
    owner: str,
) -> None:
    issue = ledger_rejected_issue(error)

    assert issue["code"] == "ledger_rejected"
    assert issue["reason_code"] == reason_code
    assert issue["field"] == field
    assert issue["owner"] == owner


@pytest.mark.parametrize(
    ("field", "capability_id"),
    (
        ("account", ReviewCapabilityId.SOURCE_ACCOUNT_CURRENCY),
        ("currency", ReviewCapabilityId.SOURCE_ACCOUNT_CURRENCY),
        ("counter_account", ReviewCapabilityId.TRANSFER_RELATIONSHIP),
        ("category", ReviewCapabilityId.CATEGORY),
        ("transaction_type", ReviewCapabilityId.TYPE_SEMANTIC),
        ("settled_amount", ReviewCapabilityId.FX_SETTLEMENT),
        ("settled_currency", ReviewCapabilityId.FX_SETTLEMENT),
        ("executed_fx_rate", ReviewCapabilityId.FX_SETTLEMENT),
        ("commit", ReviewCapabilityId.LEDGER_PRECISION),
        ("future_ledger_field", ReviewCapabilityId.LEDGER_PRECISION),
    ),
)
def test_ledger_rejection_routes_to_the_field_owner(
    field: str,
    capability_id: ReviewCapabilityId,
) -> None:
    resolution = resolve_review_capability(
        ReviewSignal(
            kind=ReviewSignalKind.ISSUE,
            code="ledger_rejected",
            field=field,
        )
    )

    assert resolution.capability_id is capability_id


def test_explicit_ledger_owner_disambiguates_a_rejection() -> None:
    resolution = resolve_review_capability(
        ReviewSignal(
            kind=ReviewSignalKind.ISSUE,
            code="ledger_rejected",
            field="settled_amount",
            owner="transfer_relationship",
            reason_code="same_currency_transfer_amount_mismatch",
        )
    )

    assert resolution.capability_id is ReviewCapabilityId.TRANSFER_RELATIONSHIP


class _ForbiddenRuntime:
    provider = "test"
    model = "test"
    mode = "test"

    async def resolve(self, **_kwargs):
        raise AssertionError("unowned Ledger rejections must not reach the model")


async def test_resolver_routes_ledger_rejection_back_to_category_action() -> None:
    issue = ledger_rejected_issue(
        ValueError("Category type does not match transaction type")
    )
    row = CsvImportRow(
        id=UUID(int=7001),
        row_number=1,
        raw_data={"description": "Coffee"},
        normalized_data={
            "date": "2026-08-04",
            "description": "Coffee",
            "amount": "18.50",
            "currency": "CNY",
            "transaction_type": "expense",
            "tags": ["Daily Expenses"],
            "account": {"id": "account-1", "name": "Card"},
            "category": {
                "id": "category-income",
                "name": "Salary",
                "type": "income",
            },
        },
        confidence=1.0,
        decision="include",
        issues=(issue,),
        duplicate=None,
        relationship=None,
        fingerprint="a" * 64,
        transaction_id=None,
    )

    client = JevFixture()
    result = await resolve_selected_review_rows(
        run_id=UUID(int=7002),
        session_id=UUID(int=7003),
        session_version=9,
        rows=(row,),
        context=CsvImportAnalysisContext(
            categories=(
                ExistingCategory(
                    category_id="category-expense",
                    name="Dining",
                    category_type="expense",
                ),
            )
        ),
        runtime=runtime(client),
    )

    assert len(client.calls) == 1
    assert set(client.calls[0]["questions"]) == {"r0:category:expense"}
    assert result.row_statuses == {str(row.id): "ready"}
    assert len(result.items) == 1
    item = result.items[0]
    assert item.capability_id == ReviewCapabilityId.CATEGORY.value
    assert isinstance(item.action, ClassifyRowAction)
    assert item.action.category is not None
    assert item.action.category.id == "category-expense"
    assert item.required_input is None
    assert item.status is CsvReviewResolutionItemStatus.RESOLVED



async def test_unknown_ledger_rejection_remains_exact_needs_user() -> None:
    issue = ledger_rejected_issue(RuntimeError("database connection unavailable"))
    row = CsvImportRow(
        id=UUID(int=7011),
        row_number=1,
        raw_data={"description": "Coffee"},
        normalized_data={
            "date": "2026-08-04",
            "description": "Coffee",
            "amount": "18.50",
            "currency": "CNY",
            "transaction_type": "expense",
            "tags": ["Daily Expenses"],
            "account": {"id": "account-1", "name": "Card"},
            "category": {
                "id": "category-expense",
                "name": "Dining",
                "type": "expense",
            },
        },
        confidence=1.0,
        decision="include",
        issues=(issue,),
        duplicate=None,
        relationship=None,
        fingerprint="b" * 64,
        transaction_id=None,
    )

    result = await resolve_selected_review_rows(
        run_id=UUID(int=7012),
        session_id=UUID(int=7013),
        session_version=9,
        rows=(row,),
        context=CsvImportAnalysisContext(),
        runtime=_ForbiddenRuntime(),
    )

    assert result.row_statuses == {str(row.id): "needs_user"}
    assert len(result.items) == 1
    item = result.items[0]
    assert item.capability_id == ReviewCapabilityId.LEDGER_PRECISION.value
    assert item.action is None
    assert item.required_input is not None
    assert item.required_input.reason_code == "ledger_rejected_unknown"
    assert item.required_input.fields == ("commit",)
    assert item.basis.snapshot["target"]["ledger_rejection"] == {
        "reason_code": "ledger_rejected_unknown",
        "field": "commit",
        "owner": "ledger_precision",
    }


async def test_ledger_currency_owner_uses_exact_account_currency() -> None:
    issue = ledger_rejected_issue(
        ValueError("Posting currency must match the account default currency")
    )
    row = CsvImportRow(
        id=UUID(int=7021),
        row_number=1,
        raw_data={"description": "Coffee"},
        normalized_data={
            "date": "2026-08-04",
            "description": "Coffee",
            "amount": "18.50",
            "currency": "CNY",
            "transaction_type": "expense",
            "tags": ["Daily Expenses"],
            "account": {"id": "account-1", "name": "Card", "currency": "CNY"},
            "category": {
                "id": "category-expense",
                "name": "Dining",
                "type": "expense",
            },
        },
        confidence=1.0,
        decision="include",
        issues=(issue,),
        duplicate=None,
        relationship=None,
        fingerprint="c" * 64,
        transaction_id=None,
    )

    result = await resolve_selected_review_rows(
        run_id=UUID(int=7022),
        session_id=UUID(int=7023),
        session_version=9,
        rows=(row,),
        context=CsvImportAnalysisContext(
            accounts=(ExistingAccount("account-1", "Card", "HKD"),)
        ),
        runtime=_ForbiddenRuntime(),
    )

    assert result.row_statuses == {str(row.id): "ready"}
    assert len(result.items) == 1
    item = result.items[0]
    assert item.capability_id == ReviewCapabilityId.SOURCE_ACCOUNT_CURRENCY.value
    assert isinstance(item.action, SetCurrencyAction)
    assert item.action.currency == "HKD"


async def test_ledger_type_owner_can_reclassify_the_row() -> None:
    issue = ledger_rejected_issue(ValueError("Unsupported entry_kind: mystery"))
    row = CsvImportRow(
        id=UUID(int=7031),
        row_number=1,
        raw_data={"description": "Coffee"},
        normalized_data={
            "tags": ["Daily Expenses"],
            "date": "2026-08-04",
            "description": "Coffee",
            "amount": "18.50",
            "currency": "CNY",
            "transaction_type": "mystery",
            "account": {"id": "account-1", "name": "Card"},
        },
        confidence=1.0,
        decision="include",
        issues=(issue,),
        duplicate=None,
        relationship=None,
        fingerprint="d" * 64,
        transaction_id=None,
    )

    result = await resolve_selected_review_rows(
        run_id=UUID(int=7032),
        session_id=UUID(int=7033),
        session_version=9,
        rows=(row,),
        context=CsvImportAnalysisContext(
            categories=(
                ExistingCategory(
                    category_id="category-expense",
                    name="Dining",
                    category_type="expense",
                ),
            )
        ),
        runtime=runtime(JevFixture()),
    )

    assert result.row_statuses == {str(row.id): "ready"}
    assert len(result.items) == 1
    item = result.items[0]
    assert item.capability_id == ReviewCapabilityId.TYPE_SEMANTIC.value
    assert isinstance(item.action, ClassifyRowAction)
    assert item.action.transaction_type == "expense"
