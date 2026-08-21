"""Formula argument normalization before schema validation."""

from __future__ import annotations

import pytest

from vestry.orchestrator.tool_contract import ToolDef
from vestry.orchestrator.tool_invocation import (
    ToolInvocationResolutionError,
    _normalize_schema_encoded_structures,
    validate_tool_arguments,
)
from vestry.orchestrator.tools.spec import _QUANT_TOOLS


def test_schema_normalization_walks_additional_properties_without_scalar_coercion(
) -> None:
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


def test_formula_contract_rejects_legacy_value_plus_evidence_ref() -> None:
    schema = next(
        tool for tool in _QUANT_TOOLS if tool["name"] == "quant_eval_formula"
    )
    formula = ToolDef(
        name="quant_eval_formula",
        input_schema=schema["parameters"],
        handler=None,
    )

    with pytest.raises(ToolInvocationResolutionError):
        validate_tool_arguments(
            formula,
            {
                "formulas": [
                    {
                        "formula": "ticket",
                        "unit": "currency",
                        "currency": "HKD",
                    }
                ],
                "extra_context": {
                    "ticket": {"value": 7403, "evidence_ref": "v108"}
                },
            },
        )
