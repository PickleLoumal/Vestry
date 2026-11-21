from copy import deepcopy
from decimal import Decimal

import pytest

from vestry.attribution.compiler import AnswerAttributor
from vestry.attribution.contracts import (
    AttributedAnswer,
    CanonicalQuantity,
    EvidenceDraft,
    EvidenceItem,
)
from vestry.attribution.financial_evidence import format_currency
from vestry.attribution.run import AttributionRun
from vestry.attribution.user_evidence import user_quantity_evidence


@pytest.mark.parametrize(
    ("value", "currency", "expected"),
    [
        ("117605.72", "HKD", "117,605.72 HKD"),
        ("21000", "HKD", "21,000.00 HKD"),
        ("-1234.56", "HKD", "-1,234.56 HKD"),
        ("-0.001", "HKD", "0.00 HKD"),
        ("9007199254740993.12", "HKD", "9,007,199,254,740,993.12 HKD"),
        ("1234.5", "USD", "1,234.50 USD"),
        ("1234.5", "CNY", "1,234.50 CNY"),
        ("1234", "JPY", "1,234 JPY"),
        ("1234.567", "KWD", "1,234.567 KWD"),
    ],
)
def test_money_display_has_one_decimal_preserving_policy(value, currency, expected):
    assert format_currency(value, currency) == expected


@pytest.mark.parametrize("text", ["10000 HKD", "HKD 10,000", "10000 港元"])
def test_user_money_formats_display_without_rewriting_source(text):
    (draft,) = user_quantity_evidence(text)
    assert draft.display_value == "10,000.00 HKD"
    assert draft.quantity.decimal_value == Decimal("10000")
    assert draft.metadata["source_quote"] == text


def historical_answer(
    value="31701.46",
    display="HKD 31,701.46/月",
    per_unit="month",
    metadata=None,
    measure=None,
):
    run = AttributionRun.open(run_id="money-history", session_id="money-session")
    (handle,) = run.ingest_tool_result(
        call_id="old-producer",
        tool_name="ledger",
        drafts=(
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label="Monthly expenses",
                display_value=display,
                quantity=CanonicalQuantity(
                    decimal_value=Decimal(value),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                    per_unit=per_unit,
                    measure=measure,
                ),
                source_revision="bank-snapshot-1",
                locator="monthly_expense",
                metadata=metadata
                if metadata is not None
                else {"statement_balance": "9007199254740993.12"},
            ),
        ),
    )
    return AnswerAttributor.compile(
        raw_markdown=f"Expenses: [{handle.display_value}](value:{handle.alias}).",
        evidence=run.freeze(),
    )


def test_history_gets_current_display_without_changing_proof_or_hashes():
    answer = historical_answer()
    payload = answer.model_dump(mode="json")
    old = deepcopy(payload)
    for item in old["attribution"]["evidence"]:
        item.pop("presentation", None)
    restored = AttributedAnswer.model_validate(old, strict=False)
    evidence = restored.attribution.evidence[0]
    assert evidence.presentation.value == "31,701.46 HKD/month"
    assert (
        evidence.presentation.amounts["statement_balance"]
        == "9,007,199,254,740,993.12 HKD"
    )
    assert evidence.display_value == "HKD 31,701.46/月"
    assert evidence.evidence_id == answer.attribution.evidence[0].evidence_id
    assert evidence.quantity == answer.attribution.evidence[0].quantity
    assert restored.attribution.graph_hash == answer.attribution.graph_hash
    assert restored.document == answer.document
    assert old["attribution"]["evidence"][0].get("presentation") is None


def test_server_recomputes_presentation_instead_of_trusting_unhashed_text():
    item = historical_answer().attribution.evidence[0].model_dump(mode="json")
    item["presentation"] = {"value": "0.00 HKD", "amounts": {}}
    restored = EvidenceItem.model_validate(item, strict=False)
    assert restored.presentation.value == "31,701.46 HKD/month"
    assert restored.quantity.decimal_value == Decimal("31701.46")
    assert restored.evidence_id == item["evidence_id"]
    assert restored.display_value == item["display_value"]


@pytest.mark.parametrize(
    "value,base,expected",
    [
        ("1.1684000492095947", "CNY", "1.168400 HKD/CNY"),
        ("7.846199989318848", "USD", "7.846200 HKD/USD"),
        ("0.0000000317", "JPY", "0.000000032 HKD/JPY"),
    ],
)
def test_fx_presentation_uses_rate_precision_without_mutating_source_proof(
    value, base, expected
):
    answer = historical_answer(
        value=value, display=f"HKD {value}/{base}", per_unit=base, measure="fx_rate"
    )
    payload = answer.model_dump(mode="json")
    evidence = payload["attribution"]["evidence"][0]
    original_quantity = evidence["quantity"]
    evidence["presentation"] = {"value": "1.17 HKD/CNY", "amounts": {}}
    restored = EvidenceItem.model_validate(evidence, strict=False)
    assert restored.presentation.value == expected
    assert restored.quantity.decimal_value == Decimal(value)
    assert restored.quantity.model_dump(mode="json") == original_quantity
    assert restored.display_value == f"HKD {value}/{base}"


def test_session_history_projects_money_without_rewriting_persisted_evidence():
    from vestry.application.services.analysis import _normalize_session_history_item

    payload = historical_answer().model_dump(mode="json")
    for item in payload["attribution"]["evidence"]:
        item.pop("presentation", None)
    before = deepcopy(payload)
    restored = _normalize_session_history_item(
        {**payload, "id": "old-history", "success": True}
    )
    assert (
        restored["attribution"]["evidence"][0]["presentation"]["value"]
        == "31,701.46 HKD/month"
    )
    assert restored["attribution"]["graph_hash"] == before["attribution"]["graph_hash"]
    assert restored["document"] == before["document"]
    assert payload == before


@pytest.mark.parametrize("transaction_type,sign", [("expense", "-"), ("income", "+")])
def test_transaction_detail_sign_preserves_precision_beyond_decimal_context(
    transaction_type, sign
):
    amount = "123456789012345678901234567890.12"
    answer = historical_answer(
        value=amount,
        display=amount + " HKD",
        per_unit=None,
        metadata={"transaction_type": transaction_type},
    )
    assert answer.attribution.evidence[0].presentation.amounts[
        "transaction_amount"
    ] == (sign + "123,456,789,012,345,678,901,234,567,890.12 HKD")


def test_metadata_projection_retains_original_currency_and_ignores_invalid_amounts():
    answer = historical_answer(
        metadata={
            "detail": {
                "original_amount": "1234.56",
                "original_currency": "USD",
                "fee_per_period": "9.99",
            },
            "settled_amount": "NaN",
            "statement_balance": None,
        }
    )
    assert answer.attribution.evidence[0].presentation.amounts == {
        "original_amount": "1,234.56 USD",
        "fee_per_period": "9.99 HKD",
    }
