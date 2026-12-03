from unittest.mock import AsyncMock

import pytest

from vestry.application.services.transaction_artifact import (
    apply_classification,
    transaction_items_hash,
)
from vestry.application.services.transaction_batch_classification import classify_batch
from vestry.application.services.transaction_import_candidates import match_import_items
from vestry.application.services.transaction_provenance import (
    normalize_transaction_provenance,
)


def item(provider="bank", external_id="source-1", **changes):
    return {
        "type": "expense",
        "source_account_id": "account",
        "date": "2026-01-01",
        "description": "Purchase",
        "amount": "10.20",
        "currency": "CNY",
        "sources": [{"provider": provider, "external_id": external_id}],
        **changes,
    }


@pytest.mark.parametrize("provider", ["bank", "wallet", "spreadsheet"])
async def test_source_identity_outcomes_keep_input_row_and_exact_candidates(provider):
    repo = AsyncMock()
    repo.import_match_evidence.return_value = [
        (1, True, "posted"),
        (2, True, "posted"),
        (3, False, "a"),
        (3, False, "b"),
        (5, True, "posted"),
        (5, True, "other"),
    ]
    inputs = [item(provider, key) for key in ["one", "one", "two", "three", "both"]]
    inputs.extend(
        [
            item(provider, "unknown", currency=None),
            item(provider, "fx", original_amount="1.2000", original_currency="USD"),
        ]
    )
    matches = await match_import_items(inputs, repo)
    assert [m.kind for m in matches] == [
        "imported",
        "repeated_source",
        "possible_duplicate",
        "unmatched",
        "source_conflict",
        "insufficient_fields",
        "unmatched",
    ]
    assert matches[1].duplicate_of_row == 1
    assert matches[2].transaction_ids == ["a", "b"]
    probes = repo.import_match_evidence.await_args.args[0]
    assert probes[-1]["amount"] == "1.2000" and probes[-1]["currency"] == "USD"


@pytest.mark.parametrize("flow", ["expense", "income"])
async def test_explicit_balance_correction_is_not_classified_as_consumption(flow):
    tx = normalize_transaction_provenance(
        item(
            type=flow,
            sources=[
                {
                    "provider": "bank",
                    "external_id": "adjustment",
                    "record_kind": "balance_adjustment",
                }
            ],
        )
    )
    assert tx["exclude_from_ei"] and tx["exclude_from_budget"]
    result = await classify_batch([tx], [], jev=None, model="unused")
    assert result["unresolved"] == []
    assert result["usage"]["jev_requests"] == result["usage"]["fallback_requests"] == 0


async def test_labels_do_not_infer_balance_semantics():
    tx = item(
        description="Balance adjustment", category_id="food", tags=["Daily Expenses"]
    )
    normalized = normalize_transaction_provenance(tx)
    assert "exclude_from_budget" not in normalized
    result = await classify_batch([tx], [], jev=None, model="unused")
    assert result["unresolved"] == []


def test_proposal_selection_retains_original_row_bindings_without_rewriting_artifact():
    items = [item(external_id=str(i)) for i in range(3)]
    classified = {
        "input_sha256": transaction_items_hash(items),
        "status": "classified",
        "unresolved": [],
        "selected_rows": [2, 3],
        "suggestions": [
            {"rows": [3], "category_id": "food", "tags": ["Daily Expenses"]}
        ],
    }
    result = apply_classification(items, classified)
    assert [r["sources"][0]["external_id"] for r in result] == ["1", "2"]
    assert result[1]["category_id"] == "food"
    assert len(apply_classification(items, classified, select_rows=False)) == 3
    assert items[2].get("category_id") is None
