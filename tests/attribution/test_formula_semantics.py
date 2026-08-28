from __future__ import annotations

import pytest

from vestry.attribution.formula_semantics import infer_formula_quantity_signature


def test_addition_rejects_different_additive_families() -> None:
    with pytest.raises(ValueError, match="additive families"):
        infer_formula_quantity_signature(
            "x0 - x1",
            (
                ("currency", "HKD", "HKD", None, "balance_amount"),
                ("currency", "HKD", "HKD", None, "cash_flow_amount"),
            ),
        )


def test_addition_inherits_one_missing_additive_family() -> None:
    assert infer_formula_quantity_signature(
        "x0 - x1",
        (
            ("currency", "HKD", "HKD", None, "cash_flow_amount"),
            ("currency", "HKD", "HKD", None, None),
        ),
    ) == ("currency", "HKD", "HKD", None, "cash_flow_amount")


def test_fx_conversion_cancels_source_currency() -> None:
    assert infer_formula_quantity_signature(
        "x0 * x1",
        (
            ("currency", "CNY", "CNY", None, "subscription_amount"),
            ("currency", "HKD", "HKD", "CNY", "fx_rate"),
        ),
    ) == ("currency", "HKD", "HKD", None, "subscription_amount")


def test_fx_converted_terms_sum_with_native_amounts() -> None:
    assert infer_formula_quantity_signature(
        "x0 * x1 + x2",
        (
            ("currency", "CNY", "CNY", None, "subscription_amount"),
            ("currency", "HKD", "HKD", "CNY", "fx_rate"),
            ("currency", "HKD", "HKD", None, "subscription_amount"),
        ),
    ) == ("currency", "HKD", "HKD", None, "subscription_amount")


def test_fx_conversion_division_produces_source_currency() -> None:
    assert infer_formula_quantity_signature(
        "x0 / x1",
        (
            ("currency", "HKD", "HKD", None, "subscription_amount"),
            ("currency", "HKD", "HKD", "CNY", "fx_rate"),
        ),
    ) == ("currency", "CNY", "CNY", None, "subscription_amount")


def test_fx_conversion_preserves_duration_denominator() -> None:
    assert infer_formula_quantity_signature(
        "x0 * x1",
        (
            ("currency", "CNY", "CNY", "month", "subscription_amount"),
            ("currency", "HKD", "HKD", "CNY", "fx_rate"),
        ),
    ) == ("currency", "HKD", "HKD", "month", "subscription_amount")


def test_mismatched_fx_pair_still_fails() -> None:
    with pytest.raises(ValueError, match="requires"):
        infer_formula_quantity_signature(
            "x0 * x1",
            (
                ("currency", "USD", "USD", None, "subscription_amount"),
                ("currency", "HKD", "HKD", "CNY", "fx_rate"),
            ),
        )


def test_multiplicative_chain_reduces_matching_duration_dimensions() -> None:
    signatures = (
        ("currency", "HKD", "HKD", None, "budget_amount"),
        ("duration", "day", None, None, "analysis_horizon"),
        ("duration", "day", None, None, "analysis_horizon"),
    )

    assert infer_formula_quantity_signature(
        "x0 * x1 / x2",
        signatures,
    ) == ("currency", "HKD", "HKD", None, "budget_amount")

    with pytest.raises(ValueError, match="multiplication requires"):
        infer_formula_quantity_signature("x0 * x1", signatures[:2])
