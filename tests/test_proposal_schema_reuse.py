from vestry.application.services.proposal_models import (
    GroupedProposalToolResult,
    grouped_proposal_tool_output_schema,
)


def test_proposal_schema_reuse_preserves_nested_caller_isolation():
    expected = GroupedProposalToolResult.model_json_schema()
    first = grouped_proposal_tool_output_schema()
    assert first == expected
    first["$defs"].clear()
    first["required"].clear()
    assert grouped_proposal_tool_output_schema() == expected
