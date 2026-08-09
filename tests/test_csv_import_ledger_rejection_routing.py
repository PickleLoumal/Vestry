from __future__ import annotations

import json
from uuid import UUID

import pytest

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
from vestry.ledger.repositories.fx import MissingFxRatesError
from vestry.runtime.loop.model_loop import RuntimeCompleted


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
            ValueError("Transactions must be assigned to a leaf category"),
            "category_not_leaf",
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


class _CategoryRuntime:
    provider = "test"
    model = "test"
    mode = "direct"

    def __init__(self) -> None:
        self.requests = 0

    async def stream(self, **kwargs):
        self.requests += 1
        payload = json.loads(kwargs["input_items"][0]["content"])
        assert payload["rows"][0]["required_capability_ids"] == ["category"]
        await kwargs["tool_registry"].custom_tool_handlers[
            "propose_csv_expense"
        ](
            {
                "row": "r0",
                "category": "c0",
                "confidence": 0.99,
                "evidence": "The selected expense category matches the row.",
            },
            call_id="ledger-category-owner",
        )
        yield RuntimeCompleted(response_id="ledger-category-owner", usage={})


class _ForbiddenRuntime:
    provider = "forbidden"
    model = "forbidden"
    mode = "direct"

    async def stream(self, **_kwargs):
        raise AssertionError("unowned Ledger rejections must not reach the model")
        yield  # pragma: no cover


class _TypeRuntime:
    provider = "test"
    model = "test"
    mode = "direct"

    async def stream(self, **kwargs):
        payload = json.loads(kwargs["input_items"][0]["content"])
        assert "type_semantic" in payload["rows"][0]["required_capability_ids"]
        await kwargs["tool_registry"].custom_tool_handlers[
            "propose_csv_expense"
        ](
            {
                "row": "r0",
                "category": "c0",
                "confidence": 0.99,
                "evidence": "The debit merchant row is an expense.",
            },
            call_id="ledger-type-owner",
        )
        yield RuntimeCompleted(response_id="ledger-type-owner", usage={})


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

    runtime = _CategoryRuntime()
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
        runtime=runtime,
    )

    assert runtime.requests == 1
    assert result.row_statuses == {str(row.id): "ready"}
    assert len(result.items) == 1
    item = result.items[0]
    assert item.capability_id == ReviewCapabilityId.CATEGORY.value
    assert isinstance(item.action, ClassifyRowAction)
    assert item.action.category is not None
    assert item.action.category.id == "category-expense"
    assert item.required_input is None
    assert item.status is CsvReviewResolutionItemStatus.RESOLVED


async def test_resolver_reclassifies_a_persisted_legacy_leaf_rejection() -> None:
    row = CsvImportRow(
        id=UUID(int=7004),
        row_number=1,
        raw_data={"description": "RIZE"},
        normalized_data={
            "date": "2026-08-04",
            "description": "RIZE",
            "amount": "16.99",
            "currency": "USD",
            "transaction_type": "expense",
            "account": {"id": "account-1", "name": "Card"},
            "category": {
                "id": "category-parent",
                "name": "App 订阅",
                "path": ["App 订阅"],
                "type": "expense",
            },
        },
        confidence=1.0,
        decision="include",
        issues=(
            {
                "code": "ledger_rejected",
                "message": (
                    "Import failed for this row: Transactions must be assigned "
                    "to a leaf category Fix it and approve again."
                ),
                "field": "commit",
                "reason_code": "ledger_rejected_unknown",
                "owner": "ledger_precision",
            },
        ),
        duplicate=None,
        relationship=None,
        fingerprint="b" * 64,
        transaction_id=None,
    )

    runtime = _CategoryRuntime()
    result = await resolve_selected_review_rows(
        run_id=UUID(int=7005),
        session_id=UUID(int=7006),
        session_version=9,
        rows=(row,),
        context=CsvImportAnalysisContext(
            categories=(
                ExistingCategory(
                    category_id="category-parent",
                    name="App 订阅",
                    category_type="expense",
                ),
                ExistingCategory(
                    category_id="category-leaf",
                    name="效率",
                    category_type="expense",
                    parent_id="category-parent",
                ),
            )
        ),
        runtime=runtime,
    )

    assert result.row_statuses == {str(row.id): "ready"}
    assert result.items[0].capability_id == ReviewCapabilityId.CATEGORY.value
    assert isinstance(result.items[0].action, ClassifyRowAction)
    assert result.items[0].action.category is not None
    assert result.items[0].action.category.id == "category-leaf"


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
        runtime=_TypeRuntime(),
    )

    assert result.row_statuses == {str(row.id): "ready"}
    assert len(result.items) == 1
    item = result.items[0]
    assert item.capability_id == ReviewCapabilityId.TYPE_SEMANTIC.value
    assert isinstance(item.action, ClassifyRowAction)
    assert item.action.transaction_type == "expense"
