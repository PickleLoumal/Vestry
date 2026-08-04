from __future__ import annotations

from vestry.imports.fx_preflight import suggest_transfer_settlement_from_source


def test_source_settlement_suggestion_preserves_decimal_precision_as_text() -> None:
    suggestion = suggest_transfer_settlement_from_source(
        {
            "transaction_type": "transfer",
            "amount": "9007199254740993.01",
            "currency": "CNY",
        }
    )

    assert suggestion is not None
    assert suggestion["settled_amount"] == "9007199254740993.01"
    assert isinstance(suggestion["settled_amount"], str)
