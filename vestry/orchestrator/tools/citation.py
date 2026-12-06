"""Read-only citation feedback on a draft using the current turn's evidence."""

import asyncio

from vestry.attribution.verification import check_citation_draft
from vestry.orchestrator.tool_contract import (
    PreparedToolArguments,
    ToolCatalogSpec,
    ToolDef,
    ToolDisplaySpec,
    ToolInputRepairError,
    ToolResultSnapshotPolicy,
    ToolResultSpec,
    ToolRuntimeSpec,
    ToolSemanticsSpec,
)
from vestry.orchestrator.tool_result_store import DEFAULT_MODEL_TOOL_RESULT_CHARS


def _prepare(arguments, context):
    markdown = arguments["markdown"]
    if not markdown.strip():
        raise ToolInputRepairError("Supply the Markdown draft to check.")
    return PreparedToolArguments(
        handler_arguments={
            "markdown": markdown,
            "evidence": context.attribution_run.freeze(),
        },
        snapshot_arguments=arguments,
    )


async def _handle(arguments):
    return await asyncio.to_thread(check_citation_draft, arguments["markdown"], arguments["evidence"])


CITATION_CHECK_TOOL = ToolDef(
    name="citation_check",
    description_builder=(
        "Check the exact Markdown draft against this turn's evidence before answering. "
        "Returns citation and quantity issues with the affected claims."
    ),
    input_schema={
        "type": "object",
        "properties": {"markdown": {"type": "string", "minLength": 1}},
        "required": ["markdown"],
        "additionalProperties": False,
    },
    handler=_handle,
    runtime=ToolRuntimeSpec(prepare_arguments=_prepare, requires_committed_response=True),
    semantics=ToolSemanticsSpec(interrupt_behavior="cancel"),
    display=ToolDisplaySpec(
        user_facing_name="Check answer citations",
        group="skills",
        capability_kind="read",
    ),
    results=ToolResultSpec(
        persist_above_chars=DEFAULT_MODEL_TOOL_RESULT_CHARS,
        snapshot_policy=ToolResultSnapshotPolicy.NONE,
    ),
    catalog=ToolCatalogSpec(exposure="searchable"),
)
