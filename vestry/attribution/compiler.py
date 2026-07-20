"""The sole provider-Markdown to attributed answer adapter."""

from __future__ import annotations

import hashlib
import re
from collections import defaultdict
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Literal

from markdown_it import MarkdownIt
from markdown_it.token import Token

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
    CitationInline,
    ClaimAssessment,
    ClaimEvidenceEdge,
    CodeBlock,
    DocPoint,
    EvidenceBinding,
    EvidenceItem,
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
    SoftBreakInline,
    TableBlock,
    TableCell,
    TextInline,
    TextMark,
    ThematicBreakBlock,
)
from vestry.attribution.quantity_parser import parse_visible_quantities

_CLAIM_BOUNDARY_RE = re.compile(
    r"(?<=[.!?。！？])(?=\s|$)|"  # noqa: RUF001 - intentional CJK punctuation
    r"(?<=[,，;；])(?=\s*(?:therefore|thus|however|but|so|as\s+a\s+result|"  # noqa: RUF001
    r"因此|所以|但|不过|然而|而|同时|这意味着|由此))",
    re.IGNORECASE,
)
_COMPARATIVE_RE = re.compile(
    r"(?:more|less|higher|lower|increase|decrease|grew|fell|than|"
    r"增加|减少|高于|低于|上升|下降|相比|比)",
    re.IGNORECASE,
)
_RECOMMENDATION_RE = re.compile(
    r"(?:should|recommend|consider|建议|应该|可以考虑|优先)",
    re.IGNORECASE,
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
    alias: str | None = None


@dataclass(slots=True)
class _CompilationState:
    snapshot: AttributionRunSnapshot
    block_seq: int = 0
    leaf_seq: int = 0
    mention_seq: int = 0
    claim_seq: int = 0
    edge_seq: int = 0
    claims: list[AtomicClaim] = field(default_factory=list)
    spans: list[AnswerSpan] = field(default_factory=list)
    edges: list[ClaimEvidenceEdge] = field(default_factory=list)
    assessments: list[ClaimAssessment] = field(default_factory=list)
    issues: list[AttributionIssue] = field(default_factory=list)
    evidence_by_id: dict[str, EvidenceItem] = field(init=False)
    evidence_by_alias: dict[str, EvidenceItem] = field(init=False)
    formula_by_output: dict[str, FormulaRecord] = field(init=False)
    claim_by_leaf: dict[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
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

    def next_id(self, kind: str) -> str:
        attribute = f"{kind}_seq"
        value = getattr(self, attribute) + 1
        setattr(self, attribute, value)
        return f"{self.snapshot.run_id}:{kind}:{value:04d}"


class AnswerAttributor:
    """Compile one buffered model answer into a typed document and graph."""

    @staticmethod
    def compile(
        *,
        raw_markdown: str,
        evidence: AttributionRunSnapshot,
        visibility: Literal["user", "transient"] = "user",
        revision: int = 1,
    ) -> AttributedAnswer:
        if not raw_markdown.strip():
            raise AttributionContractError("Answer markdown must not be blank")
        compiler = _MarkdownAttributionCompiler(evidence)
        blocks = compiler.compile_blocks(raw_markdown)
        compiler.detect_bare_quantities(blocks)
        plain_text = _plain_text_for_blocks(blocks, compiler.state.evidence_by_id)
        document = AnswerDocument.create(
            document_id=evidence.run_id,
            revision=revision,
            visibility=visibility,
            blocks=blocks,
            plain_text=plain_text,
        )
        state = compiler.state
        metrics = _build_metrics(state.claims, state.edges)
        graph = AttributionGraphSnapshot.create(
            graph_id=f"{evidence.run_id}:attribution:1",
            run_id=evidence.run_id,
            session_id=evidence.session_id,
            document_id=document.document_id,
            revision=document.revision,
            sources=evidence.sources,
            evidence=evidence.evidence,
            evidence_spans=evidence.evidence_spans,
            claims=tuple(state.claims),
            answer_spans=tuple(state.spans),
            edges=tuple(state.edges),
            assessments=tuple(state.assessments),
            formulas=evidence.formulas,
            issues=tuple(state.issues),
            metrics=metrics,
        )
        _validate_document_mentions(document, graph)
        return AttributedAnswer(document=document, attribution=graph)


class _MarkdownAttributionCompiler:
    def __init__(self, snapshot: AttributionRunSnapshot) -> None:
        self.state = _CompilationState(snapshot=snapshot)
        self._markdown = (
            MarkdownIt("commonmark").enable("table").enable("strikethrough")
        )

    def compile_blocks(self, raw_markdown: str) -> tuple[AnswerBlock, ...]:
        tokens = self._markdown.parse(raw_markdown)
        blocks, index = self._parse_sequence(tokens, 0, closing=None)
        if index != len(tokens):
            raise AttributionContractError(
                "Markdown token stream did not close cleanly"
            )
        return tuple(blocks)

    def detect_bare_quantities(self, blocks: tuple[AnswerBlock, ...]) -> None:
        for inline in _iter_inlines(blocks):
            if not isinstance(inline, TextInline | LinkInline):
                continue
            if "code" in inline.marks:
                continue
            for quantity in parse_visible_quantities(inline.text):
                claim_id = self.state.claim_by_leaf.get(inline.node_id)
                self.state.issues.append(
                    AttributionIssue(
                        code="BARE_QUANTITY",
                        severity="warning",
                        message=(
                            f"Visible quantity {quantity.surface!r} is not owned by "
                            "an evidence_value node."
                        ),
                        claim_id=claim_id,
                    )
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
                    blocks.append(
                        ParagraphBlock(
                            block_id=block_id,
                            inlines=self._bind_claims(block_id, raw),
                        )
                    )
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
                        inlines=self._bind_claims(
                            block_id,
                            self._parse_inlines(inline.children or []),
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
                blocks.append(BlockquoteBlock(block_id=block_id, blocks=tuple(nested)))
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
                    item_blocks, index = self._parse_sequence(
                        tokens, index + 1, closing="list_item_close"
                    )
                    list_items.append(
                        ListItem(
                            item_id=f"{block_id}:item:{len(list_items) + 1}",
                            blocks=tuple(item_blocks),
                        )
                    )
                if index >= len(tokens):
                    raise AttributionContractError("Unclosed Markdown list")
                index += 1
                start = int(token.attrGet("start") or 1) if ordered else None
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
        index += 1
        cell_seq = 0
        while index < len(tokens) and tokens[index].type != "table_close":
            token = tokens[index]
            if token.type == "thead_open":
                in_header = True
            elif token.type == "thead_close":
                in_header = False
            elif token.type == "tr_open":
                current_row = []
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
                current_row.append(
                    TableCell(
                        cell_id=cell_id,
                        inlines=self._bind_claims(
                            block_id,
                            self._parse_inlines(inline.children or []),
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
                result.append(
                    _RawInline(type="text", text=token.content, marks=(*marks, "code"))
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
                result.append(
                    _RawInline(
                        type="link",
                        text="".join(text_parts),
                        href=token.attrGet("href") or "#",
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
        return result

    def _split_text_markers(
        self,
        text: str,
        marks: tuple[TextMark, ...],
    ) -> list[_RawInline]:
        result: list[_RawInline] = []
        cursor = 0
        for match in _MARKER_RE.finditer(text):
            if match.start() > cursor:
                result.append(
                    _RawInline(
                        type="text", text=text[cursor : match.start()], marks=marks
                    )
                )
            kind = match.group("kind").lower()
            raw_ids = tuple(
                item.strip() for item in match.group("ids").split(",") if item.strip()
            )
            if kind in {"artifact", "proposal"}:
                raise AttributionContractError(
                    f"[{kind}:…] must be the only content in its Markdown block"
                )
            evidence_items = tuple(self._resolve_alias(alias) for alias in raw_ids)
            if kind == "value":
                if len(evidence_items) != 1:
                    raise AttributionContractError(
                        "[value:…] requires exactly one alias"
                    )
                result.append(
                    _RawInline(
                        type="evidence",
                        marks=marks,
                        alias=raw_ids[0],
                        evidence_ids=(evidence_items[0].evidence_id,),
                    )
                )
            else:
                if not evidence_items:
                    raise AttributionContractError("[cite:…] requires evidence aliases")
                result.append(
                    _RawInline(
                        type="citation",
                        evidence_ids=tuple(item.evidence_id for item in evidence_items),
                    )
                )
            cursor = match.end()
        if cursor < len(text):
            result.append(_RawInline(type="text", text=text[cursor:], marks=marks))
        return result

    def _resolve_alias(self, alias: str) -> EvidenceItem:
        item = self.state.evidence_by_alias.get(alias)
        if item is None:
            raise AttributionContractError(f"Unknown evidence alias: {alias}")
        return item

    def _bind_claims(
        self,
        block_id: str,
        raw: list[_RawInline],
    ) -> tuple[InlineNode, ...]:
        segments = _segment_raw_inlines(raw)
        output: list[InlineNode] = []
        for segment in segments:
            if not _raw_visible_text(
                segment, self.state.evidence_by_id
            ).strip() and not any(item.evidence_ids for item in segment):
                output.extend(self._materialize_unclaimed(segment))
                continue
            claim_id = self.state.next_id("claim")
            edge_id = self.state.next_id("edge")
            typed, mention_map = self._materialize_segment(
                segment,
                claim_id=claim_id,
                edge_id=edge_id,
            )
            for inline in typed:
                self.state.claim_by_leaf[inline.node_id] = claim_id
            output.extend(typed)
            claim_text = _inline_visible_text(typed, self.state.evidence_by_id).strip()
            start, end, quote = _span_for_typed_segment(
                block_id, typed, self.state.evidence_by_id
            )
            span_id = f"{claim_id}:span"
            span = AnswerSpan(
                span_id=span_id,
                claim_id=claim_id,
                start=start,
                end=end,
                quote=quote,
                quote_hash=hashlib.sha256(quote.encode("utf-8")).hexdigest(),
            )
            evidence_ids = tuple(mention_map)
            evidence_items = [self.state.evidence_by_id[item] for item in evidence_ids]
            claim_type, verifiability = _classify_claim(claim_text, evidence_items)
            claim = AtomicClaim(
                claim_id=claim_id,
                ordinal=len(self.state.claims),
                claim_text=claim_text,
                answer_span_id=span_id,
                claim_type=claim_type,
                verifiability=verifiability,
                temporal_scope=_common_scope(evidence_items, "temporal_scope"),
            )
            self.state.claims.append(claim)
            self.state.spans.append(span)

            if evidence_items:
                support_mode: Literal["direct", "derived", "joint"]
                formula_id: str | None = None
                if len(evidence_items) >= 2:
                    support_mode = "joint"
                elif evidence_items[0].kind == "calculation":
                    support_mode = "derived"
                    formula = self.state.formula_by_output.get(
                        evidence_items[0].evidence_id
                    )
                    if formula is None:
                        raise AttributionContractError(
                            f"Derived evidence {evidence_items[0].evidence_id} "
                            "lacks a formula record"
                        )
                    formula_id = formula.formula_id
                else:
                    support_mode = "direct"
                value_evidence_ids = {
                    inline.evidence_id
                    for inline in typed
                    if isinstance(inline, EvidenceValueInline)
                }
                opaque_derivation = any(
                    item.kind == "observation" for item in evidence_items
                )
                deterministic_support = not opaque_derivation and set(
                    evidence_ids
                ).issubset(value_evidence_ids)
                bindings = tuple(
                    EvidenceBinding(
                        evidence_id=evidence_id,
                        mention_ids=tuple(mention_map[evidence_id]),
                        evidence_span_ids=self.state.evidence_by_id[
                            evidence_id
                        ].source_span_ids,
                        role="premise",
                    )
                    for evidence_id in evidence_ids
                )
                edge = ClaimEvidenceEdge(
                    edge_id=edge_id,
                    claim_id=claim_id,
                    relation="supports" if deterministic_support else "insufficient",
                    support_mode=support_mode,
                    bindings=bindings,
                    formula_id=formula_id,
                    confidence=min(
                        item.confidence if item.confidence is not None else 1.0
                        for item in evidence_items
                    ),
                    evaluator="deterministic-attributor-v2",
                    explanation=(
                        "Visible evidence values are structurally bound to this claim."
                        if deterministic_support
                        else (
                            "Semantic support has not been established on the hot path."
                        )
                    ),
                )
                self.state.edges.append(edge)
                if opaque_derivation:
                    status = "unverifiable"
                    reason_codes = ("OPAQUE_DERIVATION",)
                elif not deterministic_support:
                    status = "unverifiable"
                    reason_codes = ("SEMANTIC_CHECK_PENDING",)
                elif any(item.kind == "calculation" for item in evidence_items):
                    status = "verified_derived"
                    reason_codes = ()
                elif any(item.source in {"scout", "web"} for item in evidence_items):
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
                    "interpretive" if verifiability == "interpretive" else "unsupported"
                )
                self.state.assessments.append(
                    ClaimAssessment(
                        assessment_id=f"{claim_id}:assessment:inline",
                        claim_id=claim_id,
                        status=status,
                        edge_ids=(),
                        confidence=1.0 if status == "interpretive" else 0.0,
                        reason_codes=("SEMANTIC_CHECK_PENDING",)
                        if status == "interpretive"
                        else ("UNCITED_VERIFIABLE_CLAIM",),
                    )
                )
                if status == "unsupported":
                    self.state.issues.append(
                        AttributionIssue(
                            code="UNCITED_VERIFIABLE_CLAIM",
                            severity="warning",
                            message="A verifiable claim has no evidence edge.",
                            claim_id=claim_id,
                            span_id=span_id,
                        )
                    )
        return tuple(output)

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
    ) -> tuple[list[InlineNode], dict[str, list[str]]]:
        nodes: list[InlineNode] = []
        mention_map: dict[str, list[str]] = defaultdict(list)
        for item in raw:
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
            elif item.type in {"evidence", "citation"}:
                mention_id = self.state.next_id("mention")
                for evidence_id in item.evidence_ids:
                    mention_map[evidence_id].append(mention_id)
                if item.type == "evidence":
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
                else:
                    nodes.append(
                        CitationInline(
                            node_id=leaf_id,
                            mention_id=mention_id,
                            evidence_ids=item.evidence_ids,
                            claim_id=claim_id,
                            edge_id=edge_id,
                        )
                    )
        return nodes, dict(mention_map)


def _require_inline(tokens: list[Token], index: int) -> Token:
    if index >= len(tokens) or tokens[index].type != "inline":
        raise AttributionContractError("Expected Markdown inline token")
    return tokens[index]


def _segment_raw_inlines(raw: list[_RawInline]) -> list[list[_RawInline]]:
    segments: list[list[_RawInline]] = []
    current: list[_RawInline] = []
    for item in raw:
        if item.type == "citation" and not current and segments:
            # A conventional end-of-sentence citation follows the sentence
            # boundary token. Keep it on that atomic claim instead of creating
            # an empty citation-only claim.
            segments[-1].append(item)
            continue
        if item.type not in {"text", "link"}:
            current.append(item)
            if item.type == "hard_break":
                segments.append(current)
                current = []
            continue
        cursor = 0
        for match in _CLAIM_BOUNDARY_RE.finditer(item.text):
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
            leaf_id=start_leaf,
            utf8_offset=len(start_text[:start_local].encode("utf-8")),
            affinity="before",
        ),
        DocPoint(
            block_id=block_id,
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
    text: str,
    evidence: list[EvidenceItem],
) -> tuple[
    Literal["numeric", "qualitative", "comparative", "derived", "recommendation"],
    Literal["verifiable", "interpretive", "normative"],
]:
    if _RECOMMENDATION_RE.search(text):
        return "recommendation", "normative"
    if evidence and any(item.kind == "calculation" for item in evidence):
        return "derived", "verifiable"
    if _COMPARATIVE_RE.search(text):
        return "comparative", "verifiable"
    if evidence and any(item.quantity is not None for item in evidence):
        return "numeric", "verifiable"
    if evidence:
        return "qualitative", "verifiable"
    return "qualitative", "interpretive"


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


def _iter_inlines(blocks: tuple[AnswerBlock, ...]):
    for block in blocks:
        if isinstance(block, ParagraphBlock | HeadingBlock):
            yield from block.inlines
        elif isinstance(block, TableBlock):
            for cell in (*block.header, *(cell for row in block.rows for cell in row)):
                yield from cell.inlines
        elif isinstance(block, ListBlock):
            for item in block.items:
                yield from _iter_inlines(item.blocks)
        elif isinstance(block, BlockquoteBlock):
            yield from _iter_inlines(block.blocks)


def _validate_document_mentions(
    document: AnswerDocument,
    graph: AttributionGraphSnapshot,
) -> None:
    evidence_ids = {item.evidence_id for item in graph.evidence}
    edge_ids = {edge.edge_id for edge in graph.edges}
    claim_ids = {claim.claim_id for claim in graph.claims}
    mention_ids: set[str] = set()
    for inline in _iter_inlines(document.blocks):
        if not isinstance(inline, EvidenceValueInline | CitationInline):
            continue
        if inline.mention_id in mention_ids:
            raise AttributionContractError(f"Duplicate mention id {inline.mention_id}")
        mention_ids.add(inline.mention_id)
        referenced = (
            {inline.evidence_id}
            if isinstance(inline, EvidenceValueInline)
            else set(inline.evidence_ids)
        )
        if referenced - evidence_ids:
            raise AttributionContractError(
                f"Mention {inline.mention_id} has orphan evidence"
            )
        if inline.edge_id not in edge_ids or inline.claim_id not in claim_ids:
            raise AttributionContractError(
                f"Mention {inline.mention_id} has orphan graph links"
            )


def _build_metrics(
    claims: list[AtomicClaim],
    edges: list[ClaimEvidenceEdge],
) -> tuple[AttributionMetric, ...]:
    verifiable = [claim for claim in claims if claim.verifiability == "verifiable"]
    supported_claim_ids = {
        edge.claim_id for edge in edges if edge.relation == "supports"
    }
    supported = sum(claim.claim_id in supported_claim_ids for claim in verifiable)
    denominator = len(verifiable)
    coverage = Decimal(supported) / Decimal(denominator) if denominator else Decimal(1)
    return (
        AttributionMetric(
            name="claim_coverage",
            numerator=supported,
            denominator=denominator,
            value=coverage,
        ),
    )


__all__ = ["AnswerAttributor", "AttributionContractError"]
