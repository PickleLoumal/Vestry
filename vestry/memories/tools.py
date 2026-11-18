"""Knowledge and source tools on Vestry's existing invocation path."""

import asyncio
import json

from vestry.attribution.contracts import CanonicalLiteral, LiteralSemanticKey
from vestry.attribution.tool_evidence import EvidenceObservation
from vestry.orchestrator.runtime_context import (
    get_runtime_user_id,
    get_suggestion_sources,
)
from vestry.orchestrator.tool_contract import (
    ExecutionMode,
    ResourceClaim,
    ToolCatalogSpec,
    ToolDef,
    ToolDisplaySpec,
    ToolEvidenceSpec,
    ToolInputRepairError,
    ToolResultSnapshotPolicy,
    ToolResultSpec,
    ToolRuntimeSpec,
)

from .contracts import (
    ListArguments,
    ListOutput,
    MemoryArguments,
    ReadArguments,
    ReadOutput,
    SearchArguments,
    SearchOutput,
)
from .wiki import (
    CITE,
    WikiDeleteArguments,
    WikiDeleteOutput,
    WikiOrganization,
    WikiPageEdit,
    WikiSaveArguments,
    WikiWrite,
    preferences,
)


def _read_evidence(output):
    content = output["content"]
    if not content.strip():
        return []
    return [
        EvidenceObservation(
            source="document",
            source_authority="historical_profile",
            kind="context",
            label=output["path"],
            display_value=content,
            locator="content",
            literal=CanonicalLiteral(
                lexical_value=content,
                datatype="string",
                semantic_key=LiteralSemanticKey(
                    field_id="memory_excerpt", entity_id=output["path"]
                ),
            ),
            metadata={
                "path": output["path"],
                "start_line_number": output["start_line_number"],
                "source_kind": "memory",
                "historical": True,
            },
        )
    ]


def _read_for_model(output):
    """Expose citation-ready source lines; UI and stored results keep raw text."""
    result = dict(output)
    evidence = result.pop("evidence", ())
    if evidence:
        # Content/line metadata retain Memory's existing UI contract. Inline
        # citations select the same run-owned source/proof as every other tool.
        result["source_citation"] = {
            "citation_marker": f"[cite:{evidence[0]['model_ref']}]",
            "source_authority": "historical_profile",
        }
    # Use the same physical LF/CRLF lines as LocalMemories.read offsets.
    lines = [line.removesuffix("\r") for line in output["content"].split("\n")]
    if lines[-1] == "":
        lines.pop()
    offset = output["start_line_number"]
    if output["path"].startswith("knowledge/") and lines[:1] == ["---"]:
        try:
            end = lines.index("---", 1)
        except ValueError:
            pass  # A requested excerpt can end inside the header.
        else:
            result["sources"] = json.loads("\n".join(lines[1:end]))["sources"]
            lines = lines[end + 1 :]
            offset += end + 1
    result["start_line_number"] = offset
    if output["path"].startswith("knowledge/"):
        lines = [CITE.sub("", line) for line in lines]
    result["content"] = "\n".join(
        f"L{number}: {line}" for number, line in enumerate(lines, offset)
    )
    return result


def _edit_for_model(output):
    # The transcript owns the published diff. Do not duplicate before/after
    # bodies and patches in the model's context on every memory edit.
    result = {key: value for key, value in output.items() if key != "changes"}
    if "citation" in result:
        first = result["citation"]["line_start"]
        result["body"] = "\n".join(
            f"L{number}: {CITE.sub('', line)}"
            for number, line in enumerate(result["body"].splitlines(), first)
        )
    return result


def _search_for_model(output):
    if output.get("role") is None:
        return output
    from vestry.runtime.transcript_items import model_message_text

    matches = []
    for match in output["matches"]:
        lines = []
        for number, line in enumerate(
            match["content"].splitlines(), match["content_start_line_number"]
        ):
            try:
                payload = json.loads(line).get("payload", {})
            except (ValueError, AttributeError):
                continue
            if isinstance(payload, dict) and payload.get("role") == output["role"]:
                lines.append(
                    f"L{number}: {model_message_text(payload.get('content', []))}"
                )
        matches.append({**match, "content": "\n".join(lines)})
    return {**output, "matches": matches}


def memory_tools(service) -> tuple[ToolDef, ...]:
    if not service.config.use_memories:
        return ()
    definitions = []
    outputs = {
        "list": ListOutput,
        "read": ReadOutput,
        "search": SearchOutput,
        "save_page": WikiPageEdit,
        "delete_page": WikiDeleteOutput,
        "organize": WikiOrganization,
    }
    for name, model, description in (
        (
            "list",
            ListArguments,
            "Explore the current actor's knowledge wiki and source directories. "
            "Start with knowledge/. sessions/ returns conversation titles and "
            "published "
            "source update times, newest first; use this for recent conversations, "
            "not date-string searches in JSONL.",
        ),
        (
            "read",
            ReadArguments,
            "Read a linked knowledge page or cited original source. Content includes "
            "original L<number> line labels for citations; no line counting or "
            "follow-up search is needed. Optionally request an exact line range.",
        ),
        (
            "search",
            SearchArguments,
            "Search effective knowledge by default. Specify a sessions/ path only "
            "to inspect historical source evidence. Pass selected session paths "
            "together "
            "and role=user to read user messages in one call; queries may be omitted. "
            "Do not search JSON role/session_meta syntax or repeat searches per file.",
        ),
        (
            "organize",
            MemoryArguments,
            "Organize memory from new or recent conversations after an explicit "
            "user request. Starts now using the same organization pipeline as Memory "
            "settings: extracts unprocessed conversations, consolidates topics, "
            "then publishes. Waits for the result and returns actual updated topics "
            "and failures. Report that result, not a promise of a later notification. "
            "This processes conversations, not a fresh ledger query; use VQL for "
            "current transactions. Do not start a parallel scan/save loop. For one "
            "specific correction use save_page instead.",
        ),
        (
            "save_page",
            WikiSaveArguments,
            "Remember or correct knowledge after an explicit user request. "
            "Create a topic without page_id; edit an existing topic by page_id. "
            "Use stable [[group/slug|title]] links. Sources on existing pages are "
            "preserved. Returns saved body with citation-ready line labels and "
            "citation "
            "coordinates. No reread/search to locate the saved text is needed. "
            "No revision or checksum is required.",
        ),
        (
            "delete_page",
            WikiDeleteArguments,
            "Forget a topic immediately by page_id after an explicit user request; "
            "removes backlinks and prevents automatic recreation. "
            "No revision or checksum is required.",
        ),
    ):

        async def handle(
            arguments,
            *,
            call_id: str | None = None,  # noqa: ARG001 - shared invocation protocol
            operation=name,
            schema=model,
        ):
            user_id = get_runtime_user_id()
            if not user_id:
                raise RuntimeError(
                    "memory tool requires the active authenticated actor"
                )
            parsed = schema.model_validate(arguments)
            sources = get_suggestion_sources()
            if sources is not None and "conversations" not in sources:
                if operation in {"list", "search"} and parsed.path is None:
                    parsed = parsed.model_copy(update={"path": "knowledge/"})
                path = getattr(parsed, "path", None)
                paths = path if isinstance(path, list) else [path] if path else []
                if any(
                    p.rstrip("/") in {"sessions", "notes/sessions"}
                    or p.startswith(("sessions/", "notes/sessions/"))
                    for p in paths
                ):
                    raise ToolInputRepairError(
                        "Conversation sources are excluded from suggested prompts"
                    )
            if (
                operation in {"read", "search"}
                and not preferences(service.files(user_id).root).use_in_answers
            ):
                raise RuntimeError("Memory use is disabled in your settings")
            if operation == "organize":
                organization = await asyncio.shield(service.start_organization(user_id))
                return organization.model_dump()
            if operation == "save_page":
                request = WikiWrite.model_validate(
                    parsed.model_dump(exclude={"page_id"})
                )
                try:
                    result = await service.edit_page(
                        user_id, request, page_id=parsed.page_id
                    )
                except (FileNotFoundError, ValueError) as exc:
                    raise ToolInputRepairError(
                        str(exc),
                        details={"page_id": parsed.page_id, "published": False},
                    ) from exc
                return result.model_dump()
            if operation == "delete_page":
                try:
                    result = await service.edit_page(
                        user_id, None, page_id=parsed.page_id
                    )
                except (FileNotFoundError, ValueError) as exc:
                    raise ToolInputRepairError(
                        str(exc),
                        details={"page_id": parsed.page_id, "published": False},
                    ) from exc
                return WikiDeleteOutput(
                    id=result.page.id, title=result.page.title, changes=result.changes
                ).model_dump()
            try:
                return await service.query(user_id, parsed)
            except FileNotFoundError as exc:
                raise ToolInputRepairError(
                    str(exc) + " List knowledge/ to find existing paths.",
                    details={"path": parsed.path},
                ) from exc
            except ValueError as exc:
                raise ToolInputRepairError(
                    str(exc), details={"path": parsed.path}
                ) from exc

        write = name in {"save_page", "delete_page", "organize"}
        definitions.append(
            ToolDef(
                name=f"memories_{name}",
                input_schema=model.model_json_schema(),
                handler=handle,
                description_builder=description,
                display=ToolDisplaySpec(
                    user_facing_name={
                        "list": "Memory topics",
                        "read": "Memory",
                        "search": "Memory",
                        "save_page": "Memory topic",
                        "delete_page": "Memory topic",
                        "organize": "Organize memories",
                    }[name],
                    capability_kind="action" if write else "read",
                ),
                runtime=ToolRuntimeSpec(
                    execution_mode=ExecutionMode.WORKSPACE_WRITE
                    if write
                    else ExecutionMode.READ
                ),
                evidence=ToolEvidenceSpec(extractors=(_read_evidence,))
                if name == "read"
                else ToolEvidenceSpec(),
                results=ToolResultSpec(
                    output_schema=outputs[name].model_json_schema(),
                    validate_output=(
                        lambda output: ReadOutput.model_validate(output).model_dump()
                    )
                    if name == "read"
                    else None,
                    model_projector=(
                        _read_for_model
                        if name == "read"
                        else _search_for_model
                        if name == "search"
                        else _edit_for_model
                        if write
                        else None
                    ),
                    snapshot_policy=ToolResultSnapshotPolicy.REQUIRED
                    if name == "read"
                    else ToolResultSnapshotPolicy.WHEN_EVIDENCE,
                ),
                catalog=ToolCatalogSpec(
                    namespace="memories",
                    permission_class="read",
                    contract_version="4"
                    if name == "read"
                    else "3"
                    if name == "save_page"
                    else "2",
                    resource_claims=(
                        lambda _: (
                            ResourceClaim(
                                "memory", get_runtime_user_id() or "", "write"
                            ),
                        )
                    )
                    if write
                    else (),
                ),
            )
        )
    return tuple(definitions)
