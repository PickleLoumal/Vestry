from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from uuid import uuid4

from vestry.imports.contracts import (
    CsvImportRow,
    CsvReviewResolutionItem,
    CsvReviewResolutionItemStatus,
)
from vestry.imports.review_action_engine import (
    apply_review_action,
    apply_row_review_action,
)
from vestry.imports.review_actions import (
    CSV_REVIEW_ACTION_CONTRACT_VERSION,
    AccountReference,
    CategoryReference,
    ClassifyRowAction,
    ReviewBasis,
    ReviewScope,
    SetSettlementAction,
    UpdateMappingAction,
)
from vestry.presentation.schemas.csv_imports import CsvReviewResolutionItemResponse


def test_classify_action_projects_complete_transfer_fix_used_on_accept() -> None:
    row = CsvImportRow(
        id=uuid4(),
        row_number=17,
        raw_data={"description": "微信转账"},
        normalized_data={
            "date": datetime(2026, 8, 4, tzinfo=timezone.utc).isoformat(),
            "description": "微信转账",
            "amount": 80.6,
            "currency": "CNY",
            "currency_confirmed": True,
            "transaction_type": "expense",
            "category": {
                "id": "old-category",
                "name": "Other",
                "path": ["Expense", "Other"],
                "type": "expense",
            },
        },
        confidence=0.5,
        decision="include",
        issues=(
            {
                "code": "semantic_confirmation_required",
                "field": "transaction_type",
                "message": "Confirm the inferred transaction type.",
            },
            {
                "code": "unresolved_account",
                "field": "account",
                "message": "Choose the source account.",
            },
        ),
        duplicate=None,
        relationship=None,
        fingerprint=None,
        transaction_id=None,
    )
    action = ClassifyRowAction(
        kind="classify_row",
        transaction_type="transfer",
        source_account=AccountReference(
            reference_kind="existing_account",
            id="cash-account",
            name="零钱",
            currency="CNY",
        ),
        destination_account=AccountReference(
            reference_kind="existing_account",
            id="bank-account",
            name="工商银行储蓄卡",
            currency="CNY",
        ),
    )

    projected = apply_row_review_action(
        row,
        action,
        account_matches=(),
        mapping={},
    )

    assert projected.normalized_data["transaction_type"] == "transfer"
    assert projected.normalized_data["amount"] == "80.6"
    assert isinstance(projected.normalized_data["amount"], str)
    assert projected.normalized_data["account"]["id"] == "cash-account"
    assert projected.normalized_data["counter_account"]["id"] == "bank-account"
    assert "category" not in projected.normalized_data
    assert {issue["code"] for issue in projected.issues}.isdisjoint(
        {"semantic_confirmation_required", "unresolved_account"}
    )


def test_category_action_clears_the_parent_requires_leaf_issue() -> None:
    row = CsvImportRow(
        id=uuid4(),
        row_number=11,
        raw_data={"Description": "RIZE"},
        normalized_data={
            "date": "2026-08-04",
            "description": "RIZE",
            "amount": "16.99",
            "currency": "USD",
            "account": {"id": "card-1", "name": "Card"},
            "transaction_type": "expense",
            "category": {
                "name": "App 订阅",
                "path": ["App 订阅"],
                "type": "expense",
            },
        },
        confidence=1.0,
        decision="include",
        issues=(
            {
                "code": "source_parent_category_requires_leaf",
                "message": "Choose a leaf category under App 订阅.",
                "field": "category",
            },
        ),
        duplicate=None,
        relationship=None,
        fingerprint=None,
        transaction_id=None,
    )
    action = ClassifyRowAction(
        kind="classify_row",
        transaction_type="expense",
        category=CategoryReference(
            reference_kind="existing_category",
            id="category-efficiency",
            name="效率",
            path=("App 订阅", "效率"),
            transaction_type="expense",
        ),
    )

    projected = apply_row_review_action(row, action)

    assert projected.normalized_data["category"]["id"] == "category-efficiency"
    assert projected.issues == ()


def test_review_item_wire_contract_contains_typed_action_and_no_legacy_field_bag() -> (
    None
):
    now = datetime.now(timezone.utc)
    run_id = uuid4()
    row_id = uuid4()
    action = ClassifyRowAction(
        kind="classify_row",
        transaction_type="expense",
        source_account=AccountReference(
            reference_kind="existing_account",
            id="cash-account",
            name="Cash",
            currency="CNY",
        ),
    )
    item = CsvReviewResolutionItem(
        id=uuid4(),
        run_id=run_id,
        session_id=uuid4(),
        row_id=row_id,
        capability_id="source_account_currency",
        scope=ReviewScope(kind="row", row_ids=(row_id,), target_id=None),
        action=action,
        required_input=None,
        source="resolution_agent",
        confidence=0.98,
        evidence="Selected an existing account.",
        basis=ReviewBasis(
            fingerprint="a" * 64,
            snapshot={"session_version": 7, "rows": {str(row_id): "row-hash"}},
        ),
        contract_version=CSV_REVIEW_ACTION_CONTRACT_VERSION,
        idempotency_key="review-action-key",
        atomic_group_id=None,
        status=CsvReviewResolutionItemStatus.RESOLVED,
        created_at=now,
        updated_at=now,
    )

    payload = CsvReviewResolutionItemResponse.from_domain(item).model_dump(mode="json")

    assert payload["action"]["kind"] == "classify_row"
    assert payload["scope"] == {
        "kind": "row",
        "row_ids": [str(row_id)],
        "target_id": None,
    }
    assert payload["basis"]["snapshot"]["session_version"] == 7
    assert payload["contract_version"] == CSV_REVIEW_ACTION_CONTRACT_VERSION
    assert "field" not in payload
    assert "proposed_value" not in payload
    assert "checklist_id" not in payload


def test_exact_settlement_supersedes_an_invalid_executed_rate() -> None:
    row = CsvImportRow(
        id=uuid4(),
        row_number=1,
        raw_data={},
        normalized_data={
            "amount": "10",
            "currency": "USD",
            "transaction_type": "transfer",
            "executed_fx_rate": "not-a-rate",
        },
        confidence=1.0,
        decision="include",
        issues=(
            {
                "code": "invalid_executed_fx_rate",
                "field": "executed_fx_rate",
            },
        ),
        duplicate=None,
        relationship=None,
        fingerprint=None,
        transaction_id=None,
    )

    projected = apply_row_review_action(
        row,
        SetSettlementAction(
            kind="set_settlement",
            settled_amount=Decimal("78.25"),
            settled_currency="HKD",
            confirmed=True,
        ),
    )

    assert projected.normalized_data["settled_amount"] == "78.25"
    assert "executed_fx_rate" not in projected.normalized_data
    assert "invalid_executed_fx_rate" not in {
        issue["code"] for issue in projected.issues
    }


def test_mapping_action_invalidates_every_downstream_confirmation() -> None:
    projection = apply_review_action(
        rows=(),
        mapping={"date": {"column": "Old date"}},
        entity_setup={
            "mapping_confirmed_at": "old",
            "accounts_confirmed_at": "old",
            "categories_confirmed_at": "old",
            "category_source": "csv",
            "strategy_id": "essentials",
        },
        action=UpdateMappingAction(
            kind="update_mapping",
            mapping={"date": {"column": "New date"}},
            reanalyze=True,
        ),
    )

    assert projection.mapping == {"date": {"column": "New date"}}
    assert projection.entity_setup["mapping_confirmed_at"] != "old"
    assert not (
        {
            "accounts_confirmed_at",
            "categories_confirmed_at",
            "category_source",
            "strategy_id",
        }
        & projection.entity_setup.keys()
    )
