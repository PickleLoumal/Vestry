"""Messages tools on Vestry's ordinary approval, snapshot and evidence owners."""

from __future__ import annotations

import base64
import hashlib
import io
import json
from typing import Any
from urllib.parse import quote

from pydantic import TypeAdapter

from vestry.attribution.tool_evidence import EvidenceObservation
from vestry.orchestrator.tool_contract import (
    ResourceClaim,
    ToolCatalogSpec,
    ToolDef,
    ToolDisplaySpec,
    ToolEvidenceSpec,
    ToolPermissionSpec,
    ToolResultSnapshotPolicy,
    ToolResultSpec,
    ToolRuntimeSpec,
    ToolSemanticsSpec,
)
from vestry.orchestrator.tool_outcome import ToolOutcome
from vestry.orchestrator.tool_runtime_context import get_active_tool_invocation_context
from vestry.plugins.messages.contracts import (
    CATALOG,
    REFERENCE_TOOLS,
    ChatActivityResult,
    OverallActivityResult,
    normalize_arguments,
    validate_result,
)
from vestry.plugins.messages.policy import MessagesError
from vestry.plugins.messages.runtime import get_messages_service
from vestry.runtime.contracts import ExecutionMode


def messages_evidence(output: dict[str, Any]) -> list[EvidenceObservation]:
    """Keep source text literal; bank transaction interpretation belongs to the Agent."""
    observations: list[EvidenceObservation] = []
    chats = {chat.get("local_ref"): chat for chat in output.get("chats", [])}
    for index, message in enumerate(output.get("messages", [])):
        chat = chats.get(message.get("chat"), {})
        revision = hashlib.sha256(
            json.dumps(
                {"message": message, "chat_guid": chat.get("chat_guid")},
                ensure_ascii=False,
                sort_keys=True,
            ).encode()
        ).hexdigest()
        metadata = {
            "plugin": "messages",
            "chat_guid": chat.get("chat_guid"),
            "date": message.get("date"),
            "sender_ref": message.get("sender"),
            "source_id": f"messages:{revision}",
            "trust": "external_untrusted",
        }
        for field in ("body", "date"):
            value = message.get(field)
            if not isinstance(value, str) or not value.strip():
                continue
            observations.append(
                EvidenceObservation(
                    source="document",
                    kind="observation",
                    label=f"Messages · {chat.get('display_name') or 'Conversation'}",
                    display_value=value,
                    locator=f"messages.{index}.{field}",
                    source_revision=revision,
                    metadata=metadata,
                )
            )
    if output.get("breakdown") in {"overall", "chat"}:
        revision = hashlib.sha256(
            json.dumps(output, ensure_ascii=False, sort_keys=True).encode()
        ).hexdigest()
        activities = (
            [("overall_activity", output["overall_activity"])]
            if output.get("breakdown") == "overall"
            else [
                (f"chats.{index}", chat)
                for index, chat in enumerate(output.get("chats", []))
            ]
        )
        for locator, activity in activities:
            for field in ("total", "sent", "received"):
                observations.append(
                    EvidenceObservation(
                        source="document",
                        kind="observation",
                        label=f"Messages · {field}",
                        display_value=str(activity[field]),
                        locator=f"{locator}.{field}",
                        source_revision=revision,
                        metadata={
                            "plugin": "messages",
                            "trust": "external_untrusted",
                            "range": output.get("range"),
                            "time_zone": output.get("time_zone"),
                            "chat_guid": activity.get("chat_guid"),
                        },
                    )
                )
    return observations


async def stage_message_image(workspace, output: dict, context) -> dict:
    """Capture approved image bytes once, then replay only owner-scoped references."""
    if workspace is None:
        raise MessagesError("messages_image_workspace_unavailable")
    raw = base64.b64decode(output["data_base64"], validate=True)
    sha = hashlib.sha256(raw).hexdigest()
    source_id = f"messages-image-{sha}"
    scope = {
        "owner_id": context.user_id or context.actor_id,
        "session_id": context.session_id,
    }
    binding = await workspace.session_data_binding(**scope, source_id=source_id)
    mime = output["mime_type"]
    if binding is None:
        await workspace.stage_session_data_file(
            **scope,
            source_id=source_id,
            relative_path=f"messages/{sha}.{mime.split('/')[-1]}",
            media_type=mime,
            handle=io.BytesIO(raw),
            metadata={
                "plugin": "messages",
                "filename": f"Messages image.{mime.split('/')[-1]}",
                "attachment_id": output["id"],
            },
        )
        try:
            await workspace.commit_staged_session_data_files(
                **scope, source_ids=frozenset({source_id})
            )
        except BaseException:
            await workspace.discard_staged_session_data_files(
                **scope, source_ids=frozenset({source_id})
            )
            raise
    return {
        "id": output["id"],
        "image": {
            "source_id": source_id,
            "sha256": sha,
            "byte_length": len(raw),
            "media_type": mime,
            "width": output.get("width"),
            "height": output.get("height"),
            "content_href": f"/agents/sessions/{quote(context.session_id, safe='')}/attachments/{source_id}/content",
        },
    }


def messages_model_view(output: Any) -> Any:
    if not isinstance(output, dict) or not isinstance(output.get("image"), dict):
        return output
    image = output["image"]
    return {
        **output,
        "tool_image_views": [
            {
                "type": "input_image_ref",
                "sourceId": image["source_id"],
                "sha256": image["sha256"],
                "byteLength": image["byte_length"],
                "mediaType": image["media_type"],
                "detail": "high",
            }
        ],
    }


def make_messages_tools(workspace=None) -> tuple[ToolDef, ...]:
    definitions = []
    for capability in CATALOG:
        name = capability.name

        def validate_input(arguments, _name=name):
            return normalize_arguments(_name, arguments)

        def permission(context, _name=name):
            return get_messages_service().permission(context, _name)

        def resolve_approval(arguments, answers, context, _name=name):
            resolved = get_messages_service().resolve_approval(
                _name, arguments, answers, context
            )
            return resolved

        def discard_approval(arguments, context, _name=name):
            return get_messages_service().discard_approval(_name, arguments, context)

        async def handler(arguments, _name=name, _write=capability.write):
            context = get_active_tool_invocation_context()
            try:
                value = await get_messages_service().execute(_name, arguments, context)
                if _name == "read_image":
                    value = await stage_message_image(workspace, value, context)
                return value
            except MessagesError as exc:
                return ToolOutcome.handler_failed(
                    tool_name=f"messages_{_name}",
                    error_type=type(exc).__name__,
                    error_code=exc.code,
                    summary=f"Messages: {exc.message}",
                    diagnostic_exception=exc,
                    execution_mode=ExecutionMode.EXTERNAL_WRITE
                    if _write
                    else ExecutionMode.READ,
                )

        def validate_output(value, _name=name):
            return validate_result(_name, value)

        schema = capability.output.model_json_schema()
        if name == "count_message_activity":
            schema = TypeAdapter(
                OverallActivityResult | ChatActivityResult
            ).json_schema()
        reference = REFERENCE_TOOLS[name]
        definitions.append(
            ToolDef(
                name=f"messages_{name}",
                input_schema=reference["inputSchema"],
                handler=handler,
                description_builder=reference["description"],
                catalog=ToolCatalogSpec(
                    namespace="messages",
                    exposure="searchable",
                    contract_version="2",
                    permission_class="write" if capability.write else "read",
                    resource_claims=(
                        ResourceClaim(
                            "messages", "*", "write" if capability.write else "read"
                        ),
                    ),
                ),
                runtime=ToolRuntimeSpec(
                    execution_mode=ExecutionMode.EXTERNAL_WRITE
                    if capability.write
                    else ExecutionMode.READ
                ),
                semantics=ToolSemanticsSpec(
                    interrupt_behavior="block" if capability.write else "cancel",
                    is_open_world=lambda _, write=capability.write: write,
                    is_destructive=lambda _: False,
                ),
                permissions=ToolPermissionSpec(
                    validate_input=validate_input,
                    check_permissions=permission,
                    resolve_approval=resolve_approval,
                    discard_approval=discard_approval,
                ),
                results=ToolResultSpec(
                    output_schema=schema,
                    validate_output=validate_output,
                    model_projector=messages_model_view,
                    snapshot_policy=ToolResultSnapshotPolicy.REQUIRED,
                ),
                evidence=ToolEvidenceSpec(
                    extractors=(messages_evidence,),
                    source_override="document",
                    default_summary="Messages source",
                ),
                display=ToolDisplaySpec(
                    user_facing_name=name.replace("_", " ").capitalize(),
                    group="messages",
                    search_hint="Messages iMessage SMS RCS text conversation 短信 信息 聊天 银行交易",
                    capability_kind="action"
                    if capability.write
                    else "search"
                    if name in {"find_chats", "search_messages"}
                    else "read",
                ),
            )
        )
    return tuple(definitions)
