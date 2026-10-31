import pytest

from vestry.application.services.transaction_provenance import (
    TransactionSource,
    normalize_transaction_provenance,
)


def test_source_identity_is_stable_scoped_and_not_a_reserved_domain():
    source = TransactionSource(provider="wechat", external_id=" occurrence-1 ")
    assert source.external_id == "occurrence-1"

    a = normalize_transaction_provenance(
        {"source_account_id": "account-a", "sources": [source.model_dump()]}
    )
    b = normalize_transaction_provenance(
        {"source_account_id": "account-a", "sources": [source.model_dump()]}
    )
    assert a == b
    assert "idempotency_key" not in a
    assert a["sources"][0]["provider"] == "wechat"
    assert a["sources"][0]["external_id"] == "occurrence-1"
    with pytest.raises(ValueError, match="domain-managed"):
        normalize_transaction_provenance(
            {
                "source_account_id": "account-a",
                "source_type": "goal",
                "sources": [source.model_dump()],
            }
        )


def test_merged_transfer_keeps_both_source_occurrences():
    sources = [
        {
            "provider": "bank",
            "external_id": "outgoing-id",
            "account_id": "source-account",
        },
        {
            "provider": "bank",
            "external_id": " incoming-id ",
            "account_id": "destination-account",
        },
    ]
    payload = normalize_transaction_provenance(
        {
            "type": "transfer",
            "source_account_id": "source-account",
            "destination_account_id": "destination-account",
            "sources": sources,
        }
    )
    assert [s["external_id"] for s in payload["sources"]] == [
        "outgoing-id",
        "incoming-id",
    ]
    assert [s["account_id"] for s in payload["sources"]] == [
        "source-account",
        "destination-account",
    ]


@pytest.mark.parametrize(
    "kind,entry_kind", [("income", "income"), ("expense", "adjustment")]
)
def test_balance_adjustment_preserves_posting_direction_and_exclusions(
    kind, entry_kind
):
    payload = normalize_transaction_provenance(
        {
            "type": kind,
            "source_account_id": "account-a",
            "amount": "12",
            "sources": [
                {
                    "provider": "cookie",
                    "external_id": "balance-1",
                    "record_kind": "balance_adjustment",
                }
            ],
        }
    )
    assert payload["entry_kind"] == entry_kind
    assert payload["exclude_from_budget"] and payload["exclude_from_ei"]
    assert payload["category_id"] is None
