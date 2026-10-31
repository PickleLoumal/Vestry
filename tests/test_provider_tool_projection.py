from __future__ import annotations

import pytest

from vestry.runtime.provider_tool_projection import (
    project_provider_tools,
    resolve_provider_tool_policy,
)


def test_deepseek_disables_strict_without_rewriting_domain_schema():
    from copy import deepcopy

    from jsonschema import Draft202012Validator

    schema = {
        "type": "object",
        "additionalProperties": False,
        "$defs": {
            "Filters": {
                "type": "object",
                "properties": {"date": {"type": "string"}},
                "additionalProperties": False,
            }
        },
        "properties": {"filters": {"$ref": "#/$defs/Filters"}},
    }
    original = deepcopy(schema)
    tool = {"type": "function", "name": "query", "parameters": schema, "strict": True}
    projected = project_provider_tools("deepseek", (tool,)).mutable_declarations()[0]
    assert projected["strict"] is False
    assert projected["parameters"] == original == schema
    validator = Draft202012Validator(projected["parameters"])
    assert validator.is_valid({})
    assert validator.is_valid({"filters": {}})
    assert not validator.is_valid({"filters": {"date": None}})


@pytest.mark.parametrize("provider", ("deepseek", "glm", "qwen"))
def test_function_tools_require_a_json_schema_object_root(provider: str) -> None:
    with pytest.raises(TypeError, match="JSON Schema object root"):
        project_provider_tools(
            provider,
            (
                {
                    "type": "function",
                    "name": "financial_mission_query",
                    "parameters": {"type": None, "properties": {}},
                },
            ),
        )


@pytest.mark.parametrize("provider", ("deepseek", "glm", "qwen"))
def test_analysis_workspace_controls_project_as_provider_neutral_functions(
    provider: str,
) -> None:
    projection = project_provider_tools(
        provider,
        (
            *(
                {
                    "type": "function",
                    "name": name,
                    "parameters": {"type": "object", "properties": {}},
                }
                for name in ("analysis_exec", "analysis_write")
            ),
            {"type": "code_interpreter"},
        ),
    )

    if projection.wire_format == "responses":
        names = [declaration["name"] for declaration in projection.declarations]
    else:
        names = [
            declaration["function"]["name"] for declaration in projection.declarations
        ]

    assert names == ["analysis_exec", "analysis_write"]


def test_deepseek_required_choice_accepts_native_web_search_only() -> None:
    policy = resolve_provider_tool_policy(
        "deepseek",
        ({"type": "web_search"},),
        "required",
    )

    assert policy.requires_call is True
    assert policy.selection == "required"
    assert policy.allowed_names == frozenset()
