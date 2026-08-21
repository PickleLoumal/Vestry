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
