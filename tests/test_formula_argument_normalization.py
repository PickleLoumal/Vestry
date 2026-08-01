"""Formula argument normalization before schema validation."""

from __future__ import annotations

from vestry.orchestrator.tool_invocation import (
    _normalize_formula_tool_arguments,
    _normalize_schema_encoded_structures,
)


def test_schema_normalization_walks_additional_properties_without_scalar_coercion() -> None:
    schema = {
        "type": "object",
        "properties": {
            "extra_context": {
                "type": "object",
                "additionalProperties": {
                    "type": "object",
                    "properties": {
                        "value": {"type": "number"},
                        "nested": {"type": "object"},
                    },
                    "required": ["value"],
                    "additionalProperties": False,
                },
            }
        },
    }
    normalized = _normalize_schema_encoded_structures(
        {
            "extra_context": {
                "ticket": {
                    "value": 7403,
                    "nested": '{"ok":true}',
                }
            }
        },
        schema,
    )
    assert normalized["extra_context"]["ticket"]["nested"] == {"ok": True}
    # Scalar strings remain untouched at the shared normalizer layer.
    left_as_string = _normalize_schema_encoded_structures(
        {"extra_context": {"ticket": {"value": "7403.00"}}},
        schema,
    )
    assert left_as_string["extra_context"]["ticket"]["value"] == "7403.00"


def test_formula_argument_normalization_coerces_values_and_strips_misplaced_fields() -> None:
    cleaned = _normalize_formula_tool_arguments(
        {
            "formulas": [
                {
                    "formula": "ticket + hotel",
                    "unit": "currency",
                    "currency": "HKD",
                }
            ],
            "extra_context": {
                "ticket": {
                    "value": "7403.00",
                    "evidence_ref": "v108",
                    "unit": "currency",
                    "currency": "HKD",
                    "label": "flight",
                },
                "hotel": {
                    "value": "867.49",
                    "evidence_ref": "v140",
                },
            },
        }
    )
    assert cleaned["extra_context"]["ticket"] == {
        "value": 7403,
        "evidence_ref": "v108",
    }
    assert cleaned["extra_context"]["hotel"] == {
        "value": 867.49,
        "evidence_ref": "v140",
    }
    assert cleaned["formulas"][0]["unit"] == "currency"


def test_formula_argument_normalization_does_not_overflow_or_underflow() -> None:
    too_large = f"1{'0' * 1000}.5"
    normalized = _normalize_formula_tool_arguments(
        {
            "extra_context": {
                "too_large": {"value": too_large},
                "too_small": {"value": "1.5e-1000"},
            }
        }
    )

    assert normalized["extra_context"]["too_large"]["value"] == too_large
    assert normalized["extra_context"]["too_small"]["value"] == "1.5e-1000"
