from __future__ import annotations

import pytest

from vestry.runtime.provider_tool_projection import (
    project_provider_tools,
    resolve_provider_tool_policy,
)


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
