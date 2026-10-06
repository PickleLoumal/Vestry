"""Model-visible rollout items persisted in ``chat_run_events``.

These contracts mirror the Codex rollout distinction between UI events and
provider-visible history. They are intentionally message-oriented, not
user/assistant turn pairs, so replay can rebuild the exact prompt stream.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping
from typing import Annotated, Literal

from pydantic import Field, TypeAdapter, field_validator, model_validator

from vestry.attribution.anchors import artifact_anchor, proposal_anchor, value_anchor
from vestry.attribution.contracts import (
    AnswerBlock,
    AnswerDocument,
    ArtifactRefBlock,
    AttributionGraphSnapshot,
    AttributionRunSnapshot,
    BlockquoteBlock,
    CodeBlock,
    EvidenceValueInline,
    HardBreakInline,
    HeadingBlock,
    InlineMath,
    InlineNode,
    LinkInline,
    ListBlock,
    MathBlock,
    NoticeBlock,
    ParagraphBlock,
    ProposalRefBlock,
    SoftBreakInline,
    TableBlock,
    TerminalCitationInline,
    TextInline,
    ThematicBreakBlock,
)
from vestry.memories.citations import MemoryCitation
from vestry.runtime.contracts import (
    FrozenJsonObject,
    FrozenJsonValue,
    PreservedText,
    RuntimeModel,
)
from vestry.runtime.json_types import thaw_json_value

ModelMessageRole = Literal["system", "developer", "user", "assistant"]
ModelMessagePhase = Literal["commentary", "final_answer"]
_CODEX_INTERNAL_CONTEXT_START = "<codex_internal_context"
_CODEX_INTERNAL_CONTEXT_SOURCE_START = ' source="'
_CODEX_INTERNAL_CONTEXT_SOURCE_END = '">'
_CODEX_INTERNAL_CONTEXT_END = "</codex_internal_context>"


class ModelResponseItem(RuntimeModel):
    """One model-visible message item in a session rollout."""

    type: Literal["message"] = "message"
    role: ModelMessageRole
    memory_citation: MemoryCitation | None = None
    content: PreservedText | FrozenJsonValue
    run_id: str | None = Field(default=None, min_length=1)
    client_user_message_id: str | None = Field(default=None, min_length=1)
    response_id: str | None = Field(default=None, min_length=1)
    phase: ModelMessagePhase | None = None
    item_id: str | None = Field(default=None, min_length=1)
    output_index: int | None = Field(default=None, ge=0)
    provider_turn: int | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def validate_message_content(self) -> ModelResponseItem:
        if isinstance(self.content, str):
            if not self.content:
                raise ValueError("message content must not be empty")
            return self
        if (
            self.role not in {"user", "developer", "system"}
            or not isinstance(self.content, tuple)
            or not self.content
        ):
            raise ValueError(
                "structured message content is only valid for input messages"
            )
        for part in self.content:
            if not isinstance(part, Mapping):
                raise ValueError("structured user content must contain objects")
            part_type = part.get("type")
            if part_type == "input_text" and isinstance(part.get("text"), str):
                continue
            if (
                self.role == "user"
                and part_type == "input_image_ref"
                and all(
                    isinstance(part.get(key), str)
                    for key in ("sourceId", "mediaType", "sha256")
                )
                and isinstance(part.get("byteLength"), int)
                and part.get("detail", "high") in {"auto", "low", "high", "original"}
            ):
                continue
            raise ValueError("structured user content contains an invalid input part")
        return self


class ModelFunctionCallItem(RuntimeModel):
    """One canonical provider-visible function call."""

    type: Literal["function_call"] = "function_call"
    call_id: str = Field(min_length=1)
    wire_tool_name: str = Field(min_length=1)
    effective_tool_name: str = Field(min_length=1)
    tool_ref: str = Field(min_length=3)
    arguments: PreservedText = Field(min_length=1)
    run_id: str | None = Field(default=None, min_length=1)
    response_id: str | None = Field(default=None, min_length=1)
    item_id: str | None = Field(default=None, min_length=1)
    output_index: int | None = Field(default=None, ge=0)
    provider_turn: int | None = Field(default=None, ge=0)


class ModelFunctionCallOutputItem(RuntimeModel):
    """One canonical provider-visible output paired to a function call."""

    type: Literal["function_call_output"] = "function_call_output"
    call_id: str = Field(min_length=1)
    output: PreservedText = Field(min_length=1)
    run_id: str | None = Field(default=None, min_length=1)
    response_id: str | None = Field(default=None, min_length=1)
    item_id: str | None = Field(default=None, min_length=1)
    output_index: int | None = Field(default=None, ge=0)
    provider_turn: int | None = Field(default=None, ge=0)


class ModelWebSearchCallItem(RuntimeModel):
    """One lossless provider-visible native ``web_search_call`` output item."""

    type: Literal["web_search_call"] = "web_search_call"
    item_id: str = Field(min_length=1)
    status: Literal["in_progress", "searching", "completed", "failed"]
    action: FrozenJsonObject
    run_id: str | None = Field(default=None, min_length=1)
    response_id: str | None = Field(default=None, min_length=1)
    output_index: int | None = Field(default=None, ge=0)
    provider_turn: int | None = Field(default=None, ge=0)


type ModelRolloutItem = Annotated[
    ModelResponseItem
    | ModelFunctionCallItem
    | ModelFunctionCallOutputItem
    | ModelWebSearchCallItem,
    Field(discriminator="type"),
]
_ROLLOUT_ITEM_ADAPTER = TypeAdapter(ModelRolloutItem)


class ContextCheckpointCapsule(RuntimeModel):
    """Private integrity and lineage metadata for one replacement window.

    The capsule references the canonical Evidence/tool frontier; it never
    duplicates financial quantities or becomes a second evidence ledger.
    """

    schema_version: Literal[1] = 1
    window_id: str = Field(min_length=1)
    first_window_id: str = Field(min_length=1)
    previous_window_id: str | None = Field(default=None, min_length=1)
    implementation: Literal["local_summary"] = "local_summary"
    provider: str = Field(min_length=1)
    model: str = Field(min_length=1)
    active_user_request_sha256: str = Field(pattern=r"^sha256:[0-9a-f]{64}$")
    evidence_ids: tuple[str, ...] = ()
    scope_fingerprints: tuple[str, ...] = ()
    formula_ids: tuple[str, ...] = ()
    tool_call_ids: tuple[str, ...] = ()
    tool_snapshot_id: str = Field(min_length=1)
    input_tokens_before: int = Field(ge=0)
    compaction_request_tokens: int = Field(ge=0)
    input_tokens_after: int = Field(ge=0)
    reserved_output_tokens: int = Field(ge=0)
    rewritten_tool_outputs: int = Field(ge=0)
    omitted_tool_output_bytes: int = Field(ge=0)
    removed_history_groups: int = Field(ge=0)

    @field_validator(
        "evidence_ids",
        "scope_fingerprints",
        "formula_ids",
        "tool_call_ids",
        mode="before",
    )
    @classmethod
    def _restore_json_tuple(cls, value: object) -> object:
        return tuple(value) if isinstance(value, list) else value


class ContextCheckpointItem(RuntimeModel):
    """A compaction checkpoint with full replacement history."""

    type: Literal["context_checkpoint"] = "context_checkpoint"
    message: PreservedText = Field(min_length=1)
    replacement_history: list[ModelRolloutItem]
    original_item_count: int = Field(ge=0)
    reason: str = Field(min_length=1)
    trigger: str = Field(min_length=1)
    created_for_run_id: str = Field(min_length=1)
    capsule: ContextCheckpointCapsule | None = None


class AttributionFrontierItem(RuntimeModel):
    """Private cross-turn Evidence frontier for one completed tool run."""

    type: Literal["attribution_frontier"] = "attribution_frontier"
    run_id: str = Field(min_length=1)
    snapshot: AttributionRunSnapshot


def response_item_from_message(
    *,
    role: ModelMessageRole,
    memory_citation: MemoryCitation | None = None,
    content: object,
    run_id: str | None = None,
    client_user_message_id: str | None = None,
    response_id: str | None = None,
    phase: ModelMessagePhase | None = None,
    item_id: str | None = None,
    output_index: int | None = None,
    provider_turn: int | None = None,
) -> ModelResponseItem:
    """Build a strict rollout message from provider-ready role content."""

    return ModelResponseItem(
        role=role,
        memory_citation=memory_citation,
        content=content,
        run_id=run_id,
        client_user_message_id=client_user_message_id,
        response_id=response_id,
        phase=phase,
        item_id=item_id,
        output_index=output_index,
        provider_turn=provider_turn,
    )


def provider_message_content_from_chat_input(
    input_items: Iterable[Mapping[str, object]],
    *,
    fallback_text: str,
) -> str | list[dict[str, object]]:
    """Convert admitted Chat input into Responses message content."""

    items = list(input_items)
    if not fallback_text:
        fallback_text = "\n".join(
            str(
                item.get("text")
                or (
                    f"@{item['name']}"
                    if item.get("type") == "mention" and item.get("name")
                    else ""
                )
            )
            for item in items
            if item.get("type") in {"text", "mention"}
        )
    attachments: list[str] = []
    for item in items:
        if item.get("type") not in {"file", "image"}:
            continue
        relative_path = item.get("relativePath")
        if not isinstance(relative_path, str):
            continue
        name = item.get("name")
        media_type = item.get("mediaType")
        byte_length = item.get("byteLength")
        label = name if isinstance(name, str) else relative_path.rsplit("/", 1)[-1]
        details = ", ".join(
            str(value)
            for value in (
                media_type,
                f"{byte_length} bytes" if isinstance(byte_length, int) else None,
            )
            if value
        )
        attachments.append(
            f"- {label}{f' ({details})' if details else ''}: "
            f"$VESTRY_DATA_DIR/{relative_path}"
        )
    attachment_context = (
        "\n\nAttached workspace files:\n" + "\n".join(attachments)
        if attachments
        else ""
    )
    provider_text = f"{fallback_text}{attachment_context}"
    if not any(item.get("type") == "image" for item in items):
        return provider_text
    content: list[dict[str, object]] = []
    has_text = False
    for item in items:
        if item.get("type") == "text":
            text = item.get("text")
            if isinstance(text, str) and text:
                content.append({"type": "input_text", "text": text})
                has_text = True
        elif item.get("type") == "image":
            detail = item.get("detail", "high")
            source_id = item.get("sourceId")
            if isinstance(source_id, str):
                content.append(
                    {
                        "type": "input_image_ref",
                        "sourceId": source_id,
                        "mediaType": item.get("mediaType"),
                        "sha256": item.get("sha256"),
                        "byteLength": item.get("byteLength"),
                        "detail": detail,
                    }
                )
    if attachment_context:
        content.append({"type": "input_text", "text": attachment_context.lstrip()})
        has_text = True
    if not has_text and provider_text:
        content.insert(0, {"type": "input_text", "text": provider_text})
    return content


def model_message_text(content: object) -> str:
    """Return the textual portion of plain or structured model content."""

    if isinstance(content, str):
        return content
    if not isinstance(content, (list, tuple)):
        return ""
    return "\n".join(
        str(part.get("text"))
        for part in content
        if isinstance(part, Mapping)
        and part.get("type") == "input_text"
        and isinstance(part.get("text"), str)
    )


def contextual_user_message(
    *,
    source: str,
    content: str,
) -> dict[str, str]:
    """Build one provider-compatible runtime context fragment.

    Codex serializes runtime-owned context through canonical tagged user
    fragments, then classifies those fragments before treating a message as a
    real user turn. Vestry uses the same boundary so runtime messages never
    participate in intent selection.
    """

    if not _is_valid_internal_context_source(source):
        raise ValueError("contextual user-message source must match [a-z][a-z0-9_]*")
    return {
        "role": "user",
        "content": (
            f'<codex_internal_context source="{source}">\n'
            f"{content}\n"
            f"{_CODEX_INTERNAL_CONTEXT_END}"
        ),
    }


def _is_valid_internal_context_source(source: str) -> bool:
    if not source or not ("a" <= source[0] <= "z"):
        return False
    return all(
        ("a" <= char <= "z") or ("0" <= char <= "9") or char == "_"
        for char in source[1:]
    )


def is_contextual_user_message(item: Mapping[str, object]) -> bool:
    """Return whether a provider user-role item is runtime-owned context."""

    if item.get("role") != "user":
        return False
    content = item.get("content")
    if not isinstance(content, str):
        return False
    normalized = content.strip()
    if not normalized.startswith(_CODEX_INTERNAL_CONTEXT_START):
        return False
    rest = normalized[len(_CODEX_INTERNAL_CONTEXT_START) :]
    if not rest.startswith(_CODEX_INTERNAL_CONTEXT_SOURCE_START):
        return False
    source_and_body = rest[len(_CODEX_INTERNAL_CONTEXT_SOURCE_START) :]
    source, separator, body_and_close = source_and_body.partition(
        _CODEX_INTERNAL_CONTEXT_SOURCE_END
    )
    return bool(
        separator
        and _is_valid_internal_context_source(source)
        and body_and_close.endswith(_CODEX_INTERNAL_CONTEXT_END)
    )


def _structured_answer_refs(
    blocks: tuple[AnswerBlock, ...],
) -> list[dict[str, str]]:
    refs: list[dict[str, str]] = []
    for block in blocks:
        if isinstance(block, ProposalRefBlock):
            refs.append({"type": "proposal_ref", "group_id": block.group_id})
        elif isinstance(block, ArtifactRefBlock):
            refs.append({"type": "artifact_ref", "artifact_id": block.artifact_id})
        elif isinstance(block, ListBlock):
            for item in block.items:
                refs.extend(_structured_answer_refs(item.blocks))
        elif isinstance(block, BlockquoteBlock):
            refs.extend(_structured_answer_refs(block.blocks))
    return refs


def _escape_markdown_text(value: str, *, table_cell: bool = False) -> str:
    escaped = value.replace("\\", "\\\\")
    for token in ("`", "*", "_", "[", "]", "<", ">", "#", "~"):
        escaped = escaped.replace(token, f"\\{token}")
    if table_cell:
        escaped = escaped.replace("|", "\\|").replace("\n", "<br>")
    return escaped


def _marked_markdown(value: str, marks: tuple[str, ...]) -> str:
    rendered = value
    for mark in reversed(marks):
        if mark == "code":
            delimiter = "``" if "`" in rendered else "`"
            rendered = f"{delimiter}{rendered}{delimiter}"
        elif mark == "strong":
            rendered = f"**{rendered}**"
        elif mark == "emphasis":
            rendered = f"*{rendered}*"
        elif mark == "strikethrough":
            rendered = f"~~{rendered}~~"
    return rendered


def _longest_character_run(value: str, character: str) -> int:
    longest = 0
    current = 0
    for item in value:
        if item == character:
            current += 1
            longest = max(longest, current)
        else:
            current = 0
    return longest


def _inline_code_markdown(value: str, *, table_cell: bool = False) -> str:
    """Render an exact CommonMark code span without backslash escaping."""

    normalized = value.replace("\r\n", "\n").replace("\r", "\n").replace("\n", " ")
    if table_cell:
        normalized = normalized.replace("|", "\\|")
    delimiter = "`" * max(1, _longest_character_run(normalized, "`") + 1)
    needs_padding = normalized.startswith("`") or normalized.endswith("`")
    if normalized and not normalized.isspace():
        needs_padding = needs_padding or (
            normalized.startswith(" ") and normalized.endswith(" ")
        )
    padding = " " if needs_padding else ""
    return f"{delimiter}{padding}{normalized}{padding}{delimiter}"


def _code_block_markdown(value: str, language: str | None) -> str:
    """Render a code fence longer than every backtick run in its payload."""

    fence = "`" * max(3, _longest_character_run(value, "`") + 1)
    return f"{fence}{language or ''}\n{value}\n{fence}"


def _inline_markdown(
    inlines: tuple[InlineNode, ...],
    evidence_values: Mapping[str, str],
    *,
    table_cell: bool = False,
    evidence_references: Mapping[str, str] | None = None,
    citation_references: Mapping[str, tuple[str, ...]] | None = None,
) -> str:
    parts: list[tuple[str, tuple[str, ...]]] = []

    def append(text: str, marks: tuple[str, ...] = ()) -> None:
        if not text:
            return
        if parts and parts[-1][1] == marks:
            parts[-1] = (parts[-1][0] + text, marks)
        else:
            parts.append((text, marks))

    for inline in inlines:
        if isinstance(inline, TextInline):
            if "code" in inline.marks:
                text = _inline_code_markdown(inline.text, table_cell=table_cell)
                marks = tuple(mark for mark in inline.marks if mark != "code")
            else:
                text = _escape_markdown_text(inline.text, table_cell=table_cell)
                marks = inline.marks
            append(text, marks)
        elif isinstance(inline, LinkInline):
            label = _escape_markdown_text(inline.text, table_cell=table_cell)
            href = inline.href.replace("\\", "\\\\").replace(")", "\\)")
            title = (
                f' "{inline.title.replace(chr(34), chr(92) + chr(34))}"'
                if inline.title
                else ""
            )
            append(f"[{label}]({href}{title})", inline.marks)
        elif isinstance(inline, InlineMath):
            append(f"${inline.value}$")
        elif isinstance(inline, SoftBreakInline):
            append(" " if table_cell else "\n")
        elif isinstance(inline, HardBreakInline):
            append("<br>" if table_cell else "  \n")
        elif isinstance(inline, EvidenceValueInline):
            reference = (evidence_references or {}).get(inline.evidence_id)
            value = evidence_values.get(inline.evidence_id, inline.evidence_id)
            if reference is not None:
                append(value_anchor(reference), inline.marks)
                continue
            if "code" in inline.marks:
                rendered = _inline_code_markdown(value, table_cell=table_cell)
                marks = tuple(mark for mark in inline.marks if mark != "code")
            else:
                rendered = _escape_markdown_text(value, table_cell=table_cell)
                marks = inline.marks
            append(rendered, marks)
        elif isinstance(inline, TerminalCitationInline):
            references = (citation_references or {}).get(inline.citation_group_id)
            if references:
                append(f"[cite:{','.join(references)}]")
    return "".join(_marked_markdown(text, marks) for text, marks in parts)


def _indent_markdown(value: str, prefix: str, continuation: str) -> str:
    lines = value.splitlines() or [""]
    return "\n".join(
        f"{prefix}{line}" if index == 0 else f"{continuation}{line}"
        for index, line in enumerate(lines)
    )


def _blocks_markdown(
    blocks: tuple[AnswerBlock, ...],
    evidence_values: Mapping[str, str],
    *,
    evidence_references: Mapping[str, str] | None = None,
    citation_references: Mapping[str, tuple[str, ...]] | None = None,
    structured_refs: bool = False,
) -> str:
    def render_inlines(
        inlines: tuple[InlineNode, ...], *, table_cell: bool = False
    ) -> str:
        return _inline_markdown(
            inlines,
            evidence_values,
            table_cell=table_cell,
            evidence_references=evidence_references,
            citation_references=citation_references,
        )

    def render_blocks(children: tuple[AnswerBlock, ...]) -> str:
        return _blocks_markdown(
            children,
            evidence_values,
            evidence_references=evidence_references,
            citation_references=citation_references,
            structured_refs=structured_refs,
        )

    rendered_blocks: list[str] = []
    for block in blocks:
        if isinstance(block, ParagraphBlock):
            rendered = render_inlines(block.inlines)
        elif isinstance(block, HeadingBlock):
            rendered = f"{'#' * block.level} {render_inlines(block.inlines)}"
        elif isinstance(block, CodeBlock):
            rendered = _code_block_markdown(block.value, block.language)
        elif isinstance(block, MathBlock):
            rendered = f"$$\n{block.value}\n$$"
        elif isinstance(block, ThematicBreakBlock):
            rendered = "---"
        elif isinstance(block, NoticeBlock):
            text = render_inlines(block.inlines)
            rendered = _indent_markdown(text, "> ", "> ")
        elif isinstance(block, TableBlock):
            width = max(
                (len(block.header), *(len(row) for row in block.rows)),
                default=0,
            )
            if width == 0:
                rendered = ""
            else:
                header = [
                    render_inlines(cell.inlines, table_cell=True)
                    for cell in block.header
                ]
                header.extend("" for _ in range(width - len(header)))
                lines = [
                    f"| {' | '.join(header)} |",
                    f"| {' | '.join('---' for _ in range(width))} |",
                ]
                for row in block.rows:
                    cells = [
                        render_inlines(cell.inlines, table_cell=True) for cell in row
                    ]
                    cells.extend("" for _ in range(width - len(cells)))
                    lines.append(f"| {' | '.join(cells)} |")
                rendered = "\n".join(lines)
        elif isinstance(block, ListBlock):
            items: list[str] = []
            start = block.start or 1
            for index, item in enumerate(block.items):
                body = render_blocks(item.blocks)
                prefix = f"{start + index}. " if block.ordered else "- "
                items.append(_indent_markdown(body, prefix, " " * len(prefix)))
            rendered = "\n".join(items)
        elif isinstance(block, BlockquoteBlock):
            rendered = _indent_markdown(
                render_blocks(block.blocks),
                "> ",
                "> ",
            )
        elif isinstance(block, ProposalRefBlock):
            rendered = proposal_anchor(block.group_id) if structured_refs else ""
        elif isinstance(block, ArtifactRefBlock):
            rendered = artifact_anchor(block.artifact_id) if structured_refs else ""
        else:
            rendered = ""
        if rendered:
            rendered_blocks.append(rendered)
    return "\n\n".join(rendered_blocks)


def model_visible_answer_text(
    document: AnswerDocument,
    attribution: AttributionGraphSnapshot,
    *,
    evidence_references: Mapping[str, str] | None = None,
) -> str:
    """Serialize the canonical answer tree into provider-visible Markdown.

    ``plain_text`` is intentionally not the primary projection: it discards
    tables, lists, headings, links, and code structure. Future turns receive the
    same semantic document the user saw. Durable rollout text uses display
    values; a later provider projection supplies current-run references to
    restore the document's existing bindings without changing stored text.
    """

    evidence_values = {
        item.evidence_id: item.display_value for item in attribution.evidence
    }
    edges = {edge.edge_id: edge for edge in attribution.edges}
    citation_references = {
        group.citation_group_id: tuple(
            dict.fromkeys(
                reference
                for edge_id in group.edge_ids
                if (edge := edges.get(edge_id)) is not None
                for binding in edge.bindings
                if (reference := (evidence_references or {}).get(binding.evidence_id))
                is not None
            )
        )
        for group in attribution.citation_groups
    }
    markdown = _blocks_markdown(
        document.blocks,
        evidence_values,
        evidence_references=evidence_references,
        citation_references=citation_references,
    ).strip()
    refs = _structured_answer_refs(document.blocks)
    structured_result = ""
    if refs:
        payload = json.dumps(
            {"blocks": refs},
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        )
        structured_result = f"Vestry structured result: {payload}"
    parts = [
        part
        for part in (markdown or document.plain_text.strip(), structured_result)
        if part
    ]
    if evidence_references is not None:
        # Durable answer text remains the canonical document. Provider replay
        # also carries its existing claim-local limits, so an unverified prior
        # sentence cannot acquire authority merely by becoming history.
        claims = {claim.claim_id: claim for claim in attribution.claims}
        issues_by_claim: dict[str, list[str]] = {}
        for issue in attribution.issues:
            if issue.claim_id and issue.severity in {"warning", "error"}:
                issues_by_claim.setdefault(issue.claim_id, []).append(issue.code)
        limitations = []
        semantic_pending = False
        for assessment in attribution.assessments:
            semantic_pending |= "SEMANTIC_CHECK_PENDING" in assessment.reason_codes
            if assessment.claim_id not in claims:
                continue
            reasons = list(
                dict.fromkeys(
                    code
                    for code in (
                        *assessment.reason_codes,
                        *issues_by_claim.get(assessment.claim_id, ()),
                    )
                    if code not in {"SEMANTIC_CHECK_PENDING", "VALUE_BINDINGS_CHECKED"}
                )
            )
            if (
                assessment.status in {"unsupported", "contradicted", "unverifiable"}
                or assessment.claim_id in issues_by_claim
            ) and (reasons or not assessment.reason_codes):
                limitations.append(
                    {
                        "claim": claims[assessment.claim_id].claim_text,
                        "status": assessment.status,
                        "reasons": reasons,
                    }
                )
        if semantic_pending:
            parts.append(
                "Semantic support was not assessed for all claims in the preceding "
                "answer. Value bindings alone do not verify surrounding prose."
            )
        if limitations:
            parts.append(
                "Known verification limits for the preceding answer: "
                + json.dumps(limitations, ensure_ascii=False, separators=(",", ":"))
            )
    return "\n\n".join(parts)


def response_item_from_function_call(
    *,
    call_id: str,
    wire_tool_name: str,
    effective_tool_name: str,
    tool_ref: str,
    arguments: str,
    run_id: str | None = None,
    response_id: str | None = None,
    item_id: str | None = None,
    output_index: int | None = None,
    provider_turn: int | None = None,
) -> ModelFunctionCallItem:
    """Build a lossless canonical function-call transcript item."""

    return ModelFunctionCallItem(
        call_id=call_id,
        wire_tool_name=wire_tool_name,
        effective_tool_name=effective_tool_name,
        tool_ref=tool_ref,
        arguments=arguments,
        run_id=run_id,
        response_id=response_id,
        item_id=item_id,
        output_index=output_index,
        provider_turn=provider_turn,
    )


def response_item_from_function_call_output(
    *,
    call_id: str,
    output: str,
    run_id: str | None = None,
    response_id: str | None = None,
    item_id: str | None = None,
    output_index: int | None = None,
    provider_turn: int | None = None,
) -> ModelFunctionCallOutputItem:
    """Build a canonical function-call-output transcript item."""

    return ModelFunctionCallOutputItem(
        call_id=call_id,
        output=output,
        run_id=run_id,
        response_id=response_id,
        item_id=item_id,
        output_index=output_index,
        provider_turn=provider_turn,
    )


def response_item_from_web_search_call(
    *,
    item_id: str,
    status: Literal["in_progress", "searching", "completed", "failed"],
    action: dict[str, object],
    run_id: str | None = None,
    response_id: str | None = None,
    output_index: int | None = None,
    provider_turn: int | None = None,
) -> ModelWebSearchCallItem:
    """Build a canonical provider-visible native web-search transcript item."""

    return ModelWebSearchCallItem(
        item_id=item_id,
        status=status,
        action=action,
        run_id=run_id,
        response_id=response_id,
        output_index=output_index,
        provider_turn=provider_turn,
    )


def validate_response_item(value: object) -> ModelRolloutItem:
    """Validate one persisted transcript item through the discriminated union."""

    return _ROLLOUT_ITEM_ADAPTER.validate_python(value)


def provider_input_from_response_items(
    items: Iterable[ModelRolloutItem],
) -> list[dict[str, object]]:
    """Project typed rollout items into the canonical Responses input shape."""

    provider_input: list[dict[str, object]] = []
    for item in items:
        if isinstance(item, ModelResponseItem):
            message: dict[str, object] = {
                "type": "message",
                "role": item.role,
                "content": thaw_json_value(item.content),
            }
            if item.phase is not None:
                message["phase"] = item.phase
            provider_input.append(message)
            continue
        if isinstance(item, ModelFunctionCallItem):
            provider_input.append(
                {
                    "type": "function_call",
                    "call_id": item.call_id,
                    "name": item.wire_tool_name,
                    "arguments": item.arguments,
                }
            )
            continue
        if isinstance(item, ModelFunctionCallOutputItem):
            provider_input.append(
                {
                    "type": "function_call_output",
                    "call_id": item.call_id,
                    "output": item.output,
                }
            )
            continue
        provider_input.append(
            {
                "type": "web_search_call",
                "id": item.item_id,
                "status": item.status,
                "action": thaw_json_value(item.action),
            }
        )
    return provider_input


__all__ = [
    "AttributionFrontierItem",
    "ContextCheckpointCapsule",
    "ContextCheckpointItem",
    "ModelFunctionCallItem",
    "ModelFunctionCallOutputItem",
    "ModelMessagePhase",
    "ModelMessageRole",
    "ModelResponseItem",
    "ModelRolloutItem",
    "ModelWebSearchCallItem",
    "contextual_user_message",
    "is_contextual_user_message",
    "model_message_text",
    "model_visible_answer_text",
    "provider_input_from_response_items",
    "provider_message_content_from_chat_input",
    "response_item_from_function_call",
    "response_item_from_function_call_output",
    "response_item_from_message",
    "response_item_from_web_search_call",
    "validate_response_item",
]
