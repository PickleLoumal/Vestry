"""Model-visible rollout items persisted in ``chat_run_events``.

These contracts mirror the Codex rollout distinction between UI events and
provider-visible history. They are intentionally message-oriented, not
user/assistant turn pairs, so replay can rebuild the exact prompt stream.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping
from typing import Annotated, Any, Literal

from pydantic import Field, TypeAdapter, field_validator, model_validator

from vestry.attribution.anchors import (
    artifact_anchor,
    citation_anchor,
    proposal_anchor,
    result_anchor,
    value_anchor,
)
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


class _NativeProviderProjection(RuntimeModel):
    """Opaque protocol history, separate from verified public answer content."""

    native_provider: str | None = None
    provider_item: FrozenJsonObject | None = None


class ModelResponseItem(_NativeProviderProjection):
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


class ModelFunctionCallItem(_NativeProviderProjection):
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


class ModelWebSearchCallItem(_NativeProviderProjection):
    """One lossless provider-visible native ``web_search_call`` output item."""

    type: Literal["web_search_call"] = "web_search_call"
    item_id: str = Field(min_length=1)
    status: Literal["in_progress", "searching", "completed", "failed"]
    action: FrozenJsonObject
    run_id: str | None = Field(default=None, min_length=1)
    response_id: str | None = Field(default=None, min_length=1)
    output_index: int | None = Field(default=None, ge=0)
    provider_turn: int | None = Field(default=None, ge=0)


class ModelReasoningItem(RuntimeModel):
    """Provider-owned reasoning receipt, including encrypted continuation state."""

    type: Literal["reasoning"] = "reasoning"
    native_provider: str = Field(min_length=1)
    provider_item: FrozenJsonObject
    run_id: str | None = Field(default=None, min_length=1)
    response_id: str | None = Field(default=None, min_length=1)
    item_id: str | None = Field(default=None, min_length=1)
    output_index: int | None = Field(default=None, ge=0)
    provider_turn: int | None = Field(default=None, ge=0)


type ModelRolloutItem = Annotated[
    ModelResponseItem
    | ModelFunctionCallItem
    | ModelFunctionCallOutputItem
    | ModelWebSearchCallItem
    | ModelReasoningItem,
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
    verification_context: tuple[ModelResponseItem, ...] = ()
    original_item_count: int = Field(ge=0)
    reason: str = Field(min_length=1)
    trigger: str = Field(min_length=1)
    created_for_run_id: str = Field(min_length=1)
    capsule: ContextCheckpointCapsule | None = None

    @field_validator("verification_context", mode="before")
    @classmethod
    def normalize_verification_context(cls, value: object) -> object:
        return tuple(value) if isinstance(value, list) else value

    @field_validator("verification_context")
    @classmethod
    def validate_verification_context(
        cls, value: tuple[ModelResponseItem, ...]
    ) -> tuple[ModelResponseItem, ...]:
        for item in value:
            if (
                not is_contextual_user_message(item.model_dump(mode="json"))
                or not isinstance(item.content, str)
                or not item.content.startswith(
                    '<codex_internal_context source="answer_verification">'
                )
            ):
                raise ValueError(
                    "verification context must be internal verification data"
                )
        return value


class AttributionFrontierItem(RuntimeModel):
    """Private cross-turn Evidence frontier for one completed tool run."""

    type: Literal["attribution_frontier"] = "attribution_frontier"
    run_id: str = Field(min_length=1)
    snapshot: AttributionRunSnapshot

    @classmethod
    def from_persisted(cls, payload: dict[str, Any]) -> AttributionFrontierItem:
        from vestry.attribution.history import upgrade_persisted_run_snapshot

        return cls.model_validate_json(
            json.dumps(
                {
                    **payload,
                    "snapshot": upgrade_persisted_run_snapshot(payload["snapshot"]),
                }
            )
        )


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
    native_provider: str | None = None,
    provider_item: Mapping[str, Any] | None = None,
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
        native_provider=native_provider,
        provider_item=provider_item,
    )


def provider_message_content_from_chat_input(
    input_items: Iterable[Mapping[str, object]],
    *,
    fallback_text: str,
) -> str | list[dict[str, object]]:
    """Convert admitted Chat input into Responses message content."""

    items = list(input_items)
    if not fallback_text:
        texts = [
            text.strip()
            for item in items
            if item.get("type") == "text"
            and isinstance(text := item.get("text"), str)
            and text.strip()
        ]
        fallback_text = "\n".join(
            texts
            or [
                f"@{item['name']}"
                for item in items
                if item.get("type") == "mention" and item.get("name")
            ]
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
        source_id = item.get("sourceId")
        if (
            isinstance(source_id, str)
            and source_id
            and (item.get("type") == "image" or str(media_type).startswith("image/"))
        ):
            locator = "view_image " + json.dumps(
                {"source_id": source_id}, ensure_ascii=False
            )
        else:
            locator = f"analysis_exec: $VESTRY_DATA_DIR/{relative_path}"
            if source_id:
                locator += f"; sourceId={source_id}"
        attachments.append(f"- {label}{f' ({details})' if details else ''}: {locator}")
        if item.get("table") is not None:
            attachments.append(
                "  Table metadata (CSV read_options are pyarrow.csv "
                "ReadOptions/ParseOptions/ConvertOptions; apply all three when "
                "loading, then use .to_pandas() if needed): "
                + json.dumps(item["table"], ensure_ascii=False)
            )
    attachment_context = (
        "\n\nAttached workspace files:\n" + "\n".join(attachments)
        if attachments
        else ""
    )
    if any(
        item.get("mediaType") == "application/pdf"
        or str(item.get("name", "")).lower().endswith(".pdf")
        for item in items
        if item.get("type") == "file"
    ):
        attachment_context += (
            "\nPDF attachments: load Skill pdf and its upstream.md companion. "
            "Use analysis_exec with the supplied attachment path for Python text "
            "extraction and pdftoppm rendering, then view_image for the generated "
            "page images. A file path alone is not the document contents."
        )
    if any(
        str(item.get("name", "")).lower().endswith((".xlsx", ".xlsm", ".xls", ".ods"))
        for item in items
        if item.get("type") == "file"
    ):
        attachment_context += (
            "\nWorkbook attachments: load Skill spreadsheets and workflow.md. "
            "Use spreadsheet_read with sourceId to inspect XLSX/XLSM sheets and cells; "
            "use the analysis runtime for edits and legacy-format conversion. "
            "Saved formula caches are not proof of recalculation."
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
                        **{key: item[key] for key in ("name", "relativePath") if item.get(key)},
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


def is_contextual_user_message(
    item: Mapping[str, object], *, expected_source: str | None = None
) -> bool:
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
        and (expected_source is None or source == expected_source)
        and body_and_close.endswith(_CODEX_INTERNAL_CONTEXT_END)
    )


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
    value_references: Mapping[str, str] | None = None,
    citation_references: Mapping[str, tuple[str, ...]] | None = None,
    claim_references: Mapping[str, Mapping[int, tuple[str, ...]]] | None = None,
) -> str:
    parts: list[tuple[str, tuple[str, ...]]] = []

    def append(text: str, marks: tuple[str, ...] = ()) -> None:
        if not text:
            return
        if marks and claim_references:
            # Inserting a citation splits marked text. CommonMark emphasis
            # delimiters cannot open/close against the split's whitespace.
            left = len(text) - len(text.lstrip())
            right = len(text.rstrip())
            if left or right < len(text):
                if not text.strip():
                    append(text)
                    return
                append(text[:left])
                append(text[left:right], marks)
                append(text[right:])
                return
        if parts and parts[-1][1] == marks:
            parts[-1] = (parts[-1][0] + text, marks)
        else:
            parts.append((text, marks))

    def append_inline(inline: InlineNode) -> None:
        if isinstance(inline, TextInline):
            if reference := (value_references or {}).get(inline.node_id):
                append(value_anchor(reference), inline.marks)
                return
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
            source_value = evidence_values.get(inline.evidence_id, inline.evidence_id)
            value = inline.display_value or source_value
            if reference is not None:
                append(
                    value_anchor(reference, value if value != source_value else None),
                    inline.marks,
                )
                return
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
                append(citation_anchor(tuple(references)))

    for inline in inlines:
        references = (claim_references or {}).get(inline.node_id, {})
        if not references:
            append_inline(inline)
            continue
        if isinstance(inline, TextInline | LinkInline):
            encoded = inline.text.encode("utf-8")
            previous = 0
            for offset, refs in sorted(references.items()):
                if offset < previous or offset > len(encoded):
                    raise ValueError("Claim citation offset is outside its leaf")
                text = encoded[previous:offset].decode("utf-8")
                if text:
                    append_inline(inline.model_copy(update={"text": text}))
                append(citation_anchor(tuple(refs)))
                previous = offset
            if previous < len(encoded):
                append_inline(
                    inline.model_copy(
                        update={"text": encoded[previous:].decode("utf-8")}
                    )
                )
        else:
            # Compiler claim ends on non-text leaves are whole-leaf boundaries.
            # Do not turn a partial value/math range into a different binding.
            value = (
                inline.display_value
                or evidence_values.get(inline.evidence_id, inline.evidence_id)
                if isinstance(inline, EvidenceValueInline)
                else inline.value
                if isinstance(inline, InlineMath)
                else "\n"
                if isinstance(inline, SoftBreakInline | HardBreakInline)
                else ""
            )
            if any(offset != len(value.encode("utf-8")) for offset in references):
                raise ValueError("Claim citation splits a non-text leaf")
            append_inline(inline)
            for refs in references.values():
                append(citation_anchor(tuple(refs)))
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
    result_manifests: Mapping[str, dict] | None = None,
    evidence_references: Mapping[str, str] | None = None,
    value_references: Mapping[str, str] | None = None,
    citation_references: Mapping[str, tuple[str, ...]] | None = None,
    claim_references: Mapping[
        tuple[str, str], Mapping[str, Mapping[int, tuple[str, ...]]]
    ]
    | None = None,
) -> str:
    def render_inlines(
        inlines: tuple[InlineNode, ...],
        *,
        block_id: str,
        container_id: str,
        table_cell: bool = False,
    ) -> str:
        return _inline_markdown(
            inlines,
            evidence_values,
            table_cell=table_cell,
            evidence_references=evidence_references,
            value_references=value_references,
            citation_references=citation_references,
            claim_references=(claim_references or {}).get((block_id, container_id)),
        )

    def render_blocks(children: tuple[AnswerBlock, ...]) -> str:
        return _blocks_markdown(
            children,
            evidence_values,
            result_manifests=result_manifests,
            evidence_references=evidence_references,
            value_references=value_references,
            citation_references=citation_references,
            claim_references=claim_references,
        )

    rendered_blocks: list[str] = []
    for block in blocks:
        if isinstance(block, ParagraphBlock):
            rendered = render_inlines(
                block.inlines, block_id=block.block_id, container_id=block.block_id
            )
        elif isinstance(block, HeadingBlock):
            text = render_inlines(
                block.inlines, block_id=block.block_id, container_id=block.block_id
            )
            rendered = f"{'#' * block.level} {text}"
        elif isinstance(block, CodeBlock):
            rendered = _code_block_markdown(block.value, block.language)
        elif isinstance(block, MathBlock):
            rendered = f"$$\n{block.value}\n$$"
        elif isinstance(block, ThematicBreakBlock):
            rendered = "---"
        elif isinstance(block, NoticeBlock):
            text = render_inlines(
                block.inlines, block_id=block.block_id, container_id=block.block_id
            )
            rendered = _indent_markdown(text, "> ", "> ")
        elif isinstance(block, TableBlock):
            source_rows = {}
            if block.result_evidence_id:
                reference = (evidence_references or {}).get(
                    block.result_evidence_id, block.result_evidence_id
                )
                from vestry.vql.coordinates import (
                    field_reference,
                    result_table_cell_id,
                    selected_row_ordinal,
                )

                manifest = (result_manifests or {}).get(block.result_evidence_id)
                if manifest is None or (
                    block.result_columns
                    == tuple(manifest.get("default_columns") or manifest["columns"])
                    and len(block.rows) == len(manifest["rows"])
                    and all(
                        row
                        and row[0].cell_id == result_table_cell_id(block.block_id, i, 0)
                        for i, row in enumerate(block.rows)
                    )
                ):
                    rendered_blocks.append(result_anchor(reference))
                    continue
                source_rows = {
                    row[0].cell_id: selected_row_ordinal(
                        block.block_id, row[0].cell_id, len(manifest["rows"])
                    )
                    for row in block.rows
                    if row
                }
            width = max(
                (len(block.header), *(len(row) for row in block.rows)),
                default=0,
            )
            if width == 0:
                rendered = ""
            else:
                header = [
                    render_inlines(
                        cell.inlines,
                        block_id=block.block_id,
                        container_id=cell.cell_id,
                        table_cell=True,
                    )
                    for cell in block.header
                ]
                header.extend("" for _ in range(width - len(header)))
                lines = [
                    f"| {' | '.join(header)} |",
                    f"| {' | '.join('---' for _ in range(width))} |",
                ]
                for row in block.rows:
                    if row and (ordinal := source_rows.get(row[0].cell_id)) is not None:
                        cells = [
                            value_anchor(
                                field_reference(
                                    manifest["presentation_id"], ordinal, col
                                )
                            )
                            for col in block.result_columns
                        ]
                        lines.append(f"| {' | '.join(cells)} |")
                        continue
                    cells = [
                        render_inlines(
                            cell.inlines,
                            block_id=block.block_id,
                            container_id=cell.cell_id,
                            table_cell=True,
                        )
                        for cell in row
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
            rendered = proposal_anchor(block.group_id)
        elif isinstance(block, ArtifactRefBlock):
            rendered = artifact_anchor(block.artifact_id)
        else:
            rendered = ""
        if rendered:
            rendered_blocks.append(rendered)
    return "\n\n".join(rendered_blocks)


def claim_context_references(
    attribution: AttributionGraphSnapshot,
    evidence_references: Mapping[str, str],
    *,
    selected_context_references: Mapping[str, tuple[str, ...]] | None = None,
) -> dict[tuple[str, str], dict[str, dict[int, tuple[str, ...]]]]:
    """Locate existing context bindings at their original claim ends.

    Positions refer to the unmodified canonical leaves and UTF-8 bytes. A caller
    that splits/replaces leaves must translate these positions to its new leaves.
    This projection creates no attribution or assessment and ignores UI grouping.
    Optional selections must already pass the caller's candidate allowlist checks.
    """
    # Source-context bindings belong to atomic claims, not the UI's sentence
    # citation groups. Reusing a group's union at its sentence end would assign
    # earlier claims' sources to the final claim and lose heading/table sources.
    if not evidence_references and not selected_context_references:
        return {}
    references_by_claim: dict[str, dict[str, None]] = {}
    for edge in attribution.edges:
        for binding in edge.bindings:
            reference = evidence_references.get(binding.evidence_id)
            if binding.role == "context" and reference is not None:
                references_by_claim.setdefault(edge.claim_id, {})[reference] = None
    for claim_id, references in (selected_context_references or {}).items():
        for reference in references:
            references_by_claim.setdefault(claim_id, {})[reference] = None
    spans = {span.span_id: span for span in attribution.answer_spans}
    claim_references: dict[tuple[str, str], dict[str, dict[int, tuple[str, ...]]]] = {}
    for claim in attribution.claims:
        references = references_by_claim.get(claim.claim_id)
        span = spans.get(claim.answer_span_id)
        if not references or span is None or span.claim_id != claim.claim_id:
            continue
        end = span.end
        offsets = claim_references.setdefault(
            (end.block_id, end.container_id), {}
        ).setdefault(end.leaf_id, {})
        offsets[end.utf8_offset] = tuple(
            dict.fromkeys((*offsets.get(end.utf8_offset, ()), *references))
        )
    return claim_references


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
    from vestry.attribution.references import ModelEvidenceReferenceIndex
    from vestry.vql.coordinates import field_reference, result_reference

    manifests = {
        item.evidence_id: manifest
        for item in attribution.evidence
        if (manifest := item.metadata.get("vql_result"))
    }
    evidence_references = {
        **(evidence_references or {}),
        **{eid: result_reference(m["presentation_id"]) for eid, m in manifests.items()},
    }
    # Scalar projections have one immutable coordinate per output, even when
    # replaying a durable document before turn-local aliases are available.
    scalars = [
        m
        for m in manifests.values()
        if m.get("scope", {}).get("scope_kind") == "named_metric"
    ]
    if scalars:
        index = ModelEvidenceReferenceIndex.from_records(attribution.evidence, ())
        for manifest in scalars:
            ref = field_reference(manifest["presentation_id"], 0, "value")
            if cell := index.evidence_for_reference(ref):
                evidence_references.setdefault(cell.evidence_id, ref)
    claim_references = claim_context_references(attribution, evidence_references or {})
    value_references = {
        node_id: evidence_references[binding.evidence_id]
        for edge in attribution.edges
        for binding in edge.bindings
        if binding.evidence_id in evidence_references
        for node_id in binding.value_mention_ids
    }
    markdown = _blocks_markdown(
        document.blocks,
        evidence_values,
        result_manifests=manifests,
        evidence_references=evidence_references,
        value_references=value_references,
        claim_references=claim_references,
    ).strip()
    return markdown or document.plain_text.strip()


def answer_verification_state(
    attribution: AttributionGraphSnapshot,
) -> dict[str, object] | None:
    """Project internal verification data, never assistant answer prose."""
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
                    "claim_id": assessment.claim_id,
                    "claim_position": claims[assessment.claim_id].ordinal + 1,
                    "status": assessment.status,
                    "reasons": reasons,
                }
            )
    if not semantic_pending and not limitations:
        return None
    return {
        "semantic_assessment_pending": semantic_pending,
        "claim_limits": limitations,
    }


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
    native_provider: str | None = None,
    provider_item: Mapping[str, Any] | None = None,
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
        native_provider=native_provider,
        provider_item=provider_item,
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
    native_provider: str | None = None,
    provider_item: Mapping[str, Any] | None = None,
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
        native_provider=native_provider,
        provider_item=provider_item,
    )


def validate_response_item(value: object) -> ModelRolloutItem:
    """Validate one persisted transcript item through the discriminated union."""

    return _ROLLOUT_ITEM_ADAPTER.validate_python(value)


def provider_input_from_response_items(
    items: Iterable[ModelRolloutItem],
    *,
    provider: str | None = None,
) -> list[dict[str, object]]:
    """Project typed rollout items into the canonical Responses input shape."""

    provider_input: list[dict[str, object]] = []
    for item in items:
        if isinstance(item, ModelReasoningItem):
            if item.native_provider == provider:
                provider_input.append(thaw_json_value(item.provider_item))
            continue
        if isinstance(item, _NativeProviderProjection) and (
            provider is not None
            and item.native_provider == provider
            and item.provider_item is not None
        ):
            provider_input.append(thaw_json_value(item.provider_item))
            continue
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
    "ModelReasoningItem",
    "ModelResponseItem",
    "ModelRolloutItem",
    "ModelWebSearchCallItem",
    "answer_verification_state",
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
