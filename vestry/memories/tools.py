"""Knowledge and source tools on Vestry's existing invocation path."""

import json
import re
from itertools import groupby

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
    ReadArguments,
    ReadOutput,
    SearchArguments,
    SearchOutput,
)
from .wiki import (
    CITE,
    WikiDeleteArguments,
    WikiDeleteOutput,
    WikiPageEdit,
    WikiSaveArguments,
    WikiWrite,
    preferences,
)


def _source_session(path):
    match = re.fullmatch(r"sessions/([^/]+)\.jsonl", path)
    return match[1] if match else None


def _role_message(line, role):
    try:
        payload = json.loads(line).get("payload")
    except (ValueError, AttributeError):
        return None
    return (
        payload if isinstance(payload, dict) and payload.get("role") == role else None
    )


def _passage_evidence(path, content, first, locator, references, title, role=None):
    # Wiki source numbers are local to one version. Bind them while the exact
    # document and its source table are available, including on partial reads.
    source = _source_session(path)
    sessions = (
        {
            index: session
            for index, path in enumerate(references["paths"], 1)
            if (session := _source_session(path))
        }
        if references
        else {}
    )
    lines = []
    for number, match in enumerate(re.finditer(r"[^\n]*(?:\n|$)", content), first):
        if not match[0]:
            break
        if references and number < references["body_start"]:
            continue
        ids = (source,) if source else ()
        if role and _role_message(match[0], role) is None:
            ids = None
        elif sessions:
            ids = tuple(
                dict.fromkeys(
                    sessions[index]
                    for marker in CITE.finditer(match[0])
                    if (index := int(marker[1])) in sessions
                )
            )
        lines.append((ids, number, match.start(), match.end()))
    for ids, group in groupby(lines, key=lambda line: line[0]):
        if ids is None:
            continue
        rows = list(group)
        _, first_line, start, _ = rows[0]
        _, last_line, _, end = rows[-1]
        passage = content[start:end]
        if not passage.strip():
            continue
        yield EvidenceObservation(
            source="document",
            source_authority="historical_profile",
            kind="context",
            label=title or path,
            display_value=passage,
            locator=locator
            if start == 0 and end == len(content)
            else f"{locator}[{start}:{end}]",
            literal=CanonicalLiteral(
                lexical_value=passage,
                datatype="string",
                semantic_key=LiteralSemanticKey(
                    field_id="memory_excerpt", entity_id=path
                ),
            ),
            metadata={
                "path": path,
                "start_line_number": first_line,
                "end_line_number": last_line,
                "rollout_ids": list(ids),
                "source_kind": "memory",
                "historical": True,
            },
        )


def _memory_evidence(output):
    if "matches" in output:
        return [
            evidence
            for index, match in enumerate(output["matches"])
            for evidence in _passage_evidence(
                match["path"],
                match["content"],
                match["content_start_line_number"],
                f"matches.{index}.content",
                match.get("wiki_references"),
                match.get("title"),
                output.get("role"),
            )
        ]
    if "citation" in output:
        citation = output["citation"]
        return list(
            _passage_evidence(
                citation["path"],
                output["body"],
                citation["line_start"],
                "body",
                {
                    "body_start": citation["line_start"],
                    "paths": [row["path"] for row in output["sources"]],
                },
                output.get("title"),
            )
        )
    return list(
        _passage_evidence(
            output["path"],
            output["content"],
            output["start_line_number"],
            "content",
            output.get("wiki_references"),
            output.get("title"),
        )
    )


def _model_excerpt(output):
    result = dict(output)
    result.pop("wiki_references", None)
    evidence = result.pop("evidence", ())
    if evidence:
        result["citations"] = [
            {
                "path": row["item"]["metadata"]["path"],
                "lines": [
                    row["item"]["metadata"]["start_line_number"],
                    row["item"]["metadata"]["end_line_number"],
                ],
                "citation_marker": f"[cite:{row['model_ref']}]",
            }
            for row in evidence
        ]
    return result


def _read_for_model(output):
    """Expose citation-ready source lines; UI and stored results keep raw text."""
    result = _model_excerpt(output)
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
    result = _model_excerpt(output)
    result.pop("changes", None)
    if "citation" in result:
        first = result["citation"]["line_start"]
        result["body"] = "\n".join(
            f"L{number}: {CITE.sub('', line)}"
            for number, line in enumerate(result["body"].splitlines(), first)
        )
    return result


def _search_for_model(output):
    output = _model_excerpt(output)
    output["matches"] = [
        {
            **{key: value for key, value in match.items() if key != "wiki_references"},
            "content": CITE.sub("", match["content"])
            if match["path"].startswith("knowledge/")
            else match["content"],
        }
        for match in output["matches"]
    ]
    if output.get("role") is None:
        return output
    from vestry.runtime.transcript_items import model_message_text

    matches = []
    for match in output["matches"]:
        lines = []
        for number, line in enumerate(
            match["content"].splitlines(), match["content_start_line_number"]
        ):
            if (payload := _role_message(line, output["role"])) is not None:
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

        write = name in {"save_page", "delete_page"}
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
                    }[name],
                    capability_kind="action" if write else "read",
                ),
                runtime=ToolRuntimeSpec(
                    execution_mode=ExecutionMode.WORKSPACE_WRITE
                    if write
                    else ExecutionMode.READ
                ),
                evidence=ToolEvidenceSpec(extractors=(_memory_evidence,))
                if name in {"read", "save_page", "search"}
                else ToolEvidenceSpec(),
                results=ToolResultSpec(
                    output_schema=outputs[name].model_json_schema(),
                    validate_output=(
                        lambda output: ReadOutput.model_validate(output).model_dump(
                            exclude_none=True
                        )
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
                    contract_version="5"
                    if name == "read"
                    else "4"
                    if name in {"search", "save_page"}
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
