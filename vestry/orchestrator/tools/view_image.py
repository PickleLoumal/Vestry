"""Generic local image viewing through the session's immutable file store."""

from typing import Any

from vestry.analysis_runtime.images import ViewImageRequest, ViewImageResult
from vestry.orchestrator.tool_contract import (
    ToolCatalogSpec,
    ToolDef,
    ToolDisplaySpec,
    ToolResultSnapshotPolicy,
    ToolResultSpec,
    ToolSemanticsSpec,
)
from vestry.orchestrator.tool_runtime_context import get_active_tool_invocation_context
from vestry.orchestrator.tools.analysis_workspace import analysis_workspace_scope


def view_image_model_view(output: dict[str, Any]) -> dict[str, Any]:
    image = output["image"]
    return {
        **output,
        "tool_image_views": [
            {
                "type": "input_image_ref",
                "sourceId": image["source_id"],
                **({"name": image["name"]} if image.get("name") else {}),
                "sha256": image["sha256"],
                "byteLength": image["byte_length"],
                "mediaType": image["media_type"],
                "detail": output["detail"],
            }
        ],
    }


def make_view_image_tool(service) -> ToolDef:
    async def handler(arguments: dict[str, Any]) -> dict[str, Any]:
        context = get_active_tool_invocation_context()
        actor = (context.actor_id or context.user_id) if context else None
        if not actor or not context.session_id:
            raise ValueError("Image viewing requires an authenticated chat session")
        return await service.view_image(
            owner_id=actor,
            session_id=context.session_id,
            workspace_scope=analysis_workspace_scope(
                owner_id=actor,
                session_id=context.session_id,
                ledger_id=context.ledger_id,
            ),
            request=arguments,
        )

    return ToolDef(
        name="view_image",
        input_schema=ViewImageRequest.model_json_schema(),
        handler=handler,
        description_builder=(
            "View a local image. Provide either path or source_id. "
            "Paths are relative to the analysis workspace working directory, or absolute "
            "paths within that workspace. source_id selects an uploaded image or published "
            "image artifact in this chat. Render PDFs with analysis_exec and pdftoppm first. "
            "Use detail=original to preserve original-resolution image detail."
        ),
        catalog=ToolCatalogSpec(namespace="analysis", exposure="direct"),
        semantics=ToolSemanticsSpec(interrupt_behavior="cancel"),
        results=ToolResultSpec(
            output_schema=ViewImageResult.model_json_schema(),
            validate_output=lambda value: ViewImageResult.model_validate(
                value
            ).model_dump(mode="json"),
            model_projector=view_image_model_view,
            snapshot_policy=ToolResultSnapshotPolicy.REQUIRED,
        ),
        display=ToolDisplaySpec(
            user_facing_name="View image",
            group="documents",
            model_activity_title=True,
            capability_kind="read",
            collapse_kind="read",
            result_kind="document",
        ),
    )
