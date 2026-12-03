"""Gmail participates in the ordinary execution snapshot, permissions and evidence."""

import hashlib
import json

from pydantic import ValidationError

from vestry.attribution.tool_evidence import EvidenceObservation
from vestry.infrastructure.credentials import CredentialError
from vestry.orchestrator.tool_contract import (
    PreparedToolArguments,
    ResourceClaim,
    ToolCatalogSpec,
    ToolDef,
    ToolDisplaySpec,
    ToolEvidenceSpec,
    ToolInputContractError,
    ToolPermissionSpec,
    ToolResultSnapshotPolicy,
    ToolResultSpec,
    ToolRuntimeSpec,
    ToolSemanticsSpec,
)
from vestry.orchestrator.tool_outcome import ToolOutcome
from vestry.orchestrator.tool_policy import PermissionDecision
from vestry.orchestrator.tool_runtime_context import get_active_tool_invocation_context
from vestry.plugins.gmail.contracts import CATALOG, Result
from vestry.plugins.gmail.errors import GmailError
from vestry.plugins.gmail.policy import requires_approval
from vestry.plugins.gmail.runtime import get_gmail_auth
from vestry.plugins.gmail.service import (
    SUMMARY_HEADER_NAMES,
    AttachmentSelectionError,
    GmailService,
)
from vestry.runtime.contracts import ExecutionMode


def _mime_text_values(payload: dict, locator: str = "payload"):
    text = payload.get("body", {}).get("content")
    if text:
        yield f"{locator}.body.content", text, payload.get("part_id")
    for index, part in enumerate(payload.get("parts", [])):
        yield from _mime_text_values(part, f"{locator}.parts.{index}")


def gmail_evidence(output: dict) -> list[EvidenceObservation]:
    observations = []
    messages = [
        (f"messages.{index}", value)
        for index, value in enumerate(output.get("messages", []))
    ]
    messages += [
        (f"threads.{i}.messages.{j}", value)
        for i, thread in enumerate(output.get("threads", []))
        for j, value in enumerate(thread["messages"])
    ]
    messages += [
        (f"drafts.{i}.message", draft["message"])
        for i, draft in enumerate(output.get("drafts", []))
        if draft.get("message")
    ]
    for locator, message in messages:
        payload = message.get("payload") or {}
        readable = message.get("format") == "readable"
        message_headers = (message if readable else payload).get("headers", [])
        header_path = "headers" if readable else "payload.headers"
        revision = hashlib.sha256(
            json.dumps(message, sort_keys=True).encode()
        ).hexdigest()
        title = next(
            (
                header["value"]
                for header in message_headers
                if header["name"].lower() == "subject" and header["value"].strip()
            ),
            "Gmail message",
        )
        values = [
            (f"{header_path}.{i}.value", header["value"], None)
            for i, header in enumerate(message_headers)
            if header["name"].lower() in SUMMARY_HEADER_NAMES
        ]
        if readable:
            values.extend(
                (f"body.{index}.text", part["text"], part["part_id"])
                for index, part in enumerate(message["body"])
            )
        else:
            values.extend(_mime_text_values(payload))
        if message.get("snippet") and not message.get("body"):
            values.append(("snippet", message["snippet"], None))
        for field, text, part_id in values:
            # Empty RFC message headers are valid mail data, not citable text.
            # Keep them in the payload so evidence locators retain their indices.
            if not text.strip():
                continue
            observations.append(
                EvidenceObservation(
                    source="document",
                    kind="observation",
                    label=title,
                    display_value=text,
                    locator=f"{locator}.{field}",
                    url=message.get("url"),
                    source_revision=revision,
                    metadata={
                        "plugin": "gmail",
                        "message_id": message.get("id"),
                        "thread_id": message.get("thread_id"),
                        **({"part_id": part_id} if part_id is not None else {}),
                        "trust": "external_untrusted",
                        "format": message.get("format"),
                        "snippet_only": field == "snippet",
                    },
                )
            )
    attachment = output.get("attachment")
    if attachment and (attachment.get("preview") or "").strip():
        observations.append(
            EvidenceObservation(
                source="document",
                kind="observation",
                label=attachment["filename"],
                display_value=attachment["preview"],
                locator="attachment.preview",
                source_revision=attachment["sha256"],
                metadata={
                    "plugin": "gmail",
                    "message_id": attachment["message_id"],
                    "source_id": attachment["source_id"],
                    "trust": "external_untrusted",
                },
            )
        )
    return observations


def make_gmail_tools(workspace) -> tuple[ToolDef, ...]:
    definitions = []
    for capability in CATALOG:

        def prepare(arguments, _context, _capability=capability):
            try:
                request = _capability.input.model_validate(arguments)
            except ValidationError as exc:
                raise ToolInputContractError(
                    f"gmail_{_capability.name}", cause=exc
                ) from exc
            return PreparedToolArguments(
                handler_arguments={"request": request},
                snapshot_arguments=request.model_dump(mode="json"),
            )

        def permission(context, _capability=capability):
            try:
                preferences = get_gmail_auth().preferences(
                    context.actor_id, for_execution=True
                )
            except GmailError as exc:
                return PermissionDecision.deny(
                    reason="Connect Gmail in Plugins > Gmail to use this tool.",
                    rule_id=exc.code,
                )
            except CredentialError:
                return PermissionDecision.deny(
                    reason="Gmail credentials are unavailable. Reconnect Gmail.",
                    rule_id="gmail-credentials-unavailable",
                )
            if not preferences.tool_enabled(_capability.name):
                return PermissionDecision.deny(
                    reason="Gmail tool is disabled in plugin settings."
                )
            tool = preferences.tools.get(_capability.name)
            mode = (
                tool.approval_mode if tool else None
            ) or preferences.default_tools_approval_mode
            if requires_approval(_capability, mode):
                return PermissionDecision.ask(
                    reason="Gmail action requires approval under your plugin settings.",
                    rule_id="gmail-tool-policy",
                )
            return PermissionDecision.allow()

        def validate_output(value):
            Result.model_validate(value)
            return value

        execution_mode = (
            ExecutionMode.EXTERNAL_WRITE if capability.write else ExecutionMode.READ
        )

        async def handler(arguments: dict, _name=capability.name, _mode=execution_mode):
            context = get_active_tool_invocation_context()
            actor = (context.actor_id or context.user_id) if context else None
            if not actor or not context.session_id:
                raise GmailError("authenticated_chat_required")
            service = GmailService(
                get_gmail_auth(), actor, context.session_id, workspace
            )
            try:
                # Native tools already own dispatch and result validation. MCP
                # remains an external adapter, not an internal transport hop.
                return await service.execute_prepared(_name, arguments["request"])
            except AttachmentSelectionError as exc:
                if exc.details["available_attachments"]:
                    return ToolOutcome.repairable_handler_failure(
                        tool_name=f"gmail_{_name}",
                        error_type=type(exc).__name__,
                        error_code=exc.code,
                        summary=exc.summary,
                        details=exc.details,
                    )
                return ToolOutcome.handler_failed(
                    tool_name=f"gmail_{_name}",
                    error_type=type(exc).__name__,
                    error_code=exc.code,
                    summary=exc.summary,
                )

            except GmailError as exc:
                if exc.code not in {"gmail_not_connected", "reauth_required"}:
                    raise
                return ToolOutcome.handler_failed(
                    tool_name=f"gmail_{_name}",
                    error_type=type(exc).__name__,
                    execution_mode=_mode,
                    error_code=exc.code,
                    summary="Connect Gmail in Plugins > Gmail to continue.",
                )

        definitions.append(
            ToolDef(
                name=f"gmail_{capability.name}",
                input_schema=capability.input.model_json_schema(),
                handler=handler,
                description_builder=capability.description
                + " Connect/reconnect Gmail in Plugins > Gmail if needed.",
                catalog=ToolCatalogSpec(
                    namespace="gmail",
                    exposure=(
                        "direct"
                        if capability.name
                        in {"search_emails", "read_email", "read_email_thread"}
                        else "searchable"
                    ),
                    contract_version="3",
                    permission_class="write" if capability.write else "read",
                    resource_claims=(
                        ResourceClaim(
                            "gmail_mailbox",
                            "*",
                            "write" if capability.write else "read",
                        ),
                    ),
                ),
                runtime=ToolRuntimeSpec(
                    prepare_arguments=prepare,
                    input_validation="preparation",
                    execution_mode=execution_mode,
                ),
                semantics=ToolSemanticsSpec(
                    interrupt_behavior="block" if capability.write else "cancel",
                    is_destructive=(lambda _: True) if capability.destructive else None,
                    is_open_world=lambda _, value=capability.open_world: value,
                ),
                permissions=ToolPermissionSpec(check_permissions=permission),
                results=ToolResultSpec(
                    output_schema=Result.model_json_schema(),
                    validate_output=validate_output,
                    snapshot_policy=ToolResultSnapshotPolicy.REQUIRED,
                ),
                evidence=ToolEvidenceSpec(
                    extractors=(gmail_evidence,),
                    source_override="document",
                    default_summary="Gmail source",
                ),
                display=ToolDisplaySpec(
                    user_facing_name=capability.name.replace("_", " ").capitalize(),
                    group="gmail",
                    search_hint="Gmail email mailbox 邮件 邮箱",
                    capability_kind="action" if capability.write else "read",
                ),
            )
        )
    return tuple(definitions)
