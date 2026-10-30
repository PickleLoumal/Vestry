"""The sole provider-Markdown to attributed answer adapter."""

from __future__ import annotations

import ast
import hashlib
import re
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_EVEN, ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Literal

from markdown_it import MarkdownIt
from markdown_it.rules_inline import StateInline
from markdown_it.token import Token
from mdit_py_plugins.dollarmath import dollarmath_plugin
from mdit_py_plugins.tasklists import tasklists_plugin

from vestry.attribution.anchors import AUTHORING_TOKEN_RE
from vestry.attribution.anchors import MARKER_RE as _MARKER_RE
from vestry.attribution.contracts import (
    AnswerBlock,
    AnswerDocument,
    AnswerSpan,
    ArtifactRefBlock,
    AtomicClaim,
    AttributedAnswer,
    AttributionGraphSnapshot,
    AttributionIssue,
    AttributionMetric,
    AttributionRunSnapshot,
    BlockquoteBlock,
    ClaimAssessment,
    ClaimEvidenceEdge,
    CodeBlock,
    DocPoint,
    EvidenceBinding,
    EvidenceItem,
    EvidenceSpan,
    EvidenceValueInline,
    FormulaRecord,
    HardBreakInline,
    HeadingBlock,
    InlineMath,
    InlineNode,
    LinkInline,
    ListBlock,
    ListItem,
    MathBlock,
    ParagraphBlock,
    ProposalRefBlock,
    SentenceCitationGroup,
    SentenceSpan,
    SoftBreakInline,
    SourceRecord,
    TableBlock,
    TableCell,
    TerminalCitationInline,
    TextInline,
    TextMark,
    ThematicBreakBlock,
    contextual_claim_text,
    table_claim_contexts,
)
from vestry.attribution.formula_semantics import (
    infer_formula_quantity_signature,
    quantity_signature,
)
from vestry.attribution.markdown import cjk_emphasis_plugin
from vestry.attribution.quantity_parser import (
    ParsedVisibleQuantity,
    normalize_visible_unit,
    parse_adjacent_quantity_unit,
    parse_count_value_label,
    parse_currency_prefix,
    parse_visible_quantities,
    source_entity_names,
    source_entity_spans,
)
from vestry.attribution.references import EvidenceRecordIndex
from vestry.ledger.currencies import is_supported_currency

_CLAIM_BOUNDARY_RE = re.compile(
    # CJK prose normally has no whitespace after sentence punctuation. Latin
    # punctuation keeps the whitespace/end guard so decimal points and dotted
    # identifiers are never treated as answer boundaries.
    r"(?<=[。！？])|(?<=[.!?])(?=\s|$)",  # noqa: RUF001
)
_STRUCTURED_SCOPE_QUALIFIER_KEYS = r"field|time|entity|measure|aggregation|scenario"
_STRUCTURED_SCOPE_QUALIFIER_PREFIX = rf"\s*(?:{_STRUCTURED_SCOPE_QUALIFIER_KEYS})\s*="
_ATOMIC_BOUNDARY_RE = re.compile(
    rf"(?<=[；;])(?!{_STRUCTURED_SCOPE_QUALIFIER_PREFIX})|"  # noqa: RUF001
    r"(?<=[，,])(?=\s*(?:但|而|因此|所以|不过|然而|同时|其中|but\b|while\b|therefore\b|however\b|so\b))|(?<=——)",  # noqa: RUF001
    re.IGNORECASE,
)
_CALENDAR_LABEL_RE = re.compile(
    r"^\s*(?:(?:19|20)\d{2}\s*[年/-]\s*"
    r"(?:1[0-2]|0?[1-9])\s*(?:月|月份)?"
    r"|(?:1[0-2]|0?[1-9])\s*(?:月|月份))\s*$"
)


class AttributionContractError(ValueError):
    """Fail-closed provider/output contract violation."""


@dataclass(slots=True)
class _RawInline:
    type: Literal[
        "text",
        "link",
        "inline_math",
        "soft_break",
        "hard_break",
        "evidence",
        "citation",
    ]
    text: str = ""
    marks: tuple[TextMark, ...] = ()
    href: str | None = None
    title: str | None = None
    evidence_ids: tuple[str, ...] = ()
    issue_code: str | None = None
    issue_evidence_id: str | None = None
    value_slot: bool = False


@dataclass(slots=True)
class _CompilationState:
    snapshot: AttributionRunSnapshot
    block_seq: int = 0
    leaf_seq: int = 0
    mention_seq: int = 0
    claim_seq: int = 0
    edge_seq: int = 0
    citation_group_seq: int = 0
    claims: list[AtomicClaim] = field(default_factory=list)
    spans: list[AnswerSpan] = field(default_factory=list)
    sentence_spans: list[SentenceSpan] = field(default_factory=list)
    citation_groups: list[SentenceCitationGroup] = field(default_factory=list)
    edges: list[ClaimEvidenceEdge] = field(default_factory=list)
    assessments: list[ClaimAssessment] = field(default_factory=list)
    issues: list[AttributionIssue] = field(default_factory=list)
    evidence_by_id: dict[str, EvidenceItem] = field(init=False)
    evidence_by_alias: dict[str, EvidenceItem] = field(init=False)
    formula_by_output: dict[str, FormulaRecord] = field(init=False)
    entity_names: tuple[str, ...] = field(init=False)
    record_literals: dict[str, tuple[EvidenceItem, ...]] = field(init=False)
    literal_pattern: re.Pattern[str] | None = field(init=False)

    def __post_init__(self) -> None:
        self.entity_names = source_entity_names(self.snapshot.evidence)
        self.evidence_by_id = {
            item.evidence_id: item for item in self.snapshot.evidence
        }
        self.evidence_by_alias = {
            handle.alias: self.evidence_by_id[handle.evidence_id]
            for handle in self.snapshot.handles
        }
        self.formula_by_output = {
            formula.output_evidence_id: formula for formula in self.snapshot.formulas
        }
        records = EvidenceRecordIndex.from_snapshot(self.snapshot).records
        labels = {
            item.literal.lexical_value
            for item in self.snapshot.evidence
            if item.literal is not None and item.literal.datatype != "boolean"
        }
        self.literal_pattern = (
            re.compile(
                "|".join(
                    re.escape(text)
                    for text in sorted(labels, key=lambda text: (-len(text), text))
                )
            )
            if labels
            else None
        )
        accounts: dict[str, list[EvidenceItem]] = defaultdict(list)
        for record in records:
            for child in record.fields:
                item = child.evidence
                if (
                    item.literal is not None
                    and item.metadata.get("entity_type") == "account"
                ):
                    accounts[record.record_id].append(item)
        self.record_literals = {}
        record_keys: dict[str, frozenset[tuple[str, str, str]]] = {}
        for record in records:
            literals = [
                child.evidence for child in record.fields if child.evidence.literal
            ]
            # A foreign key, not a matching account label, establishes ownership.
            account_ids = {
                child.evidence.metadata.get("account_id") for child in record.fields
            }
            if len(account_ids) == 1:
                literals.extend(accounts.get(next(iter(account_ids)), ()))
            for child in record.fields:
                self.record_literals[child.evidence.evidence_id] = tuple(literals)
                record_keys[child.evidence.evidence_id] = frozenset(
                    {
                        (
                            child.evidence.origin_call_id,
                            record.schema_id,
                            record.record_id,
                        )
                    }
                )

        visiting: set[str] = set()

        def calculation_record(eid: str) -> frozenset[tuple[str, str, str]]:
            if eid in record_keys:
                return record_keys[eid]
            formula = self.formula_by_output.get(eid)
            if formula is None or eid in visiting:
                return frozenset()
            visiting.add(eid)
            keys: set[tuple[str, str, str]] = set()
            literals: dict[str, EvidenceItem] = {}
            complete = True
            for input_id in formula.input_evidence_ids:
                source_keys = calculation_record(input_id)
                if source_keys:
                    keys.update(source_keys)
                    literals.update(
                        (item.evidence_id, item)
                        for item in self.record_literals.get(input_id, ())
                    )
                else:
                    quantity = self.evidence_by_id[input_id].quantity
                    # FX rates/declared constants do not select a second record.
                    # An unrelated amount or a multi-record aggregate does.
                    complete &= quantity is not None and (
                        quantity.semantic_role
                        in {"formula_constant", "conversion_factor"}
                        or (
                            quantity.currency is not None
                            and is_supported_currency(quantity.per_unit or "")
                        )
                    )
            visiting.remove(eid)
            record_keys[eid] = frozenset(keys) if complete else frozenset()
            if complete and len(keys) == 1:
                self.record_literals[eid] = tuple(literals.values())
            return record_keys[eid]

        for evidence_id in self.formula_by_output:
            calculation_record(evidence_id)

    def next_id(self, kind: str) -> str:
        attribute = f"{kind}_seq"
        value = getattr(self, attribute) + 1
        setattr(self, attribute, value)
        return f"{self.snapshot.run_id}:{kind}:{value:04d}"


class AnswerAttributor:
    """Compile explicit evidence references into a typed document and graph."""

    @staticmethod
    def compile(
        *,
        raw_markdown: str,
        evidence: AttributionRunSnapshot,
        visibility: Literal["user", "transient"] = "user",
        revision: int = 1,
        document_id: str | None = None,
        artifact_evidence_ids: tuple[str, ...] = (),
        artifact_source_ids: tuple[str, ...] = (),
    ) -> AttributedAnswer:
        if not raw_markdown.strip():
            raise AttributionContractError("Answer markdown must not be blank")
        compiler = _MarkdownAttributionCompiler(evidence)
        blocks = compiler.compile_blocks(raw_markdown)
        compiler.bind_table_contexts(blocks)
        plain_text = _plain_text_for_blocks(blocks, compiler.state.evidence_by_id)
        resolved_document_id = document_id or evidence.run_id
        document = AnswerDocument.create(
            document_id=resolved_document_id,
            revision=revision,
            visibility=visibility,
            blocks=blocks,
            plain_text=plain_text,
        )
        state = compiler.state
        metrics = _build_metrics(state.claims, state.edges)
        graph_sources, graph_evidence, graph_spans, graph_formulas = (
            _answer_graph_closure(
                state.snapshot,
                state.edges,
                artifact_evidence_ids,
                artifact_source_ids,
                document_text=plain_text,
            )
        )
        graph = AttributionGraphSnapshot.create(
            graph_id=f"{resolved_document_id}:attribution:1",
            run_id=evidence.run_id,
            session_id=evidence.session_id,
            document_id=document.document_id,
            revision=document.revision,
            sources=graph_sources,
            evidence=graph_evidence,
            evidence_spans=graph_spans,
            claims=tuple(state.claims),
            answer_spans=tuple(state.spans),
            sentence_spans=tuple(state.sentence_spans),
            citation_groups=tuple(state.citation_groups),
            edges=tuple(state.edges),
            assessments=tuple(state.assessments),
            formulas=graph_formulas,
            issues=tuple(state.issues),
            metrics=metrics,
        )
        return AttributedAnswer.from_validated_parts(
            document=document, attribution=graph
        )


def _attribution_marker(state: StateInline, silent: bool) -> bool:
    """Reserve answer anchors before Markdown consumes them as link labels."""
    match = _MARKER_RE.match(state.src, state.pos)
    if match is None:
        return False
    if not silent:
        state.push("text", "", 0).content = match.group()
    state.pos = match.end()
    return True


class _MarkdownAttributionCompiler:
    def __init__(
        self,
        snapshot: AttributionRunSnapshot,
    ) -> None:
        self.state = _CompilationState(snapshot=snapshot)
        self._markdown = (
            MarkdownIt("commonmark")
            .use(cjk_emphasis_plugin)
            .enable("table")
            .enable("strikethrough")
            .use(
                dollarmath_plugin,
                allow_labels=False,
                allow_space=False,
                allow_digits=False,
            )
            .use(tasklists_plugin)
        )
        self._markdown.inline.ruler.before(
            "link", "attribution_marker", _attribution_marker
        )

    def compile_blocks(self, raw_markdown: str) -> tuple[AnswerBlock, ...]:
        tokens = self._markdown.parse(raw_markdown)
        blocks, index = self._parse_sequence(tokens, 0, closing=None)
        if index != len(tokens):
            raise AttributionContractError(
                "Markdown token stream did not close cleanly"
            )
        return tuple(blocks)

    def bind_table_contexts(
        self,
        blocks: tuple[AnswerBlock, ...],
    ) -> None:
        contexts = table_claim_contexts(blocks, self.state.evidence_by_id)
        spans = {span.span_id: span for span in self.state.spans}
        contextual_claims: set[str] = set()
        for index, claim in enumerate(self.state.claims):
            context = contexts.get(spans[claim.answer_span_id].start.container_id, ())
            if not context:
                continue
            self.state.claims[index] = claim.model_copy(
                update={"claim_text": contextual_claim_text(claim.claim_text, context)}
            )
            contextual_claims.add(claim.claim_id)
        # A correct amount does not establish the period/entity/scenario stated
        # by its surrounding table. Keep the exact value binding, but do not
        # promote that structural predicate to deterministic semantic support.
        for index, edge in enumerate(self.state.edges):
            if edge.claim_id in contextual_claims and edge.relation == "supports":
                self.state.edges[index] = edge.model_copy(
                    update={
                        "relation": "insufficient",
                        "confidence": 0.0,
                        "explanation": (
                            "Value bindings are checked; table context semantic "
                            "support has not been established."
                        ),
                    }
                )
        for index, assessment in enumerate(self.state.assessments):
            if assessment.claim_id in contextual_claims and assessment.status in {
                "verified_direct",
                "verified_derived",
                "supported_external",
                "user_supplied",
            }:
                self.state.assessments[index] = assessment.model_copy(
                    update={
                        "status": "unverifiable",
                        "confidence": 0.0,
                        "reason_codes": (
                            "VALUE_BINDINGS_CHECKED",
                            "SEMANTIC_CHECK_PENDING",
                        ),
                    }
                )

    def _parse_sequence(
        self,
        tokens: list[Token],
        index: int,
        *,
        closing: str | None,
    ) -> tuple[list[AnswerBlock], int]:
        blocks: list[AnswerBlock] = []
        while index < len(tokens):
            token = tokens[index]
            if closing is not None and token.type == closing:
                return blocks, index + 1

            if token.type == "paragraph_open":
                block_id = self.state.next_id("block")
                inline = _require_inline(tokens, index + 1)
                special = self._standalone_reference_block(block_id, inline.content)
                if special is not None:
                    blocks.append(special)
                else:
                    raw = self._parse_inlines(inline.children or [])
                    bound = self._bind_claims(
                        block_id,
                        raw,
                        container_id=block_id,
                        terminal_citations=True,
                    )
                    # A detached citation marker has no visible document role.
                    # _bind_claims records the authoring warning; omitting the
                    # empty paragraph keeps rendering and replay canonical.
                    if bound:
                        blocks.append(ParagraphBlock(block_id=block_id, inlines=bound))
                index += 3
                continue

            if token.type == "heading_open":
                block_id = self.state.next_id("block")
                inline = _require_inline(tokens, index + 1)
                level = int(token.tag.removeprefix("h"))
                blocks.append(
                    HeadingBlock(
                        block_id=block_id,
                        level=level,
                        inlines=self._bind_heading(
                            block_id, self._parse_inlines(inline.children or [])
                        ),
                    )
                )
                index += 3
                continue

            if token.type in {"fence", "code_block"}:
                block_id = self.state.next_id("block")
                language = (
                    token.info.strip().split(maxsplit=1)[0]
                    if token.info.strip()
                    else None
                )
                blocks.append(
                    CodeBlock(block_id=block_id, value=token.content, language=language)
                )
                index += 1
                continue

            if token.type == "math_block":
                blocks.append(
                    MathBlock(
                        block_id=self.state.next_id("block"),
                        value=token.content,
                    )
                )
                index += 1
                continue

            if token.type == "hr":
                blocks.append(ThematicBreakBlock(block_id=self.state.next_id("block")))
                index += 1
                continue

            if token.type == "blockquote_open":
                block_id = self.state.next_id("block")
                nested, index = self._parse_sequence(
                    tokens, index + 1, closing="blockquote_close"
                )
                if nested:
                    blocks.append(
                        BlockquoteBlock(block_id=block_id, blocks=tuple(nested))
                    )
                continue

            if token.type in {"bullet_list_open", "ordered_list_open"}:
                ordered = token.type == "ordered_list_open"
                block_id = self.state.next_id("block")
                close_type = "ordered_list_close" if ordered else "bullet_list_close"
                list_items: list[ListItem] = []
                index += 1
                while index < len(tokens) and tokens[index].type != close_type:
                    if tokens[index].type != "list_item_open":
                        raise AttributionContractError("Malformed Markdown list")
                    checked = None
                    if "task-list-item" in (tokens[index].attrGet("class") or ""):
                        inline = tokens[index + 2]
                        if inline.children and inline.children[0].type == "html_inline":
                            checkbox = inline.children.pop(0)
                            checked = 'checked="checked"' in checkbox.content
                    item_blocks, index = self._parse_sequence(
                        tokens, index + 1, closing="list_item_close"
                    )
                    if item_blocks:
                        list_items.append(
                            ListItem(
                                item_id=f"{block_id}:item:{len(list_items) + 1}",
                                blocks=tuple(item_blocks),
                                checked=checked,
                            )
                        )
                if index >= len(tokens):
                    raise AttributionContractError("Unclosed Markdown list")
                index += 1
                start = int(token.attrGet("start") or 1) if ordered else None
                if list_items:
                    blocks.append(
                        ListBlock(
                            block_id=block_id,
                            ordered=ordered,
                            start=start,
                            items=tuple(list_items),
                        )
                    )
                continue

            if token.type == "table_open":
                table, index = self._parse_table(tokens, index)
                blocks.append(table)
                continue

            if token.type in {"html_block"}:
                block_id = self.state.next_id("block")
                blocks.append(
                    ParagraphBlock(
                        block_id=block_id,
                        inlines=self._bind_claims(
                            block_id,
                            [_RawInline(type="text", text=token.content)],
                            container_id=block_id,
                            terminal_citations=True,
                        ),
                    )
                )
                index += 1
                continue

            if token.nesting == -1:
                raise AttributionContractError(
                    f"Unexpected Markdown close token {token.type}"
                )
            index += 1

        if closing is not None:
            raise AttributionContractError(f"Missing Markdown close token {closing}")
        return blocks, index

    def _parse_table(self, tokens: list[Token], index: int) -> tuple[TableBlock, int]:
        block_id = self.state.next_id("block")
        header: list[TableCell] = []
        rows: list[tuple[TableCell, ...]] = []
        current_row: list[TableCell] | None = None
        in_header = False
        structural_ordinal_columns: set[int] = set()
        date_columns: set[int] = set()
        index += 1
        cell_seq = 0
        row_references: tuple[str, ...] = ()
        while index < len(tokens) and tokens[index].type != "table_close":
            token = tokens[index]
            if token.type == "thead_open":
                in_header = True
            elif token.type == "thead_close":
                in_header = False
            elif token.type == "tr_open":
                current_row = []
                row_ids: list[str] = []
                cursor = index + 1
                while cursor < len(tokens) and tokens[cursor].type != "tr_close":
                    if tokens[cursor].type == "inline":
                        row_ids.extend(
                            eid
                            for part in self._parse_inlines(
                                tokens[cursor].children or []
                            )
                            for eid in part.evidence_ids
                            if not part.issue_code
                        )
                    cursor += 1
                row_references = tuple(dict.fromkeys(row_ids))
            elif token.type == "tr_close":
                if current_row is None:
                    raise AttributionContractError("Malformed Markdown table row")
                if in_header:
                    header.extend(current_row)
                else:
                    rows.append(tuple(current_row))
                current_row = None
            elif token.type in {"th_open", "td_open"}:
                inline = _require_inline(tokens, index + 1)
                cell_seq += 1
                cell_id = f"{block_id}:cell:{cell_seq}"
                if current_row is None:
                    raise AttributionContractError("Markdown table cell outside a row")
                column_index = len(current_row)
                raw = self._parse_inlines(inline.children or [])
                if not in_header:
                    raw = self._bind_record_literals(raw, row_references)
                if in_header and _is_structural_ordinal_table_header(
                    raw,
                    self.state.evidence_by_id,
                ):
                    structural_ordinal_columns.add(column_index)
                if in_header and _raw_visible_text(
                    raw, self.state.evidence_by_id
                ).strip().casefold() in {
                    "date",
                    "transaction date",
                    "日期",
                    "交易日期",
                }:
                    date_columns.add(column_index)
                current_row.append(
                    TableCell(
                        cell_id=cell_id,
                        alignment={
                            "text-align:left": "left",
                            "text-align:center": "center",
                            "text-align:right": "right",
                        }.get(token.attrGet("style") or ""),
                        inlines=(
                            self._materialize_structural(raw)
                            if (
                                (
                                    column_index in structural_ordinal_columns
                                    and re.fullmatch(
                                        r"(?:\d+[.)]?|[-—])",
                                        _raw_visible_text(
                                            raw, self.state.evidence_by_id
                                        ).strip(),
                                    )
                                )
                                or (
                                    column_index in date_columns
                                    and _is_calendar_day(
                                        _raw_visible_text(
                                            raw, self.state.evidence_by_id
                                        )
                                    )
                                )
                            )
                            and not any(
                                item.evidence_ids or item.issue_code for item in raw
                            )
                            else self._bind_table_cell(
                                block_id,
                                raw,
                                container_id=cell_id,
                            )
                        ),
                    )
                )
                index += 2
            index += 1
        if index >= len(tokens):
            raise AttributionContractError("Unclosed Markdown table")
        return TableBlock(
            block_id=block_id, header=tuple(header), rows=tuple(rows)
        ), index + 1

    def _standalone_reference_block(
        self,
        block_id: str,
        content: str,
    ) -> ArtifactRefBlock | ProposalRefBlock | None:
        match = _MARKER_RE.fullmatch(content.strip())
        if match is None:
            return None
        kind = match.group("kind").lower()
        reference_id = match.group("ids").strip()
        if kind == "artifact":
            return ArtifactRefBlock(block_id=block_id, artifact_id=reference_id)
        if kind == "proposal":
            return ProposalRefBlock(block_id=block_id, group_id=reference_id)
        return None

    def _parse_inlines(self, tokens: list[Token]) -> list[_RawInline]:
        result: list[_RawInline] = []
        marks: list[TextMark] = []
        index = 0
        while index < len(tokens):
            token = tokens[index]
            if token.type in {"strong_open", "em_open", "s_open"}:
                mark: TextMark = {
                    "strong_open": "strong",
                    "em_open": "emphasis",
                    "s_open": "strikethrough",
                }[token.type]  # type: ignore[assignment]
                marks.append(mark)
            elif token.type in {"strong_close", "em_close", "s_close"}:
                if marks:
                    marks.pop()
            elif token.type == "text":
                result.extend(self._split_text_markers(token.content, tuple(marks)))
            elif token.type == "code_inline":
                if any(
                    match.group("reference")
                    or (match.group("kind") or "").lower() in {"value", "cite"}
                    for match in AUTHORING_TOKEN_RE.finditer(token.content)
                ):
                    nested = self._markdown.parseInline(token.content)[0].children or []
                    inlines = self._parse_inlines(nested)
                    for inline in inlines:
                        inline.marks = tuple(dict.fromkeys((*marks, *inline.marks)))
                    result.extend(inlines)
                else:
                    result.append(
                        _RawInline(
                            type="text", text=token.content, marks=(*marks, "code")
                        )
                    )
            elif token.type == "link_open":
                close_index = index + 1
                text_parts: list[str] = []
                while (
                    close_index < len(tokens)
                    and tokens[close_index].type != "link_close"
                ):
                    text_parts.append(tokens[close_index].content)
                    close_index += 1
                if close_index >= len(tokens):
                    raise AttributionContractError("Unclosed Markdown link")
                label = "".join(text_parts)
                href = token.attrGet("href") or "#"
                if href.lower().startswith("value:"):
                    evidence = self.state.evidence_by_alias.get(href[6:])
                    value_affixes = (
                        _value_label_affixes(label, evidence)
                        if evidence is not None
                        else None
                    )
                    code = (
                        "UNKNOWN_EVIDENCE_ALIAS"
                        if evidence is None
                        else "VALUE_LABEL_MISMATCH"
                        if value_affixes is None
                        and not value_label_matches(label, evidence)
                        else None
                    )
                    if value_affixes and value_affixes[0]:
                        result.append(
                            _RawInline(
                                type="text", text=value_affixes[0], marks=tuple(marks)
                            )
                        )
                    result.append(
                        _RawInline(
                            type="text" if code else "evidence",
                            # Affixes already own separate text nodes. Keep
                            # only this node's numeral for unit-error demotion.
                            text=evidence.display_value
                            if evidence is not None and value_affixes is not None
                            else label,
                            marks=tuple(marks),
                            issue_code=code,
                            issue_evidence_id=(
                                evidence.evidence_id if evidence and code else None
                            ),
                            evidence_ids=(evidence.evidence_id,)
                            if evidence and not code
                            else (),
                        )
                    )
                    if value_affixes and value_affixes[1]:
                        result.append(
                            _RawInline(
                                type="text", text=value_affixes[1], marks=tuple(marks)
                            )
                        )
                else:
                    result.append(
                        _RawInline(
                            type="link",
                            text=label,
                            href=href,
                            title=token.attrGet("title"),
                            marks=tuple(marks),
                        )
                    )
                index = close_index
            elif token.type == "softbreak":
                result.append(_RawInline(type="soft_break"))
            elif token.type == "hardbreak":
                result.append(_RawInline(type="hard_break"))
            elif token.type == "math_inline":
                result.append(_RawInline(type="inline_math", text=token.content))
            elif token.type == "html_inline":
                result.append(
                    _RawInline(type="text", text=token.content, marks=tuple(marks))
                )
            index += 1
        self._bind_slot_labels(result)
        self._bind_adjacent_units(result)
        return result

    def _bind_slot_labels(self, raw: list[_RawInline]) -> None:
        """Treat an adjacent value label as the existing explicit-link grammar.

        The slot selects identity before inspecting text. This never searches
        the frontier by value. Conflicting labels retain the author's value and
        take the same mismatch path as ``[label](value:ref)``.
        """
        for index in range(len(raw) - 1, -1, -1):
            item = raw[index]
            if not item.value_slot or item.type != "evidence":
                continue
            evidence = self.state.evidence_by_id[item.evidence_ids[0]]
            start = index
            while start and (
                raw[start - 1].type == "text"
                and not raw[start - 1].issue_code
                and "code" not in raw[start - 1].marks
            ):
                start -= 1
            prefixes = raw[start:index]
            text = "".join(prefix.text for prefix in prefixes)
            stripped = text.rstrip()
            label_start: int | None = None
            if evidence.literal is not None:
                label = evidence.literal.lexical_value
                if stripped.endswith(label):
                    offset = len(stripped) - len(label)
                    if not offset or not (
                        stripped[offset - 1].isascii()
                        and stripped[offset - 1].isalnum()
                        and label[0].isascii()
                        and label[0].isalnum()
                    ):
                        label_start = offset
            elif quantities := parse_visible_quantities(text):
                last = quantities[-1]
                tail = text[last.end :]
                _, _, end = parse_adjacent_quantity_unit(tail)
                if not tail[end:].strip():
                    label_start = last.start
            if label_start is None:
                continue
            label = stripped[label_start:]
            if not value_label_matches(label, evidence):
                item.type = "text"
                item.text = ""
                item.issue_code = "VALUE_LABEL_MISMATCH"
                item.issue_evidence_id = evidence.evidence_id
                item.evidence_ids = ()
                continue
            cursor = 0
            for prefix in prefixes:
                end = cursor + len(prefix.text)
                if cursor <= label_start < end:
                    item.marks = tuple(dict.fromkeys((*prefix.marks, *item.marks)))
                prefix.text = prefix.text[: max(0, label_start - cursor)]
                cursor = end
            affixes = _value_label_affixes(label, evidence)
            if affixes is not None:
                if affixes[1]:
                    raw.insert(
                        index + 1,
                        _RawInline(type="text", text=affixes[1], marks=item.marks),
                    )
                if affixes[0]:
                    raw.insert(
                        index,
                        _RawInline(type="text", text=affixes[0], marks=item.marks),
                    )

    def _has_count_denominator(self, evidence_id: str) -> bool:
        formula = self.state.formula_by_output.get(evidence_id)
        if formula is None:
            return False
        expression = ast.parse(formula.expression, mode="eval").body
        while (
            isinstance(expression, ast.Call)
            and isinstance(expression.func, ast.Name)
            and expression.func.id == "round"
        ):
            expression = expression.args[0]
        if not isinstance(expression, ast.BinOp) or not isinstance(
            expression.op, ast.Div
        ):
            return False
        signatures = tuple(
            quantity_signature(self.state.evidence_by_id[ref].quantity)
            for ref in formula.input_evidence_ids
        )
        try:
            denominator = infer_formula_quantity_signature(
                ast.unparse(expression.right), signatures
            )
        except ValueError:
            return False
        return denominator[0] == "count"

    def _bind_adjacent_units(self, raw: list[_RawInline]) -> None:
        for index, item in enumerate(raw):
            if item.type != "evidence":
                continue
            evidence = self.state.evidence_by_id[item.evidence_ids[0]]
            quantity = evidence.quantity
            if quantity is None:
                continue
            if (
                quantity.dimension == "currency"
                and index
                and raw[index - 1].type == "text"
            ):
                prefix = raw[index - 1]
                currency, start = parse_currency_prefix(prefix.text)
                if currency and currency not in (quantity.currency, quantity.per_unit):
                    item.type = "text"
                    item.evidence_ids = ()
                    item.issue_code = "VALUE_LABEL_MISMATCH"
                    continue
                displayed = parse_visible_quantities(item.text)
                if currency and len(displayed) == 1 and displayed[0].unit == currency:
                    prefix.text = prefix.text[:start]
            if index + 1 == len(raw) or raw[index + 1].type != "text":
                continue
            suffixes: list[_RawInline] = []
            for following in raw[index + 1 :]:
                if following.type != "text":
                    break
                suffixes.append(following)
            suffix_text = "".join(suffix.text for suffix in suffixes)
            unit, per_unit, end = parse_adjacent_quantity_unit(suffix_text)
            if not end:
                continue
            next_index = index + 1 + len(suffixes)
            if (
                unit is None
                and is_supported_currency(per_unit)
                and not suffix_text[end:].strip()
                and next_index < len(raw)
                and raw[next_index].type == "evidence"
            ):
                # In "[value:a] / CNY [value:b]", the currency introduces b;
                # the slash separates amounts, not the unit of a.
                following_quantity = self.state.evidence_by_id[
                    raw[next_index].evidence_ids[0]
                ].quantity
                if following_quantity and following_quantity.currency == per_unit:
                    continue
            # A percentage may qualify money ("8% HKD spending"). That
            # currency does not replace its already explicit percent unit.
            if quantity.dimension == "percentage" and is_supported_currency(unit):
                continue
            if (
                per_unit == "count"
                and quantity.dimension == "currency"
                and quantity.per_unit is None
                and self._has_count_denominator(evidence.evidence_id)
            ):
                # A source-backed per-record average is money divided by a
                # dimensionless count. Its prose qualifier does not change
                # the canonical currency unit.
                per_unit = None
            if (
                unit is not None
                and unit != normalize_visible_unit(quantity.canonical_unit)
            ) or (
                per_unit is not None
                and per_unit != normalize_visible_unit(quantity.per_unit)
            ):
                item.type = "text"
                item.issue_evidence_id = evidence.evidence_id
                item.evidence_ids = ()
                item.issue_code = "VALUE_LABEL_MISMATCH"
                continue
            # The canonical marker already renders its unit. Consume only that
            # repeated qualifier, preserving any following authored prose.
            displayed = parse_visible_quantities(evidence.display_value)
            if len(displayed) == 1:
                has_unit = (
                    unit is None or normalize_visible_unit(displayed[0].unit) == unit
                )
                display_tail = evidence.display_value[displayed[0].end :]
                _, displayed_per_unit, _ = parse_adjacent_quantity_unit(display_tail)
                if has_unit and (per_unit is None or displayed_per_unit == per_unit):
                    remaining = end
                    for suffix in suffixes:
                        consumed = min(remaining, len(suffix.text))
                        suffix.text = suffix.text[consumed:]
                        remaining -= consumed
                        if not remaining:
                            break

    def _split_text_markers(
        self,
        text: str,
        marks: tuple[TextMark, ...],
    ) -> list[_RawInline]:
        result: list[_RawInline] = []
        cursor = 0
        for match in _MARKER_RE.finditer(text):
            if match.start() > cursor:
                prefix = text[cursor : match.start()]
                result.append(_RawInline(type="text", text=prefix, marks=marks))
            kind = match.group("kind").lower()
            raw_ids = tuple(
                item.strip() for item in match.group("ids").split(",") if item.strip()
            )
            if kind in {"artifact", "proposal"}:
                raise AttributionContractError(
                    f"[{kind}:…] must be the only content in its Markdown block"
                )
            if kind == "value":
                evidence = (
                    self.state.evidence_by_alias.get(raw_ids[0])
                    if len(raw_ids) == 1
                    else None
                )
                result.append(
                    _RawInline(
                        type="evidence" if evidence is not None else "text",
                        text=evidence.display_value
                        if evidence is not None
                        else "value unavailable",
                        marks=marks,
                        evidence_ids=(evidence.evidence_id,)
                        if evidence is not None
                        else (),
                        issue_code=None
                        if evidence is not None
                        else "UNKNOWN_EVIDENCE_ALIAS"
                        if len(raw_ids) == 1
                        else "INVALID_VALUE_MARKER",
                        value_slot=True,
                    )
                )
            else:
                evidence_items = tuple(
                    item
                    for alias in raw_ids
                    if (item := self.state.evidence_by_alias.get(alias)) is not None
                )
                result.append(
                    _RawInline(
                        type="citation",
                        evidence_ids=tuple(item.evidence_id for item in evidence_items),
                        issue_code="INVALID_CITATION_MARKER"
                        if not raw_ids
                        else "UNKNOWN_EVIDENCE_ALIAS"
                        if len(evidence_items) != len(raw_ids)
                        else None,
                    )
                )
            cursor = match.end()
        if cursor < len(text):
            suffix = text[cursor:]
            result.append(_RawInline(type="text", text=suffix, marks=marks))
        return result

    def _bind_claims(
        self,
        block_id: str,
        raw: list[_RawInline],
        *,
        container_id: str,
        terminal_citations: bool,
    ) -> tuple[InlineNode, ...]:
        output: list[InlineNode] = []
        for sentence in _segment_sentences(raw):
            sentence = self._bind_record_literals(
                sentence,
                tuple(
                    eid
                    for part in sentence
                    if not part.issue_code
                    for eid in part.evidence_ids
                ),
            )
            trailing_break = bool(sentence and sentence[-1].type == "hard_break")
            sentence_content = sentence[:-1] if trailing_break else sentence
            sentence_nodes: list[InlineNode] = []
            sentence_claim_ids: list[str] = []
            sentence_edge_ids: list[str] = []

            for segment in _segment_atomic_claims(sentence_content):
                visible_text = _raw_visible_text(
                    segment, self.state.evidence_by_id
                ).strip()
                if not visible_text:
                    for item in segment:
                        if item.issue_code:
                            self.state.issues.append(
                                AttributionIssue(
                                    code=item.issue_code,
                                    evidence_id=item.issue_evidence_id,
                                    severity="warning",
                                    message=(
                                        "A textless reference cannot supply "
                                        "a visible quantity."
                                    ),
                                )
                            )
                    detached_evidence_ids = tuple(
                        dict.fromkeys(
                            evidence_id
                            for item in segment
                            if item.type == "citation"
                            for evidence_id in item.evidence_ids
                        )
                    )
                    if detached_evidence_ids:
                        self.state.issues.append(
                            AttributionIssue(
                                code="DETACHED_CITATION_MARKER",
                                severity="warning",
                                message=(
                                    "A citation marker had no unambiguous visible "
                                    "claim anchor and was withheld."
                                ),
                            )
                        )
                    else:
                        sentence_nodes.extend(self._materialize_unclaimed(segment))
                    continue
                if _is_structural_segment(segment, self.state.evidence_by_id):
                    sentence_nodes.extend(self._materialize_structural(segment))
                    continue

                claim_id = self.state.next_id("claim")
                edge_id = self.state.next_id("edge")
                typed, evidence_ids, value_mentions = self._materialize_segment(
                    segment,
                    claim_id=claim_id,
                    edge_id=edge_id,
                )
                sentence_nodes.extend(typed)
                sentence_claim_ids.append(claim_id)

                start, end, quote = _span_for_typed_segment(
                    block_id,
                    container_id,
                    typed,
                    self.state.evidence_by_id,
                )
                span_id = f"{claim_id}:span"
                self.state.spans.append(
                    AnswerSpan(
                        span_id=span_id,
                        claim_id=claim_id,
                        start=start,
                        end=end,
                        quote=quote,
                        quote_hash=hashlib.sha256(quote.encode("utf-8")).hexdigest(),
                    )
                )
                evidence_items = [
                    self.state.evidence_by_id[evidence_id]
                    for evidence_id in evidence_ids
                ]
                claim_type, verifiability = _classify_claim(
                    typed, evidence_items, entity_names=self.state.entity_names
                )
                self.state.claims.append(
                    AtomicClaim(
                        claim_id=claim_id,
                        ordinal=len(self.state.claims),
                        claim_text=quote,
                        answer_span_id=span_id,
                        claim_type=claim_type,
                        verifiability=verifiability,
                        temporal_scope=_common_scope(evidence_items, "temporal_scope"),
                    )
                )

                if evidence_items:
                    formula = next(
                        (
                            self.state.formula_by_output[item.evidence_id]
                            for item in evidence_items
                            if item.kind == "calculation"
                            and item.evidence_id in self.state.formula_by_output
                        ),
                        None,
                    )
                    if (
                        any(item.kind == "calculation" for item in evidence_items)
                        and formula is None
                    ):
                        calculation = next(
                            item
                            for item in evidence_items
                            if item.kind == "calculation"
                        )
                        raise AttributionContractError(
                            "Derived evidence "
                            f"{calculation.evidence_id} lacks a formula record"
                        )
                    if formula is not None:
                        support_mode: Literal["direct", "derived", "joint"] = "derived"
                        formula_id = formula.formula_id
                    elif len(evidence_items) >= 2:
                        support_mode = "joint"
                        formula_id = None
                    else:
                        support_mode = "direct"
                        formula_id = None

                    value_evidence_ids = set(value_mentions)
                    opaque_derivation = formula is None and any(
                        item.kind == "observation" and item.quantity is not None
                        for item in evidence_items
                    )
                    exact_value_cell = _is_exact_value_cell(
                        typed,
                        self.state.evidence_by_id,
                    )
                    binding_checked = not opaque_derivation and bool(value_evidence_ids)
                    # A typed value proves its value/unit/source (and an explicit
                    # formula), not arbitrary prose attached to that value.
                    deterministic_support = binding_checked and exact_value_cell
                    bindings = tuple(
                        EvidenceBinding(
                            evidence_id=evidence_id,
                            value_mention_ids=tuple(
                                value_mentions.get(evidence_id, ())
                            ),
                            evidence_span_ids=self.state.evidence_by_id[
                                evidence_id
                            ].source_span_ids,
                            role=(
                                "premise"
                                if evidence_id in value_evidence_ids
                                else "context"
                            ),
                        )
                        for evidence_id in evidence_ids
                    )
                    edge = ClaimEvidenceEdge(
                        edge_id=edge_id,
                        claim_id=claim_id,
                        relation=(
                            "supports" if deterministic_support else "insufficient"
                        ),
                        support_mode=support_mode,
                        bindings=bindings,
                        formula_id=formula_id,
                        confidence=min(
                            item.confidence if item.confidence is not None else 1.0
                            for item in evidence_items
                        )
                        if deterministic_support
                        else 0.0,
                        evaluator="deterministic-attributor-v2",
                        explanation=(
                            "This exact evidence cell is deterministically bound "
                            "to its canonical value and source."
                            if deterministic_support
                            else (
                                "Semantic support has not been established "
                                "on the hot path."
                            )
                        ),
                    )
                    self.state.edges.append(edge)
                    sentence_edge_ids.append(edge_id)

                    if opaque_derivation:
                        status = "unverifiable"
                        reason_codes = ("OPAQUE_DERIVATION",)
                    elif not deterministic_support:
                        status = "unverifiable"
                        reason_codes = (
                            ("VALUE_BINDINGS_CHECKED", "SEMANTIC_CHECK_PENDING")
                            if binding_checked
                            else ("SEMANTIC_CHECK_PENDING",)
                        )
                    elif formula is not None:
                        status = "verified_derived"
                        reason_codes = ()
                    elif all(item.source == "user" for item in evidence_items):
                        status = "user_supplied"
                        reason_codes = ("USER_INPUT_PROVENANCE",)
                    elif any(
                        item.source in {"scout", "web"} for item in evidence_items
                    ):
                        status = "supported_external"
                        reason_codes = ()
                    else:
                        status = "verified_direct"
                        reason_codes = ()
                    self.state.assessments.append(
                        ClaimAssessment(
                            assessment_id=f"{claim_id}:assessment:inline",
                            claim_id=claim_id,
                            status=status,
                            edge_ids=(edge_id,),
                            confidence=edge.confidence,
                            reason_codes=reason_codes,
                        )
                    )
                else:
                    status = (
                        "unverifiable"
                        if verifiability == "interpretive"
                        else "unsupported"
                    )
                    self.state.assessments.append(
                        ClaimAssessment(
                            assessment_id=f"{claim_id}:assessment:inline",
                            claim_id=claim_id,
                            status=status,
                            edge_ids=(),
                            confidence=0.0,
                            reason_codes=("SEMANTIC_CHECK_PENDING",)
                            if status == "unverifiable"
                            else ("UNCITED_VERIFIABLE_CLAIM",),
                        )
                    )

            if terminal_citations and sentence_edge_ids and sentence_nodes:
                group_id = self.state.next_id("citation_group")
                start, end, quote = _span_for_typed_segment(
                    block_id,
                    container_id,
                    sentence_nodes,
                    self.state.evidence_by_id,
                )
                sentence_span_id = f"{group_id}:span"
                self.state.sentence_spans.append(
                    SentenceSpan(
                        span_id=sentence_span_id,
                        citation_group_id=group_id,
                        start=start,
                        end=end,
                        quote=quote,
                        quote_hash=hashlib.sha256(quote.encode("utf-8")).hexdigest(),
                    )
                )
                self.state.citation_groups.append(
                    SentenceCitationGroup(
                        citation_group_id=group_id,
                        ordinal=len(self.state.citation_groups),
                        sentence_span_id=sentence_span_id,
                        claim_ids=tuple(sentence_claim_ids),
                        edge_ids=tuple(sentence_edge_ids),
                    )
                )
                # Span anchors exclude trailing whitespace. Place the citation
                # at that same boundary, before preserved spaces/line breaks.
                end_index = next(
                    i
                    for i, node in enumerate(sentence_nodes)
                    if node.node_id == end.leaf_id
                )
                sentence_nodes.insert(
                    end_index + 1,
                    TerminalCitationInline(
                        node_id=self.state.next_id("leaf"),
                        citation_group_id=group_id,
                    ),
                )

            output.extend(sentence_nodes)
            if trailing_break:
                output.extend(self._materialize_unclaimed([sentence[-1]]))
        return tuple(output)

    def _bind_table_cell(
        self,
        block_id: str,
        raw: list[_RawInline],
        *,
        container_id: str,
    ) -> tuple[InlineNode, ...]:
        if _is_structural_table_cell(
            raw, self.state.evidence_by_id, self.state.entity_names
        ):
            return self._materialize_structural(raw)
        return self._bind_claims(
            block_id,
            raw,
            container_id=container_id,
            terminal_citations=False,
        )

    def _bind_record_literals(
        self,
        raw: list[_RawInline],
        selected_ids: tuple[str, ...],
    ) -> list[_RawInline]:
        """Realize exact fields of explicitly selected records in the same row/sentence.

        Numbers never select records. Matching a name alone never selects one
        either. Conflicting field identities stay unbound; the normal compiler
        and Guardian still own the resulting claim and all its provenance.
        """
        candidates: dict[str, dict[tuple, EvidenceItem]] = defaultdict(dict)
        values_by_identity: dict[tuple, set[str]] = defaultdict(set)
        for eid in selected_ids:
            for item in self.state.record_literals.get(eid, ()):
                literal = item.literal
                key = literal.semantic_key
                identity = (key.field_id, key.entity_id, key.period_id, key.scenario_id)
                candidates[literal.lexical_value].setdefault(identity, item)
                values_by_identity[identity].add(literal.lexical_value)
        exact = {
            text: next(iter(items.values()))
            for text, items in candidates.items()
            if len(items) == 1
            and text
            and text not in {"true", "false"}
            and len(values_by_identity[next(iter(items))]) == 1
        }
        if not exact or self.state.literal_pattern is None:
            return raw
        result: list[_RawInline] = []
        for part in raw:
            if part.type != "text" or part.issue_code:
                result.append(part)
                continue
            cursor = 0
            for match in self.state.literal_pattern.finditer(part.text):
                if match[0] not in exact:
                    continue
                start, end = match.span()
                # Preserve whole source labels (e.g. Pro is not ProMax).
                if (
                    start
                    and part.text[start - 1].isascii()
                    and part.text[start - 1].isalnum()
                    and match[0][0].isascii()
                    and match[0][0].isalnum()
                ) or (
                    end < len(part.text)
                    and part.text[end].isascii()
                    and part.text[end].isalnum()
                    and match[0][-1].isascii()
                    and match[0][-1].isalnum()
                ):
                    continue
                if start > cursor:
                    result.append(
                        _RawInline(
                            type="text", text=part.text[cursor:start], marks=part.marks
                        )
                    )
                result.append(
                    _RawInline(
                        type="evidence",
                        text=match[0],
                        marks=part.marks,
                        evidence_ids=(exact[match[0]].evidence_id,),
                    )
                )
                cursor = end
            if cursor < len(part.text):
                result.append(
                    _RawInline(type="text", text=part.text[cursor:], marks=part.marks)
                )
        return result

    def _bind_heading(
        self,
        block_id: str,
        raw: list[_RawInline],
    ) -> tuple[InlineNode, ...]:
        """Keep heading labels structural while preserving explicit evidence.

        A heading without an attribution marker is presentation only.  When the
        model deliberately places a value/citation marker in a heading, however,
        that evidence must retain its typed mention and claim edge so the normal
        renderer can expose provenance.  Text leaves stay structural to prevent
        list ordinals and calendar labels from becoming bare-quantity warnings.
        """

        if not any(item.evidence_ids or item.issue_code for item in raw):
            return self._materialize_structural(raw)

        return self._bind_claims(
            block_id,
            raw,
            container_id=block_id,
            terminal_citations=False,
        )

    def _materialize_structural(
        self,
        raw: list[_RawInline],
    ) -> tuple[InlineNode, ...]:
        """Render labels/headings without admitting them into the claim graph."""

        nodes: list[InlineNode] = []
        for item in raw:
            if item.issue_code:
                self.state.issues.append(
                    AttributionIssue(
                        code=item.issue_code,
                        evidence_id=item.issue_evidence_id,
                        severity="warning",
                        message=("Value binding failed; authored text was preserved."),
                    )
                )
            if item.type == "citation":
                continue
            leaf_id = self.state.next_id("leaf")
            if item.type == "text":
                nodes.append(
                    TextInline(node_id=leaf_id, text=item.text, marks=item.marks)
                )
            elif item.type == "link":
                nodes.append(
                    LinkInline(
                        node_id=leaf_id,
                        href=item.href or "#",
                        title=item.title,
                        text=item.text,
                        marks=item.marks,
                    )
                )
            elif item.type == "inline_math":
                nodes.append(InlineMath(node_id=leaf_id, value=item.text))
            elif item.type == "soft_break":
                nodes.append(SoftBreakInline(node_id=leaf_id))
            elif item.type == "hard_break":
                nodes.append(HardBreakInline(node_id=leaf_id))
            elif item.type == "evidence":
                evidence = self.state.evidence_by_id[item.evidence_ids[0]]
                nodes.append(
                    TextInline(
                        node_id=leaf_id,
                        text=evidence.display_value,
                        marks=item.marks,
                    )
                )
        return tuple(nodes)

    def _materialize_unclaimed(self, raw: list[_RawInline]) -> list[InlineNode]:
        nodes: list[InlineNode] = []
        for item in raw:
            if item.type == "text":
                nodes.append(
                    TextInline(
                        node_id=self.state.next_id("leaf"),
                        text=item.text,
                        marks=item.marks,
                    )
                )
            elif item.type == "soft_break":
                nodes.append(SoftBreakInline(node_id=self.state.next_id("leaf")))
            elif item.type == "hard_break":
                nodes.append(HardBreakInline(node_id=self.state.next_id("leaf")))
        return nodes

    def _materialize_segment(
        self,
        raw: list[_RawInline],
        *,
        claim_id: str,
        edge_id: str,
    ) -> tuple[list[InlineNode], tuple[str, ...], dict[str, list[str]]]:
        nodes: list[InlineNode] = []
        evidence_ids: list[str] = []
        value_mentions: dict[str, list[str]] = defaultdict(list)
        for item in raw:
            if item.issue_code:
                self.state.issues.append(
                    AttributionIssue(
                        code=item.issue_code,
                        evidence_id=item.issue_evidence_id,
                        severity="warning",
                        claim_id=claim_id,
                        message=("Value binding failed; authored text was preserved."),
                    )
                )
            for evidence_id in item.evidence_ids:
                if evidence_id not in evidence_ids:
                    evidence_ids.append(evidence_id)
            if item.type == "citation":
                continue
            leaf_id = self.state.next_id("leaf")
            if item.type == "text":
                nodes.append(
                    TextInline(node_id=leaf_id, text=item.text, marks=item.marks)
                )
            elif item.type == "link":
                nodes.append(
                    LinkInline(
                        node_id=leaf_id,
                        href=item.href or "#",
                        title=item.title,
                        text=item.text,
                        marks=item.marks,
                    )
                )
            elif item.type == "inline_math":
                nodes.append(InlineMath(node_id=leaf_id, value=item.text))
            elif item.type == "soft_break":
                nodes.append(SoftBreakInline(node_id=leaf_id))
            elif item.type == "hard_break":
                nodes.append(HardBreakInline(node_id=leaf_id))
            elif item.type == "evidence":
                mention_id = self.state.next_id("mention")
                for evidence_id in item.evidence_ids:
                    value_mentions[evidence_id].append(mention_id)
                nodes.append(
                    EvidenceValueInline(
                        node_id=leaf_id,
                        mention_id=mention_id,
                        evidence_id=item.evidence_ids[0],
                        claim_id=claim_id,
                        edge_id=edge_id,
                        marks=item.marks,
                    )
                )
        return nodes, tuple(evidence_ids), dict(value_mentions)


def _value_label_affixes(label: str, evidence: EvidenceItem) -> tuple[str, str] | None:
    quantity = evidence.quantity
    if quantity is not None and quantity.dimension == "ratio":
        # The producer renders a bare ratio; the authored multiplier is prose,
        # just as a count classifier is. Keep it without treating money/scalars
        # as ratios, or replacing a different numerical value.
        match = re.fullmatch(r"(.+?)(\s*(?:倍|times))", label)
        if (
            match is not None
            and value_label_matches(match[1], evidence)
            and match[1] == evidence.display_value
        ):
            return "", match[2]
    return _count_value_label_affixes(label, evidence)


def _count_value_label_affixes(
    label: str, evidence: EvidenceItem
) -> tuple[str, str] | None:
    quantity = evidence.quantity
    if (
        quantity is None
        or quantity.dimension != "count"
        or quantity.canonical_unit != "count"
        or re.fullmatch(r"[0-9]+", evidence.display_value) is None
    ):
        return None
    parsed = parse_count_value_label(label)
    if parsed is None or parsed[0].decimal_value != quantity.decimal_value:
        return None
    _, prefix, suffix = parsed
    number_end = len(label) - len(suffix) if suffix else len(label)
    if label[len(prefix) : number_end] != evidence.display_value:
        return None
    return parsed[1:]


def value_label_matches(label: str, evidence: EvidenceItem) -> bool:
    """Resolve an explicit reference by its quantity, not typography."""
    if label == evidence.display_value:
        return True
    if evidence.literal is not None and evidence.literal.datatype == "date":
        # A selected date keeps its ISO identity. Calendar presentation may omit
        # the year, but every authored component must agree with that identity.
        # Do not parse ambiguous slash dates or infer a date from surrounding prose.
        match = re.fullmatch(
            r"(?:(?P<year>[0-9]{4})年)?(?P<month>[0-9]{1,2})月(?P<day>[0-9]{1,2})日",
            label,
        )
        if match is not None:
            selected = date.fromisoformat(evidence.literal.lexical_value)
            return (
                (match["year"] is None or int(match["year"]) == selected.year)
                and int(match["month"]) == selected.month
                and int(match["day"]) == selected.day
            )
        return False
    quantity = evidence.quantity
    if (
        quantity is not None
        and quantity.dimension == "count"
        and quantity.canonical_unit == "count"
        and re.fullmatch(r"[0-9]+", evidence.display_value)
    ):
        return _count_value_label_affixes(label, evidence) is not None
    visible = parse_visible_quantities(label)
    canonical = parse_visible_quantities(evidence.display_value)
    if quantity is None or len(visible) != 1 or len(canonical) != 1:
        return False
    authored, source = visible[0], canonical[0]
    # The explicit reference owns the canonical unit. An omitted unit is not
    # a conflicting unit; publication still renders the complete source value.
    source_unit = normalize_visible_unit(source.unit)
    if (
        source_unit is None
        and quantity.dimension == "count"
        and quantity.canonical_unit == "count"
    ):
        # Count presentation is a bare number; its typed unit still allows
        # authored count classifiers such as "笔" or "transactions".
        source_unit = "count"
    if (
        authored.unit is not None
        and normalize_visible_unit(authored.unit) != source_unit
    ):
        return False

    # A frequency has the same unit aliases as a duration (month / 月).
    # Normalize only the slash-delimited unit, leaving other prose intact.
    def remainder(text: str, parsed: ParsedVisibleQuantity) -> tuple[str, str]:
        suffix = text[parsed.end :].strip()
        if suffix.startswith("/"):
            suffix = "/" + str(normalize_visible_unit(suffix[1:].strip()))
        return text[: parsed.start].strip(), suffix

    authored_prefix, authored_suffix = remainder(label, authored)
    source_prefix, source_suffix = remainder(evidence.display_value, source)
    if (
        not authored_suffix
        and quantity.per_unit
        and source_suffix == "/" + str(normalize_visible_unit(quantity.per_unit))
    ):
        authored_suffix = source_suffix
    if (authored_prefix, authored_suffix) != (source_prefix, source_suffix):
        return False
    if authored.decimal_value == quantity.decimal_value:
        return True
    if quantity.dimension == "count":
        return False
    # A selected source owns the exact value; a display preset is not a second
    # source of truth. Verify the author's rounding at its stated precision.
    rounding = (
        evidence.presentations[0].rounding_mode
        if evidence.presentations
        else ROUND_HALF_UP
        if quantity.dimension == "currency"
        else ROUND_HALF_EVEN
    )
    try:
        return authored.decimal_value == quantity.decimal_value.quantize(
            authored.granularity, rounding=rounding
        )
    except InvalidOperation:
        return False


def _require_inline(tokens: list[Token], index: int) -> Token:
    if index >= len(tokens) or tokens[index].type != "inline":
        raise AttributionContractError("Expected Markdown inline token")
    return tokens[index]


def _segment_sentences(raw: list[_RawInline]) -> list[list[_RawInline]]:
    return _split_raw_inlines(raw, boundary_re=_CLAIM_BOUNDARY_RE, hard_break=True)


def _segment_atomic_claims(raw: list[_RawInline]) -> list[list[_RawInline]]:
    return _split_raw_inlines(raw, boundary_re=_ATOMIC_BOUNDARY_RE, hard_break=False)


def _split_raw_inlines(
    raw: list[_RawInline],
    *,
    boundary_re: re.Pattern[str],
    hard_break: bool,
) -> list[list[_RawInline]]:
    segments: list[list[_RawInline]] = []
    current: list[_RawInline] = []
    for item in raw:
        if item.type == "citation" and not _raw_segment_has_claim_content(current):
            # Markdown commonly leaves whitespace between terminal punctuation and
            # its citation. A hard break can also leave a break-only segment
            # between them. Bind only to the nearest preceding segment with visible
            # claim content; never invent an anchor across containers/blocks.
            preceding = next(
                (
                    segment
                    for segment in reversed(segments)
                    if _raw_segment_has_claim_content(segment)
                ),
                None,
            )
            if preceding is not None:
                preceding.append(item)
                current = []
                continue
        if item.type not in {"text", "link"} or item.issue_code:
            current.append(item)
            if hard_break and item.type == "hard_break":
                segments.append(current)
                current = []
            continue
        cursor = 0
        for match in boundary_re.finditer(item.text):
            end = match.start()
            if end > cursor:
                current.append(
                    _RawInline(
                        type=item.type,
                        text=item.text[cursor:end],
                        marks=item.marks,
                        href=item.href,
                        title=item.title,
                    )
                )
            if current:
                segments.append(current)
                current = []
            cursor = end
        if cursor < len(item.text):
            current.append(
                _RawInline(
                    type=item.type,
                    text=item.text[cursor:],
                    marks=item.marks,
                    href=item.href,
                    title=item.title,
                )
            )
    if current:
        segments.append(current)
    return segments


def _raw_segment_has_claim_content(raw: list[_RawInline]) -> bool:
    for item in raw:
        if item.type == "evidence":
            return True
        if item.type in {"text", "link", "inline_math"} and item.text.strip():
            return True
    return False


def _is_calendar_day(text: str) -> bool:
    text = text.strip()
    if re.fullmatch(r"\d{2}-\d{2}", text):
        # A date axis may omit the year, including a valid leap day.
        text = f"2000-{text}"
    elif not re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        return False
    try:
        date.fromisoformat(text)
    except ValueError:
        return False
    return True


def _is_structural_table_cell(
    raw: list[_RawInline],
    evidence: dict[str, EvidenceItem],
    entity_names: tuple[str, ...],
) -> bool:
    """Identify table labels/calendar axes that are presentation, not claims."""

    if any(item.evidence_ids or item.issue_code for item in raw):
        return False
    text = _raw_visible_text(raw, evidence).strip()
    if not text:
        return True
    if _CALENDAR_LABEL_RE.fullmatch(text):
        return True
    # Short non-numeric cells are category/metric labels.  Prose, comparisons,
    # and values remain ordinary claims even when placed in a table.
    return (
        len(text) <= 48
        and not parse_visible_quantities(text, entity_names=entity_names)
        and not re.search(r"[。！？.!?；;]", text)  # noqa: RUF001
    )


def _is_structural_ordinal_table_header(
    raw: list[_RawInline],
    evidence: dict[str, EvidenceItem],
) -> bool:
    text = _raw_visible_text(raw, evidence).strip().casefold()
    return text in {"#", "no", "no.", "rank", "index", "序号", "排名", "行号", "排序"}


def _is_structural_segment(
    raw: list[_RawInline],
    evidence: dict[str, EvidenceItem],
) -> bool:
    if any(item.evidence_ids or item.issue_code for item in raw):
        return False
    text = _raw_visible_text(raw, evidence).strip()
    return bool(
        _CALENDAR_LABEL_RE.fullmatch(text) or re.fullmatch(r"\d+\s*[.)、]", text)
    )


def _raw_visible_text(raw: list[_RawInline], evidence: dict[str, EvidenceItem]) -> str:
    parts: list[str] = []
    for item in raw:
        if item.type in {"text", "link", "inline_math"}:
            parts.append(item.text)
        elif item.type == "evidence":
            parts.append(evidence[item.evidence_ids[0]].display_value)
        elif item.type in {"soft_break", "hard_break"}:
            parts.append("\n")
    return "".join(parts)


def _inline_visible_text(
    inlines: list[InlineNode] | tuple[InlineNode, ...],
    evidence: dict[str, EvidenceItem],
) -> str:
    parts: list[str] = []
    for inline in inlines:
        if isinstance(inline, TextInline | LinkInline):
            parts.append(inline.text)
        elif isinstance(inline, EvidenceValueInline):
            parts.append(evidence[inline.evidence_id].display_value)
        elif isinstance(inline, InlineMath):
            parts.append(inline.value)
        elif isinstance(inline, SoftBreakInline | HardBreakInline):
            parts.append("\n")
    return "".join(parts)


def _span_for_typed_segment(
    block_id: str,
    container_id: str,
    inlines: list[InlineNode],
    evidence: dict[str, EvidenceItem],
) -> tuple[DocPoint, DocPoint, str]:
    visible: list[tuple[str, str]] = []
    for inline in inlines:
        text = ""
        if isinstance(inline, TextInline | LinkInline):
            text = inline.text
        elif isinstance(inline, EvidenceValueInline):
            text = evidence[inline.evidence_id].display_value
        elif isinstance(inline, InlineMath):
            text = inline.value
        elif isinstance(inline, SoftBreakInline | HardBreakInline):
            text = "\n"
        visible.append((inline.node_id, text))
    combined = "".join(text for _, text in visible)
    left_trimmed = combined.lstrip()
    quote = left_trimmed.rstrip()
    if not quote:
        raise AttributionContractError("Atomic claim has no visible text")
    start_global = len(combined) - len(left_trimmed)
    end_global = start_global + len(quote)
    start_leaf, start_local = _locate_codepoint(visible, start_global)
    end_leaf, end_local = _locate_codepoint(visible, end_global, prefer_previous=True)
    start_text = next(text for leaf, text in visible if leaf == start_leaf)
    end_text = next(text for leaf, text in visible if leaf == end_leaf)
    return (
        DocPoint(
            block_id=block_id,
            container_id=container_id,
            leaf_id=start_leaf,
            utf8_offset=len(start_text[:start_local].encode("utf-8")),
            affinity="before",
        ),
        DocPoint(
            block_id=block_id,
            container_id=container_id,
            leaf_id=end_leaf,
            utf8_offset=len(end_text[:end_local].encode("utf-8")),
            affinity="after",
        ),
        quote,
    )


def _locate_codepoint(
    visible: list[tuple[str, str]],
    global_offset: int,
    *,
    prefer_previous: bool = False,
) -> tuple[str, int]:
    cursor = 0
    last_nonempty: tuple[str, str] | None = None
    for leaf_id, text in visible:
        next_cursor = cursor + len(text)
        if text:
            last_nonempty = (leaf_id, text)
        if global_offset < next_cursor or (
            global_offset == next_cursor and not prefer_previous
        ):
            return leaf_id, max(0, global_offset - cursor)
        if global_offset == next_cursor and prefer_previous and text:
            return leaf_id, len(text)
        cursor = next_cursor
    if last_nonempty is None:
        raise AttributionContractError("Cannot anchor an empty inline segment")
    return last_nonempty[0], len(last_nonempty[1])


def _classify_claim(
    inlines: list[InlineNode],
    evidence: list[EvidenceItem],
    *,
    entity_names: tuple[str, ...] = (),
) -> tuple[
    Literal["numeric", "qualitative", "derived"],
    Literal["verifiable", "interpretive"],
]:
    """Classify explicit quantities and bindings, without guessing prose meaning."""

    visible_quantities = any(
        parse_visible_quantities(
            inline.value if isinstance(inline, InlineMath) else inline.text,
            entity_names=entity_names,
            in_code=not isinstance(inline, InlineMath) and "code" in inline.marks,
        )
        for inline in inlines
        if isinstance(inline, TextInline | LinkInline | InlineMath)
    )
    if evidence and any(item.kind == "calculation" for item in evidence):
        return "derived", "verifiable"
    if evidence and any(item.quantity is not None for item in evidence):
        return "numeric", "verifiable"
    if evidence:
        return "qualitative", "verifiable"
    if visible_quantities:
        return "numeric", "verifiable"
    return "qualitative", "interpretive"


def _is_exact_value_cell(
    inlines: list[InlineNode],
    evidence: dict[str, EvidenceItem],
) -> bool:
    """Recognize a value-only cell, with no unverified prose predicate."""

    values = [
        evidence.get(inline.evidence_id)
        for inline in inlines
        if isinstance(inline, EvidenceValueInline)
    ]
    if not values or any(
        item is None or (item.literal is None and item.quantity is None)
        for item in values
    ):
        return False
    text = "".join(
        inline.text for inline in inlines if isinstance(inline, TextInline | LinkInline)
    )
    # A producer's exact field label and punctuation are a labelled cell, not
    # an authored economic predicate. Never infer synonyms or causal wording.
    if len(values) == 1:
        text = text.replace(values[0].label, "", 1)
    if text.strip(" \t\r\n.,:;!?。；，：！？()（）"):  # noqa: RUF001
        return False
    return all(
        isinstance(
            inline,
            EvidenceValueInline
            | TextInline
            | LinkInline
            | SoftBreakInline
            | HardBreakInline,
        )
        for inline in inlines
    )


def _common_scope(evidence: list[EvidenceItem], field_name: str) -> str | None:
    values = {
        getattr(item.quantity, field_name)
        for item in evidence
        if item.quantity is not None and getattr(item.quantity, field_name) is not None
    }
    return next(iter(values)) if len(values) == 1 else None


def _plain_text_for_blocks(
    blocks: tuple[AnswerBlock, ...],
    evidence: dict[str, EvidenceItem],
) -> str:
    parts: list[str] = []
    for block in blocks:
        if isinstance(block, ParagraphBlock | HeadingBlock):
            parts.append(_inline_visible_text(block.inlines, evidence))
        elif isinstance(block, CodeBlock | MathBlock):
            parts.append(block.value)
        elif isinstance(block, TableBlock):
            cells = [*block.header, *(cell for row in block.rows for cell in row)]
            parts.append(
                "\n".join(
                    _inline_visible_text(cell.inlines, evidence) for cell in cells
                )
            )
        elif isinstance(block, ListBlock):
            parts.append(
                "\n".join(
                    _plain_text_for_blocks(item.blocks, evidence)
                    for item in block.items
                )
            )
        elif isinstance(block, BlockquoteBlock):
            parts.append(_plain_text_for_blocks(block.blocks, evidence))
    return "\n\n".join(part for part in parts if part)


def _build_metrics(
    claims: list[AtomicClaim],
    edges: list[ClaimEvidenceEdge],
) -> tuple[AttributionMetric, ...]:
    verifiable = [claim for claim in claims if claim.verifiability == "verifiable"]
    if not verifiable:
        return ()
    supported_claim_ids = {
        edge.claim_id for edge in edges if edge.relation == "supports"
    }
    supported = sum(claim.claim_id in supported_claim_ids for claim in verifiable)
    denominator = len(verifiable)
    coverage = Decimal(supported) / Decimal(denominator)
    return (
        AttributionMetric(
            name="claim_coverage",
            numerator=supported,
            denominator=denominator,
            value=coverage,
        ),
    )


def _answer_graph_closure(
    snapshot: AttributionRunSnapshot,
    edges: list[ClaimEvidenceEdge],
    artifact_evidence_ids: tuple[str, ...] = (),
    artifact_source_ids: tuple[str, ...] = (),
    *,
    document_text: str = "",
) -> tuple[
    tuple[SourceRecord, ...],
    tuple[EvidenceItem, ...],
    tuple[EvidenceSpan, ...],
    tuple[FormulaRecord, ...],
]:
    """Project the run corpus to the evidence closure used by this answer."""

    evidence_ids = {
        binding.evidence_id for edge in edges for binding in edge.bindings
    } | set(artifact_evidence_ids)
    if evidence_ids - {item.evidence_id for item in snapshot.evidence}:
        raise AttributionContractError("Artifact references unknown evidence")
    if set(artifact_source_ids) - {source.source_id for source in snapshot.sources}:
        raise AttributionContractError("Artifact references unknown sources")
    # Name recognition also depends on source context when an answer lists
    # names without amounts. Retain one existing witness per used name so
    # validation and replay do not reclassify its digits after graph pruning.
    names_needed = {
        name
        for name in source_entity_names(snapshot.evidence)
        if source_entity_spans(document_text, (name,))
    }
    for item in snapshot.evidence:
        names = names_needed.intersection(source_entity_names((item,)))
        if names:
            evidence_ids.add(item.evidence_id)
            names_needed.difference_update(names)
    formula_by_output = {
        formula.output_evidence_id: formula for formula in snapshot.formulas
    }
    included_formula_ids: set[str] = set()
    pending = list(evidence_ids)
    while pending:
        evidence_id = pending.pop()
        formula = formula_by_output.get(evidence_id)
        if formula is None or formula.formula_id in included_formula_ids:
            continue
        included_formula_ids.add(formula.formula_id)
        for input_id in formula.input_evidence_ids:
            if input_id not in evidence_ids:
                evidence_ids.add(input_id)
                pending.append(input_id)

    graph_evidence = tuple(
        item for item in snapshot.evidence if item.evidence_id in evidence_ids
    )
    span_ids = {span_id for item in graph_evidence for span_id in item.source_span_ids}
    graph_spans = tuple(
        span for span in snapshot.evidence_spans if span.span_id in span_ids
    )
    source_ids = {span.source_id for span in graph_spans} | set(artifact_source_ids)
    graph_sources = tuple(
        source for source in snapshot.sources if source.source_id in source_ids
    )
    graph_formulas = tuple(
        formula
        for formula in snapshot.formulas
        if formula.formula_id in included_formula_ids
    )
    return graph_sources, graph_evidence, graph_spans, graph_formulas


__all__ = ["AnswerAttributor", "AttributionContractError"]
