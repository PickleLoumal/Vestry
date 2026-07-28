from __future__ import annotations

from vestry.attribution.scope import (
    formula_scope_payload,
    scope_payload_with_fingerprint,
)
from vestry.attribution.user_evidence import (
    query_requires_reporting_currency,
    user_quantity_evidence,
)


def test_user_money_uses_ledger_currency_only_when_context_requires_it() -> None:
    (inferred,) = user_quantity_evidence(
        "我预估这个月预算16000，都超在哪些地方了？",  # noqa: RUF001
        reporting_currency="HKD",
        reporting_ledger_id="ledger-1",
    )
    (explicit,) = user_quantity_evidence(
        "预算 CHF 16000",
        reporting_currency="HKD",
        reporting_ledger_id="ledger-1",
    )
    (scalar,) = user_quantity_evidence(
        "编号16000",
        reporting_currency="HKD",
        reporting_ledger_id="ledger-1",
    )

    assert inferred.display_value == "HKD 16,000.00"
    assert inferred.quantity is not None
    assert inferred.quantity.currency == "HKD"
    assert inferred.metadata["source_quote"] == "16000"
    assert inferred.metadata["unit_inference_source"] == "ledger_reporting_currency"
    assert inferred.metadata["reporting_ledger_id"] == "ledger-1"
    assert inferred.metadata["scope_payload"] == {
        "entity_scope": "ledger:ledger-1",
        "input_currency": "HKD",
        "ledger_id": "ledger-1",
        "reporting_currency": "HKD",
        "scope_kind": "user_input",
    }
    assert isinstance(inferred.metadata["scope_fingerprint"], str)
    assert explicit.quantity is not None
    assert explicit.quantity.currency == "CHF"
    assert explicit.metadata["ledger_id"] == "ledger-1"
    assert scalar.quantity is not None
    assert scalar.quantity.dimension == "scalar"


def test_user_money_inference_rejects_counts_ordinals_and_rates() -> None:
    for query in (
        "本月支出有10笔",
        "预算分成3类",
        "餐饮预算排名第2",
        "收入增长15",
    ):
        (draft,) = user_quantity_evidence(
            query,
            reporting_currency="HKD",
            reporting_ledger_id="ledger-1",
        )
        assert draft.quantity is not None
        assert draft.quantity.dimension == "scalar"
        assert "unit_inference_source" not in draft.metadata
        assert query_requires_reporting_currency(query) is False

    assert query_requires_reporting_currency("本月预算16000") is True


def test_equal_user_amounts_keep_independent_source_spans() -> None:
    drafts = user_quantity_evidence(
        "预算16000，实际支出16000",  # noqa: RUF001
        reporting_currency="HKD",
        reporting_ledger_id="ledger-1",
    )

    assert len(drafts) == 2
    assert [draft.locator for draft in drafts] == [
        "/user-query/bytes/6:11",
        "/user-query/bytes/26:31",
    ]


def test_untyped_money_requires_an_exact_reporting_ledger_identity() -> None:
    (draft,) = user_quantity_evidence(
        "预算16000",
        reporting_currency="HKD",
    )

    assert draft.quantity is not None
    assert draft.quantity.dimension == "scalar"


def test_card_last4_is_an_identifier_not_a_quantity() -> None:
    assert (
        user_quantity_evidence(
            "账户：HSBC Mastercard ···3197（尾号 3197）",  # noqa: RUF001
            reporting_currency="HKD",
            reporting_ledger_id="ledger-1",
        )
        == ()
    )


def test_explicit_money_uses_selected_ledger_scope_without_currency_inference() -> None:
    (draft,) = user_quantity_evidence(
        "预算 CHF 16000",
        reporting_ledger_id="ledger-1",
    )

    assert draft.quantity is not None
    assert draft.quantity.currency == "CHF"
    assert draft.metadata["scope_payload"] == {
        "entity_scope": "ledger:ledger-1",
        "input_currency": "CHF",
        "ledger_id": "ledger-1",
        "scope_kind": "user_input",
    }


def test_user_budget_scope_can_compare_with_same_ledger_financial_scope() -> None:
    (budget,) = user_quantity_evidence(
        "本月预算16000",
        reporting_currency="HKD",
        reporting_ledger_id="ledger-1",
    )
    ledger_scope = scope_payload_with_fingerprint(
        {
            "ledger_id": "ledger-1",
            "entity_scope": "ledger:ledger-1",
            "reporting_currency": "HKD",
            "window": {"start_date": "2026-07-01", "end_date": "2026-07-27"},
        }
    )

    comparison = formula_scope_payload(
        [
            {
                **budget.metadata["scope_payload"],
                "scope_fingerprint": budget.metadata["scope_fingerprint"],
            },
            ledger_scope,
        ],
        relation="comparison",
    )

    assert comparison is not None
    assert comparison["ledger_id"] == "ledger-1"
    assert comparison["entity_scope"] == "ledger:ledger-1"
