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


def record(**changes):
    return {
        "id": "posted",
        "account_id": "account",
        "counter_account_id": None,
        "date": "2026-01-01",
        "type": "expense",
        "entry_kind": "expense",
        "amount": "10.20",
        "currency": "CNY",
        "source_identities": [],
        **changes,
    }


@pytest.mark.parametrize("provider", ["bank", "wallet", "spreadsheet"])
def test_exact_occurrence_and_repeated_rows_are_matched_for_every_source(provider):
    stored = record(
        source_identities=[{"provider": provider, "external_id": "source-1"}]
    )
    matches = match_import_items([item(provider), item(provider)], [stored])
    assert [m.kind for m in matches] == ["imported", "repeated_source"]
    assert matches[1].duplicate_of_row == 1


def test_known_different_occurrences_are_not_collapsed_by_identical_values():
    stored = record(source_identities=[{"provider": "bank", "external_id": "other"}])
    assert match_import_items([item()], [stored]) == []


def test_source_namespace_and_account_are_part_of_identity():
    other_provider = record(
        source_identities=[{"provider": "wallet", "external_id": "source-1"}]
    )
    assert (
        match_import_items([item()], [other_provider])[0].kind == "possible_duplicate"
    )
    other_account = record(
        account_id="other",
        source_identities=[{"provider": "bank", "external_id": "source-1"}],
    )
    assert match_import_items([item()], [other_account]) == []


def test_explicit_source_account_scopes_distinct_occurrences():
    source = {"provider": "gmail", "external_id": "notice", "account_id": "linked"}
    stored = record(source_identities=[source])
    for account, external_id, expected in [
        ("linked", "notice", ["imported"]),
        ("linked", "different-notice", []),
        ("another", "notice", ["possible_duplicate"]),
    ]:
        tx = item(
            sources=[{**source, "account_id": account, "external_id": external_id}]
        )
        assert [m.kind for m in match_import_items([tx], [stored])] == expected


def test_native_fx_match_is_only_possible_and_keeps_direction():
    stored = record(
        amount="11.25", currency="HKD", original_amount="10.20", original_currency="CNY"
    )
    assert match_import_items([item()], [stored])[0].kind == "possible_duplicate"
    assert match_import_items([item(type="income")], [stored]) == []


def test_transfer_matching_keeps_both_accounts():
    tx = item(type="transfer", destination_account_id="destination")
    assert (
        match_import_items(
            [tx], [record(type="transfer", counter_account_id="destination")]
        )[0].kind
        == "possible_duplicate"
    )
    assert (
        match_import_items(
            [tx], [record(type="transfer", counter_account_id="another")]
        )
        == []
    )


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
