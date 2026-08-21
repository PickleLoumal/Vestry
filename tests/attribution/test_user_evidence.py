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


def test_normative_threshold_is_source_bound_and_scope_neutral() -> None:
    (target,) = user_quantity_evidence("目标储蓄率为 15%。")
    (observation,) = user_quantity_evidence("当前储蓄率为 15%。")

    assert target.quantity is not None
    assert target.quantity.semantic_role == "policy_threshold"
    assert target.metadata["source_quote"] == "目标储蓄率为 15%"
    assert target.metadata["semantic_classifier"] == "policy-threshold-v2"
    assert observation.quantity is not None
    assert observation.quantity.semantic_role == "observation"
    assert observation.metadata["source_quote"] == "15%"


def test_postfix_metric_label_binds_only_the_redline_quantity() -> None:
    current, target = user_quantity_evidence(
        "当前储蓄率 4.11% 低于 15% 储蓄率红线。"
    )

    assert current.quantity is not None
    assert current.quantity.semantic_role == "observation"
    assert current.metadata["source_quote"] == "4.11%"
    assert "semantic_classifier" not in current.metadata
    assert target.quantity is not None
    assert target.quantity.semantic_role == "policy_threshold"
    assert target.metadata["source_quote"] == "15% 储蓄率红线"
    assert target.metadata["semantic_classifier"] == "policy-threshold-v2"


def test_postfix_metric_label_does_not_promote_current_or_baseline_observation(
) -> None:
    current, baseline = user_quantity_evidence(
        "当前储蓄率 4.11%，基线储蓄率 6.5%。"  # noqa: RUF001
    )

    for draft in (current, baseline):
        assert draft.quantity is not None
        assert draft.quantity.semantic_role == "observation"
        assert "semantic_classifier" not in draft.metadata


def test_target_direction_binds_only_the_destination_amount_without_comma() -> None:
    current, target = user_quantity_evidence(
        "目标是把当前支出 HKD 1000 降到 HKD 800",
        reporting_currency="HKD",
        reporting_ledger_id="ledger-1",
    )

    assert current.quantity is not None
    assert current.quantity.semantic_role == "observation"
    assert current.metadata["source_quote"] == "HKD 1000"
    assert current.metadata["scope_payload"]["ledger_id"] == "ledger-1"
    assert target.quantity is not None
    assert target.quantity.semantic_role == "policy_threshold"
    assert target.metadata["source_quote"] == "降到 HKD 800"


def test_target_direction_binds_only_the_destination_amount_across_comma() -> None:
    current, target = user_quantity_evidence(
        "当前支出 HKD 1000，目标是降到 HKD 800",  # noqa: RUF001
        reporting_currency="HKD",
        reporting_ledger_id="ledger-1",
    )

    assert current.quantity is not None
    assert current.quantity.semantic_role == "observation"
    assert target.quantity is not None
    assert target.quantity.semantic_role == "policy_threshold"
    assert target.metadata["source_quote"] == "降到 HKD 800"


def test_english_target_direction_binds_only_the_destination_amount() -> None:
    current, target = user_quantity_evidence(
        "Our goal is to reduce current spend from HKD 1000 to HKD 800.",
        reporting_currency="HKD",
        reporting_ledger_id="ledger-1",
    )

    assert current.quantity is not None
    assert current.quantity.semantic_role == "observation"
    assert target.quantity is not None
    assert target.quantity.semantic_role == "policy_threshold"
    assert target.metadata["source_quote"] == (
        "reduce current spend from HKD 1000 to HKD 800"
    )


def test_local_upper_and_lower_bound_words_bind_their_amounts() -> None:
    chinese_cap, chinese_floor = user_quantity_evidence(
        "每月支出上限 HKD 800，收入至少 HKD 1000",  # noqa: RUF001
        reporting_currency="HKD",
        reporting_ledger_id="ledger-1",
    )
    english_cap, english_floor = user_quantity_evidence(
        "Expense cap is HKD 800; income must be at least HKD 1000.",
        reporting_currency="HKD",
        reporting_ledger_id="ledger-1",
    )

    for draft in (chinese_cap, chinese_floor, english_cap, english_floor):
        assert draft.quantity is not None
        assert draft.quantity.semantic_role == "policy_threshold"


def test_observed_direction_remains_scope_bound_observation() -> None:
    before, after = user_quantity_evidence(
        "实际支出已从 HKD 1000 降到 HKD 800",
        reporting_currency="HKD",
        reporting_ledger_id="ledger-1",
    )

    for draft in (before, after):
        assert draft.quantity is not None
        assert draft.quantity.semantic_role == "observation"
        assert draft.metadata["scope_payload"]["ledger_id"] == "ledger-1"
        assert "semantic_classifier" not in draft.metadata


def test_colloquial_rent_amount_binds_to_reporting_currency() -> None:
    query = (
        "我这个月住酒店花了多少钱？其实房东说体谅我，"  # noqa: RUF001
        "所以下个月房租只需要付1500块。于是，如果我的房租是按照账面计算的话，"  # noqa: RUF001
        "这个酒店实际上花了多少？"  # noqa: RUF001
    )

    (rent_paid,) = user_quantity_evidence(
        query,
        reporting_currency="HKD",
        reporting_ledger_id="ledger-1",
    )

    assert rent_paid.quantity is not None
    assert rent_paid.quantity.dimension == "currency"
    assert rent_paid.quantity.currency == "HKD"
    assert rent_paid.quantity.semantic_role == "observation"
    assert rent_paid.metadata["unit_inference_source"] == (
        "ledger_reporting_currency"
    )
    assert rent_paid.metadata["scope_payload"]["ledger_id"] == "ledger-1"
