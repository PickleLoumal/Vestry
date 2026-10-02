"""Native Memory V2 tools on Vestry's existing invocation and approval path."""
import asyncio

from vestry.orchestrator.runtime_context import get_runtime_user_id
from vestry.orchestrator.tool_contract import (
    ExecutionMode, ResourceClaim, ToolCatalogSpec, ToolDef, ToolDisplaySpec, ToolRuntimeSpec, ToolResultSpec,
)

from .contracts import (ListArguments, NoteArguments, ReadArguments, SearchArguments,
                        ListOutput, ReadOutput, SearchOutput, MemoryArguments)


def memory_tools(service) -> tuple[ToolDef, ...]:
    if not service.config.use_memories or not service.config.dedicated_tools:
        return ()
    definitions = []
    outputs = {"list": ListOutput, "read": ReadOutput,
               "search": SearchOutput, "add_ad_hoc_note": MemoryArguments}
    for name, model, description in (
        ("list", ListArguments, "List immediate files and directories under a path in the Codex memories store."),
        ("read", ReadArguments, "Read a Codex memory file by relative path, optionally starting at a 1-indexed line offset and limiting the number of lines returned."),
        ("search", SearchArguments, "Search Codex memory files for substring matches, optionally normalizing separators or requiring all query substrings on the same line or within a line window."),
        ("add_ad_hoc_note", NoteArguments, "Create one append-only ad-hoc memory note after the user explicitly asks Codex to remember, forget, or update something."),
    ):
        async def handle(arguments, *, call_id: str | None = None, operation=name, schema=model):
            user_id = get_runtime_user_id()
            if not user_id:
                raise RuntimeError("memory tool requires the active authenticated actor")
            parsed = schema.model_validate(arguments)
            if operation == "add_ad_hoc_note":
                return await service.add_ad_hoc_note(user_id, parsed)
            return await asyncio.to_thread(getattr(service.files(user_id), operation), parsed)
        write = name == "add_ad_hoc_note"
        definitions.append(ToolDef(
            name=f"memories_{name}", input_schema=model.model_json_schema(), handler=handle,
            description_builder=description,
            display=ToolDisplaySpec(user_facing_name=f"Memory {name}", capability_kind="action" if write else "read"),
            runtime=ToolRuntimeSpec(execution_mode=ExecutionMode.WORKSPACE_WRITE if write else ExecutionMode.READ),
            results=ToolResultSpec(output_schema=outputs[name].model_json_schema()),
            catalog=ToolCatalogSpec(namespace="memories", permission_class="read",
                resource_claims=(lambda _: (ResourceClaim("memory", get_runtime_user_id() or "", "write"),)) if write else ()),
        ))
    return tuple(definitions)
