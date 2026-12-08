"""Deterministic, fail-closed validation for attributed answers.

This module validates identities and graph closure.  It deliberately does not
guess provenance from numeric proximity: visible quantities are either owned by
an ``evidence_value`` node or reported as leaks.
"""

from __future__ import annotations

import decimal
import re
from bisect import bisect_left, bisect_right
from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, replace
from decimal import Decimal, DecimalException
from itertools import pairwise

from pydantic import BaseModel, ConfigDict, Field

from vestry.attribution.contracts import (
    AnswerBlock,
    AnswerDocument,
    AnswerSpan,
    AttributionGraphSnapshot,
    AttributionIssue,
    BlockquoteBlock,
    EvidenceItem,
    EvidenceValueInline,
    FormulaRecord,
    HardBreakInline,
    HeadingBlock,
    InlineMath,
    InlineNode,
    LinkInline,
    ListBlock,
    NoticeBlock,
    ParagraphBlock,
    SoftBreakInline,
    TableBlock,
    TerminalCitationInline,
    TextInline,
    contextual_claim_text,
    table_claim_contexts,
)
from vestry.attribution.formula_semantics import (
    declared_quantity_signature,
    evaluate_decimal_expression,
    infer_formula_quantity_signature,
    quantity_signature,
)
from vestry.attribution.quantity_parser import (
    ParsedVisibleQuantity,
    cited_literal_integer_spans,
    parse_visible_quantities,
    source_entity_names,
    source_entity_spans,
)
from vestry.attribution.quantity_parser import (
    normalize_visible_unit as _normalize_unit,
)
from vestry.attribution.references import MODEL_EVIDENCE_REFERENCE_PATTERN
from vestry.attribution.web_trends import conflicting_trend, quantity_trend, subject_directions

# A parsed Markdown anchor has already left the text node. A reserved reference
# still visible here is prose the user would see, including mixed CJK delimiters.
UNBOUND_REFERENCE_RE = re.compile(
    rf"[\[\u3010\uff3b](?:cite|fact|value)[:\uff1a]{MODEL_EVIDENCE_REFERENCE_PATTERN}"
    rf"(?:\s*,\s*{MODEL_EVIDENCE_REFERENCE_PATTERN})*[\]\u3011\uff3d]"
    r"|【v[1-9][0-9]*(?:†L[1-9][0-9]*(?:-L?[1-9][0-9]*)?)?】"
    rf"|[\]\u3011\uff3d][(\uff08](?:value|result)[:\uff1a]{MODEL_EVIDENCE_REFERENCE_PATTERN}[)\uff09]",
    re.IGNORECASE,
)

# CanonicalQuantity stores percentages with canonical_unit "percent"; visible
# prose renders them with the "%" sign.


class AttributionValidationReport(BaseModel):
    """Transport-safe result of one deterministic Guardian pass."""

    model_config = ConfigDict(strict=True, frozen=True, extra="forbid")

    is_valid: bool
    issues: tuple[AttributionIssue, ...] = ()
    checked_claim_count: int = Field(ge=0)
    checked_mention_count: int = Field(ge=0)
    checked_formula_count: int = Field(ge=0)
    checked_citation_group_count: int = Field(ge=0)


@dataclass(frozen=True, slots=True)
class _Mention:
    mention_id: str
    evidence_ids: frozenset[str]
    claim_id: str
    edge_id: str
    node_id: str


@dataclass(frozen=True, slots=True)
class _Leaf:
    block_id: str
    container_id: str
    ordinal: int
    inline: InlineNode
    visible_text: str


class _IssueCollector:
    def __init__(self, initial: Iterable[AttributionIssue] = ()) -> None:
        self._issues: list[AttributionIssue] = []
        self._keys: set[tuple[object, ...]] = set()
        for issue in initial:
            self.add_issue(issue)

    def add_issue(self, issue: AttributionIssue) -> None:
        key = (
            issue.code,
            issue.severity,
            issue.message,
            issue.claim_id,
            issue.evidence_id,
            issue.mention_id,
            issue.span_id,
        )
        if key not in self._keys:
            self._keys.add(key)
            self._issues.append(issue)

    def add(
        self,
        code: str,
        message: str,
        *,
        severity: str = "error",
        claim_id: str | None = None,
        evidence_id: str | None = None,
        mention_id: str | None = None,
        span_id: str | None = None,
    ) -> None:
        self.add_issue(
            AttributionIssue(
                code=code,
                severity=severity,
                message=message,
                claim_id=claim_id,
                evidence_id=evidence_id,
                mention_id=mention_id,
                span_id=span_id,
            )
        )

    @property
    def issues(self) -> tuple[AttributionIssue, ...]:
        return tuple(self._issues)


def validate_attribution(
    *,
    document: AnswerDocument,
    attribution: AttributionGraphSnapshot,
    on_progress: Callable[[int, int], None] | None = None,
) -> AttributionValidationReport:
    """Validate answer semantics after its owning contracts decode or seal it."""

    issues = _IssueCollector(attribution.issues)
    if document.document_id != attribution.document_id:
        issues.add("DOCUMENT_ID_MISMATCH", "Document and attribution IDs differ.")
    if document.revision != attribution.revision:
        issues.add("DOCUMENT_REVISION_MISMATCH", "Document revisions differ.")

    evidence = _unique_index(
        attribution.evidence,
        "evidence_id",
        "DUPLICATE_EVIDENCE_ID",
        issues,
    )
    sources = _unique_index(
        attribution.sources,
        "source_id",
        "DUPLICATE_SOURCE_ID",
        issues,
    )
    evidence_spans = _unique_index(
        attribution.evidence_spans,
        "span_id",
        "DUPLICATE_EVIDENCE_SPAN_ID",
        issues,
    )
    claims = _unique_index(
        attribution.claims,
        "claim_id",
        "DUPLICATE_CLAIM_ID",
        issues,
    )
    answer_spans = _unique_index(
        attribution.answer_spans,
        "span_id",
        "DUPLICATE_ANSWER_SPAN_ID",
        issues,
    )
    sentence_spans = _unique_index(
        attribution.sentence_spans,
        "span_id",
        "DUPLICATE_SENTENCE_SPAN_ID",
        issues,
    )
    citation_groups = _unique_index(
        attribution.citation_groups,
        "citation_group_id",
        "DUPLICATE_CITATION_GROUP_ID",
        issues,
    )
    edges = _unique_index(
        attribution.edges,
        "edge_id",
        "DUPLICATE_EDGE_ID",
        issues,
    )
    formulas = _unique_index(
        attribution.formulas,
        "formula_id",
        "DUPLICATE_FORMULA_ID",
        issues,
    )

    leaves, mentions, terminal_citations = _document_index(
        document, evidence, issues, attribution.edges
    )
    leaves_by_container = _leaf_container_index(leaves)
    _validate_claim_span_closure(
        claims=claims,
        answer_spans=answer_spans,
        table_contexts=table_claim_contexts(document.blocks, evidence),
        leaves=leaves,
        leaves_by_container=leaves_by_container,
        issues=issues,
    )
    _validate_mention_edge_closure(
        mentions=mentions,
        on_progress=on_progress,
        evidence=evidence,
        evidence_spans=evidence_spans,
        claims=claims,
        edges=edges,
        issues=issues,
    )
    _validate_citation_groups(
        groups=citation_groups,
        sentence_spans=sentence_spans,
        answer_spans=answer_spans,
        terminal_citations=terminal_citations,
        claims=claims,
        edges=edges,
        evidence=evidence,
        leaves=leaves,
        leaves_by_container=leaves_by_container,
        issues=issues,
    )
    _validate_assessments(attribution, claims, edges, issues)
    _validate_sources(evidence, evidence_spans, sources, issues)
    _validate_quantities(evidence.values(), issues)
    _validate_authored_text(
        document,
        leaves,
        answer_spans,
        issues,
        leaves_by_container=leaves_by_container,
        edges=edges.values(),
        claims=claims.values(),
        evidence=evidence,
    )
    _validate_formulas(
        formulas=tuple(formulas.values()),
        evidence=evidence,
        edges=edges,
        issues=issues,
    )

    result_issues = issues.issues
    return AttributionValidationReport(
        is_valid=not any(issue.severity == "error" for issue in result_issues),
        issues=result_issues,
        checked_claim_count=len(claims),
        checked_mention_count=len(mentions),
        checked_formula_count=len(formulas),
        checked_citation_group_count=len(citation_groups),
    )


def binding_target_issues(
    *, document: AnswerDocument, attribution: AttributionGraphSnapshot
) -> tuple[AttributionIssue, ...]:
    """Compatibility entry point for callers that only need diagnostics."""
    return binding_target_analysis(document=document, attribution=attribution)[0]


def binding_target_analysis(
    *, document: AnswerDocument, attribution: AttributionGraphSnapshot
) -> tuple[tuple[AttributionIssue, ...], dict[str, tuple[ParsedVisibleQuantity, ...]]]:
    """Locate binding targets only; this is not a final validation verdict.

    Share the canonical bare-quantity and uncited-assessment rules while leaving
    provenance, hashes, formulas and graph closure to final Guardian validation.
    """

    issues = _IssueCollector(attribution.issues)
    evidence = _unique_index(
        attribution.evidence, "evidence_id", "DUPLICATE_EVIDENCE_ID", issues
    )
    answer_spans = _unique_index(
        attribution.answer_spans, "span_id", "DUPLICATE_ANSWER_SPAN_ID", issues
    )
    leaves, _, _ = _document_index(document, evidence, issues, attribution.edges)
    for assessment in attribution.assessments:
        _add_uncited_assessment_issue(assessment, issues)
    quantities = _validate_authored_text(
        document,
        leaves,
        answer_spans,
        issues,
        leaves_by_container=_leaf_container_index(leaves),
        edges=attribution.edges,
        evidence=evidence,
    )
    return (
        tuple(
            issue
            for issue in issues.issues
            if issue.code in {"BARE_QUANTITY", "UNCITED_VERIFIABLE_CLAIM"}
        ),
        quantities,
    )


def literal_integer_ranges(
    *,
    document: AnswerDocument,
    attribution: AttributionGraphSnapshot,
    selected_literals_by_claim: Mapping[str, Iterable[str]] | None = None,
) -> dict[str, tuple[tuple[int, int], ...]]:
    """Locate source-field integers before a selector rewrites numeric slots.

    The caller supplies only string literals from its validated source choices.
    Ranges are character offsets within each leaf, with the same claim-local
    rule used by bare-quantity validation; they are not financial value proofs.
    """
    evidence = {item.evidence_id: item for item in attribution.evidence}
    leaves, _, _ = _document_index(
        document, evidence, _IssueCollector(), attribution.edges
    )
    literals = _claim_literal_texts(attribution.edges, evidence)
    for claim_id, texts in (selected_literals_by_claim or {}).items():
        literals[claim_id].update(texts)
    _, ranges = _claim_literal_ranges(
        leaves,
        attribution.answer_spans,
        _leaf_container_index(leaves),
        literals,
    )
    return {node_id: tuple(values) for node_id, values in ranges.items()}


def _leaf_container_index(leaves):
    leaves_by_container: dict[str, list[_Leaf]] = defaultdict(list)
    for leaf in leaves.values():
        leaves_by_container[leaf.container_id].append(leaf)
    for container in leaves_by_container.values():
        container.sort(key=lambda leaf: leaf.ordinal)
    return leaves_by_container


def _unique_index(items, attribute, code, issues):
    result = {}
    for item in items:
        identity = getattr(item, attribute)
        if identity in result:
            issues.add(code, f"Duplicate {attribute}: {identity}.")
            continue
        result[identity] = item
    return result


def _walk_blocks(blocks: tuple[AnswerBlock, ...]):
    for block in blocks:
        yield block
        if isinstance(block, ListBlock):
            for item in block.items:
                yield from _walk_blocks(item.blocks)
        elif isinstance(block, BlockquoteBlock):
            yield from _walk_blocks(block.blocks)


def _block_inlines(block: AnswerBlock):
    if isinstance(block, ParagraphBlock | HeadingBlock | NoticeBlock):
        yield from block.inlines
    elif isinstance(block, TableBlock):
        for cell in block.header:
            yield from cell.inlines
        for row in block.rows:
            for cell in row:
                yield from cell.inlines


def _block_inline_containers(block: AnswerBlock):
    if isinstance(block, ParagraphBlock | HeadingBlock | NoticeBlock):
        yield block.block_id, block.inlines
    elif isinstance(block, TableBlock):
        for cell in (*block.header, *(cell for row in block.rows for cell in row)):
            yield cell.cell_id, cell.inlines


def _visible_text(inline: InlineNode, evidence: dict[str, EvidenceItem]) -> str:
    if isinstance(inline, TextInline | LinkInline):
        return inline.text
    if isinstance(inline, InlineMath):
        return inline.value
    if isinstance(inline, EvidenceValueInline):
        item = evidence.get(inline.evidence_id)
        return (
            inline.display_value
            if inline.display_value is not None
            else item.display_value
            if item is not None
            else ""
        )
    if isinstance(inline, SoftBreakInline | HardBreakInline):
        return "\n"
    return ""


def _document_index(document, evidence, issues, edges=()):
    evidence_edges = {edge.edge_id: edge for edge in edges}
    value_bindings = {
        node_id: (binding.evidence_id, edge.claim_id, edge.edge_id)
        for edge in edges
        for binding in edge.bindings
        for node_id in binding.value_mention_ids
    }
    block_ids: set[str] = set()
    leaves: dict[str, _Leaf] = {}
    mentions: dict[str, _Mention] = {}
    terminal_citations: dict[str, str] = {}
    container_ordinal: defaultdict[str, int] = defaultdict(int)
    for block in _walk_blocks(document.blocks):
        if block.block_id in block_ids:
            issues.add("DUPLICATE_BLOCK_ID", f"Duplicate block ID {block.block_id}.")
        block_ids.add(block.block_id)
        for container_id, inlines in _block_inline_containers(block):
            for inline in inlines:
                ordinal = container_ordinal[container_id]
                container_ordinal[container_id] += 1
                if inline.node_id in leaves:
                    issues.add(
                        "DUPLICATE_LEAF_ID", f"Duplicate leaf ID {inline.node_id}."
                    )
                leaves.setdefault(
                    inline.node_id,
                    _Leaf(
                        block_id=block.block_id,
                        container_id=container_id,
                        ordinal=ordinal,
                        inline=inline,
                        visible_text=_visible_text(inline, evidence),
                    ),
                )
                if isinstance(inline, TerminalCitationInline):
                    if inline.citation_group_id in terminal_citations:
                        issues.add(
                            "DUPLICATE_TERMINAL_CITATION",
                            "A citation group is rendered more than once.",
                        )
                    terminal_citations.setdefault(
                        inline.citation_group_id, inline.node_id
                    )
                    continue
                if isinstance(inline, EvidenceValueInline):
                    mention_id = inline.mention_id
                    evidence_id, claim_id, edge_id = (
                        inline.evidence_id,
                        inline.claim_id,
                        inline.edge_id,
                    )
                elif (
                    isinstance(inline, TextInline) and inline.node_id in value_bindings
                ):
                    mention_id = inline.node_id
                    evidence_id, claim_id, edge_id = value_bindings[inline.node_id]
                else:
                    continue
                mention = _Mention(
                    mention_id=mention_id,
                    evidence_ids=frozenset(
                        (
                            evidence_id,
                            *(
                                binding.evidence_id
                                for binding in evidence_edges[edge_id].bindings
                                if mention_id in binding.value_mention_ids
                            ),
                        )
                        if edge_id in evidence_edges
                        else (evidence_id,)
                    ),
                    claim_id=claim_id,
                    edge_id=edge_id,
                    node_id=inline.node_id,
                )
                if mention.mention_id in mentions:
                    issues.add(
                        "DUPLICATE_MENTION_ID",
                        f"Duplicate mention ID {mention.mention_id}.",
                        mention_id=mention.mention_id,
                    )
                mentions.setdefault(mention.mention_id, mention)
    return leaves, mentions, terminal_citations


def _validate_claim_span_closure(
    *,
    claims,
    answer_spans,
    table_contexts,
    leaves,
    leaves_by_container,
    issues,
):
    ordinals = [claim.ordinal for claim in claims.values()]
    if sorted(ordinals) != list(range(len(ordinals))):
        issues.add(
            "CLAIM_ORDINAL_GAP",
            "Claim ordinals must be unique and contiguous from zero.",
        )
    for claim in claims.values():
        span = answer_spans.get(claim.answer_span_id)
        if span is None:
            issues.add(
                "ORPHAN_CLAIM_SPAN",
                f"Claim {claim.claim_id} references missing answer span.",
                claim_id=claim.claim_id,
            )
        elif span.claim_id != claim.claim_id:
            issues.add(
                "CLAIM_SPAN_MISMATCH",
                f"Claim {claim.claim_id} and span {span.span_id} are not reciprocal.",
                claim_id=claim.claim_id,
                span_id=span.span_id,
            )
        elif claim.claim_text not in {
            span.quote,
            contextual_claim_text(
                span.quote, table_contexts.get(span.start.container_id, ())
            ),
        }:
            issues.add(
                "CLAIM_TEXT_MISMATCH",
                f"Claim {claim.claim_id} text differs from its answer span.",
                claim_id=claim.claim_id,
                span_id=span.span_id,
            )
    for span in answer_spans.values():
        claim = claims.get(span.claim_id)
        if claim is None:
            issues.add(
                "ORPHAN_ANSWER_SPAN",
                f"Answer span {span.span_id} references missing claim.",
                claim_id=span.claim_id,
                span_id=span.span_id,
            )
            continue
        if claim.answer_span_id != span.span_id:
            issues.add(
                "CLAIM_SPAN_MISMATCH",
                f"Span {span.span_id} is not owned by claim {span.claim_id}.",
                claim_id=span.claim_id,
                span_id=span.span_id,
            )
        _validate_answer_span(span, leaves, leaves_by_container, issues)
    _validate_non_overlapping_spans(answer_spans.values(), leaves, issues)


def _leaves_in_range(leaves_by_container, start: _Leaf, end: _Leaf):
    container = leaves_by_container[start.container_id]
    left = bisect_left(container, start.ordinal, key=lambda leaf: leaf.ordinal)
    right = bisect_right(container, end.ordinal, key=lambda leaf: leaf.ordinal)
    return container[left:right]


def _validate_answer_span(
    span: AnswerSpan, leaves: dict[str, _Leaf], leaves_by_container, issues
) -> None:
    start = leaves.get(span.start.leaf_id)
    end = leaves.get(span.end.leaf_id)
    if start is None or end is None:
        issues.add(
            "ORPHAN_SPAN_ANCHOR",
            f"Answer span {span.span_id} has a missing leaf anchor.",
            claim_id=span.claim_id,
            span_id=span.span_id,
        )
        return
    if (
        start.block_id != span.start.block_id
        or end.block_id != span.end.block_id
        or start.block_id != end.block_id
        or start.container_id != span.start.container_id
        or end.container_id != span.end.container_id
        or start.container_id != end.container_id
    ):
        issues.add(
            "SPAN_BLOCK_MISMATCH",
            f"Answer span {span.span_id} crosses or misidentifies a block.",
            claim_id=span.claim_id,
            span_id=span.span_id,
        )
        return
    start_offset = _decode_offset(start.visible_text, span.start.utf8_offset)
    end_offset = _decode_offset(end.visible_text, span.end.utf8_offset)
    if start_offset is None or end_offset is None or start.ordinal > end.ordinal:
        issues.add(
            "INVALID_SPAN_OFFSET",
            f"Answer span {span.span_id} has invalid UTF-8 offsets.",
            claim_id=span.claim_id,
            span_id=span.span_id,
        )
        return
    block_leaves = _leaves_in_range(leaves_by_container, start, end)
    parts: list[str] = []
    for leaf in block_leaves:
        left = start_offset if leaf.ordinal == start.ordinal else 0
        right = end_offset if leaf.ordinal == end.ordinal else len(leaf.visible_text)
        if left > right:
            issues.add(
                "INVALID_SPAN_OFFSET",
                f"Answer span {span.span_id} ends before it starts.",
                claim_id=span.claim_id,
                span_id=span.span_id,
            )
            return
        parts.append(leaf.visible_text[left:right])
    if "".join(parts) != span.quote:
        issues.add(
            "SPAN_QUOTE_MISMATCH",
            f"Answer span {span.span_id} quote does not match the document leaves.",
            claim_id=span.claim_id,
            span_id=span.span_id,
        )


def _decode_offset(text: str, offset: int) -> int | None:
    encoded = text.encode("utf-8")
    if offset > len(encoded):
        return None
    try:
        return len(encoded[:offset].decode("utf-8"))
    except UnicodeDecodeError:
        return None


def _validate_non_overlapping_spans(spans, leaves, issues) -> None:
    ranges_by_block: defaultdict[
        str, list[tuple[tuple[int, int], tuple[int, int], str]]
    ] = defaultdict(list)
    for span in spans:
        start = leaves.get(span.start.leaf_id)
        end = leaves.get(span.end.leaf_id)
        if start is None or end is None or start.container_id != end.container_id:
            continue
        ranges_by_block[start.container_id].append(
            (
                (start.ordinal, span.start.utf8_offset),
                (end.ordinal, span.end.utf8_offset),
                span.span_id,
            )
        )
    for ranges in ranges_by_block.values():
        ordered = sorted(ranges)
        for previous, current in pairwise(ordered):
            if current[0] < previous[1]:
                issues.add(
                    "OVERLAPPING_ANSWER_SPANS",
                    f"Answer spans {previous[2]} and {current[2]} overlap.",
                    span_id=current[2],
                )


def _validate_mention_edge_closure(
    *, mentions, evidence, evidence_spans, claims, edges, issues, on_progress=None
):
    bound_occurrences: defaultdict[str, list[tuple[str, str, str]]] = defaultdict(list)
    for edge in edges.values():
        if edge.claim_id not in claims:
            issues.add(
                "ORPHAN_EDGE_CLAIM",
                f"Edge {edge.edge_id} references missing claim {edge.claim_id}.",
                claim_id=edge.claim_id,
            )
        bound_evidence_ids = [binding.evidence_id for binding in edge.bindings]
        if len(bound_evidence_ids) != len(set(bound_evidence_ids)):
            issues.add(
                "DUPLICATE_EDGE_EVIDENCE",
                f"Edge {edge.edge_id} repeats an evidence binding.",
                claim_id=edge.claim_id,
            )
        for binding in edge.bindings:
            if len(binding.evidence_span_ids) != len(set(binding.evidence_span_ids)):
                issues.add(
                    "DUPLICATE_EVIDENCE_LOCALIZATION",
                    f"Binding for {binding.evidence_id} repeats an evidence span.",
                    claim_id=edge.claim_id,
                    evidence_id=binding.evidence_id,
                )
            item = evidence.get(binding.evidence_id)
            if item is None:
                issues.add(
                    "ORPHAN_EDGE_EVIDENCE",
                    (
                        f"Edge {edge.edge_id} references missing evidence "
                        f"{binding.evidence_id}."
                    ),
                    claim_id=edge.claim_id,
                    evidence_id=binding.evidence_id,
                )
            if not binding.evidence_span_ids:
                issues.add(
                    "MISSING_EVIDENCE_LOCALIZATION",
                    f"Binding for {binding.evidence_id} has no evidence span.",
                    claim_id=edge.claim_id,
                    evidence_id=binding.evidence_id,
                )
            elif item is not None:
                unknown = set(binding.evidence_span_ids) - set(item.source_span_ids)
                if unknown:
                    issues.add(
                        "EVIDENCE_LOCALIZATION_MISMATCH",
                        (
                            f"Binding for {binding.evidence_id} uses spans not "
                            "owned by the evidence."
                        ),
                        claim_id=edge.claim_id,
                        evidence_id=binding.evidence_id,
                    )
                if any(
                    span_id not in evidence_spans
                    for span_id in binding.evidence_span_ids
                ):
                    issues.add(
                        "ORPHAN_EVIDENCE_LOCALIZATION",
                        (
                            f"Binding for {binding.evidence_id} references "
                            "missing evidence spans."
                        ),
                        claim_id=edge.claim_id,
                        evidence_id=binding.evidence_id,
                    )
            for mention_id in binding.value_mention_ids:
                bound_occurrences[mention_id].append(
                    (edge.edge_id, edge.claim_id, binding.evidence_id)
                )

    total = len(mentions)
    if on_progress is not None:
        on_progress(0, total)
    for checked, mention in enumerate(mentions.values(), 1):
        missing = any(
            evidence_id not in evidence for evidence_id in mention.evidence_ids
        )
        if missing:
            issues.add(
                "ORPHAN_EVIDENCE_REFERENCE",
                f"Mention {mention.mention_id} references missing evidence.",
                claim_id=mention.claim_id,
                mention_id=mention.mention_id,
            )
        if mention.claim_id not in claims:
            issues.add(
                "ORPHAN_MENTION_CLAIM",
                f"Mention {mention.mention_id} references missing claim.",
                claim_id=mention.claim_id,
                mention_id=mention.mention_id,
            )
        edge = edges.get(mention.edge_id)
        expected = {
            (mention.edge_id, mention.claim_id, evidence_id)
            for evidence_id in mention.evidence_ids
        }
        actual = set(bound_occurrences.get(mention.mention_id, ()))
        if edge is None or edge.claim_id != mention.claim_id or expected != actual:
            issues.add(
                "MENTION_BINDING_MISMATCH",
                (
                    f"Mention {mention.mention_id} does not exactly match its "
                    "evidence edge."
                ),
                claim_id=mention.claim_id,
                mention_id=mention.mention_id,
            )
        if on_progress is not None:
            on_progress(checked, total)
    for mention_id, occurrences in bound_occurrences.items():
        if mention_id not in mentions:
            issues.add(
                "ORPHAN_BOUND_MENTION",
                f"Evidence edge references missing mention {mention_id}.",
                mention_id=mention_id,
            )
        if len(occurrences) != len(set(occurrences)):
            issues.add(
                "DUPLICATE_MENTION_BINDING",
                f"Mention {mention_id} is repeated in an evidence binding.",
                mention_id=mention_id,
            )


def _validate_citation_groups(
    *,
    groups,
    sentence_spans,
    answer_spans,
    terminal_citations,
    claims,
    edges,
    evidence,
    leaves,
    leaves_by_container,
    issues,
):
    ordinals = [group.ordinal for group in groups.values()]
    if sorted(ordinals) != list(range(len(ordinals))):
        issues.add(
            "CITATION_GROUP_ORDINAL_GAP",
            "Citation group ordinals must be unique and contiguous from zero.",
        )
    if set(groups) != set(terminal_citations):
        issues.add(
            "TERMINAL_CITATION_GROUP_MISMATCH",
            "Terminal citation nodes and citation groups must match exactly.",
        )

    for group in groups.values():
        span = sentence_spans.get(group.sentence_span_id)
        if span is None or span.citation_group_id != group.citation_group_id:
            issues.add(
                "ORPHAN_SENTENCE_SPAN",
                f"Citation group {group.citation_group_id} has no reciprocal span.",
            )
            continue
        terminal_leaf = leaves.get(terminal_citations.get(group.citation_group_id, ""))
        start_leaf = leaves.get(span.start.leaf_id)
        end_leaf = leaves.get(span.end.leaf_id)
        if start_leaf is None or end_leaf is None or terminal_leaf is None:
            issues.add(
                "ORPHAN_SENTENCE_ANCHOR",
                "Citation group "
                f"{group.citation_group_id} has a missing document anchor.",
            )
            continue
        if (
            start_leaf.container_id != span.start.container_id
            or end_leaf.container_id != span.end.container_id
            or start_leaf.container_id != end_leaf.container_id
            or terminal_leaf.container_id != end_leaf.container_id
        ):
            issues.add(
                "SENTENCE_CONTAINER_MISMATCH",
                "Citation group "
                f"{group.citation_group_id} crosses an inline container.",
            )
        if terminal_leaf.ordinal != end_leaf.ordinal + 1:
            issues.add(
                "TERMINAL_CITATION_POSITION",
                "A terminal citation must immediately follow its complete sentence.",
            )
        rendered = _render_span_quote(span, leaves, leaves_by_container)
        if rendered != span.quote:
            issues.add(
                "SENTENCE_QUOTE_MISMATCH",
                f"Sentence span {span.span_id} quote differs from the document.",
                span_id=span.span_id,
            )

        group_edges = [edges[edge_id] for edge_id in group.edge_ids if edge_id in edges]
        if len(group_edges) != len(group.edge_ids):
            issues.add(
                "ORPHAN_CITATION_GROUP_EDGE",
                f"Citation group {group.citation_group_id} references a missing edge.",
            )
        if {edge.claim_id for edge in group_edges} - set(group.claim_ids):
            issues.add(
                "CITATION_GROUP_EDGE_CLAIM_MISMATCH",
                "Citation group "
                f"{group.citation_group_id} contains another claim's edge.",
            )
        if any(claim_id not in claims for claim_id in group.claim_ids):
            issues.add(
                "ORPHAN_CITATION_GROUP_CLAIM",
                f"Citation group {group.citation_group_id} references a missing claim.",
            )
        bound_evidence = {
            binding.evidence_id for edge in group_edges for binding in edge.bindings
        }
        if any(evidence_id not in evidence for evidence_id in bound_evidence):
            issues.add(
                "ORPHAN_CITATION_GROUP_EVIDENCE",
                f"Citation group {group.citation_group_id} resolves missing evidence.",
            )

        sentence_start = (start_leaf.ordinal, span.start.utf8_offset)
        sentence_end = (end_leaf.ordinal, span.end.utf8_offset)
        for claim_id in group.claim_ids:
            claim = claims.get(claim_id)
            if claim is None:
                continue
            claim_span = answer_spans.get(claim.answer_span_id)
            if claim_span is None:
                continue
            claim_start_leaf = leaves.get(claim_span.start.leaf_id)
            claim_end_leaf = leaves.get(claim_span.end.leaf_id)
            if (
                claim_start_leaf is None
                or claim_end_leaf is None
                or claim_start_leaf.container_id != start_leaf.container_id
                or claim_end_leaf.container_id != start_leaf.container_id
                or (
                    claim_start_leaf.ordinal,
                    claim_span.start.utf8_offset,
                )
                < sentence_start
                or (
                    claim_end_leaf.ordinal,
                    claim_span.end.utf8_offset,
                )
                > sentence_end
            ):
                issues.add(
                    "CITATION_GROUP_CLAIM_OUTSIDE_SENTENCE",
                    f"Claim {claim_id} lies outside its citation sentence.",
                    claim_id=claim_id,
                )


def _render_span_quote(
    span, leaves: dict[str, _Leaf], leaves_by_container
) -> str | None:
    start = leaves.get(span.start.leaf_id)
    end = leaves.get(span.end.leaf_id)
    if start is None or end is None or start.container_id != end.container_id:
        return None
    start_offset = _decode_offset(start.visible_text, span.start.utf8_offset)
    end_offset = _decode_offset(end.visible_text, span.end.utf8_offset)
    if start_offset is None or end_offset is None or start.ordinal > end.ordinal:
        return None
    selected = _leaves_in_range(leaves_by_container, start, end)
    parts: list[str] = []
    for leaf in selected:
        left = start_offset if leaf.ordinal == start.ordinal else 0
        right = end_offset if leaf.ordinal == end.ordinal else len(leaf.visible_text)
        if left > right:
            return None
        parts.append(leaf.visible_text[left:right])
    return "".join(parts)


def _add_uncited_assessment_issue(assessment, issues):
    if "UNCITED_VERIFIABLE_CLAIM" in assessment.reason_codes:
        issues.add(
            "UNCITED_VERIFIABLE_CLAIM",
            "Verifiable claim has no authored evidence binding.",
            severity="warning",
            claim_id=assessment.claim_id,
        )


def _validate_assessments(attribution, claims, edges, issues):
    authoritative: defaultdict[str, int] = defaultdict(int)
    evidence_by_id = {item.evidence_id: item for item in attribution.evidence}
    for assessment in attribution.assessments:
        _add_uncited_assessment_issue(assessment, issues)
        if assessment.claim_id not in claims:
            issues.add(
                "ORPHAN_ASSESSMENT_CLAIM",
                f"Assessment {assessment.assessment_id} references missing claim.",
                claim_id=assessment.claim_id,
            )
        if any(edge_id not in edges for edge_id in assessment.edge_ids):
            issues.add(
                "ORPHAN_ASSESSMENT_EDGE",
                f"Assessment {assessment.assessment_id} references missing edges.",
                claim_id=assessment.claim_id,
            )
        owned_edges = [
            edges[edge_id]
            for edge_id in assessment.edge_ids
            if edge_id in edges and edges[edge_id].claim_id == assessment.claim_id
        ]
        if len(owned_edges) != len(assessment.edge_ids):
            issues.add(
                "ASSESSMENT_EDGE_CLAIM_MISMATCH",
                f"Assessment {assessment.assessment_id} includes another claim's edge.",
                claim_id=assessment.claim_id,
            )
        has_formula_backed_support = any(
            edge.relation == "supports"
            and (
                edge.support_mode == "derived"
                or (
                    edge.support_mode == "joint"
                    and any(
                        evidence_by_id.get(binding.evidence_id) is not None
                        and evidence_by_id[binding.evidence_id].kind == "calculation"
                        for binding in edge.bindings
                    )
                )
            )
            for edge in owned_edges
        )
        if assessment.status == "verified_derived" and not has_formula_backed_support:
            issues.add(
                "ASSESSMENT_STATUS_MISMATCH",
                f"Assessment {assessment.assessment_id} has no derived support edge.",
                claim_id=assessment.claim_id,
            )
        if assessment.status == "verified_direct" and not any(
            edge.relation == "supports" and edge.support_mode in {"direct", "joint"}
            for edge in owned_edges
        ):
            issues.add(
                "ASSESSMENT_STATUS_MISMATCH",
                f"Assessment {assessment.assessment_id} has no direct support edge.",
                claim_id=assessment.claim_id,
            )
        if assessment.status == "user_supplied" and not any(
            edge.relation == "supports"
            and edge.bindings
            and all(
                evidence_by_id.get(binding.evidence_id) is not None
                and evidence_by_id[binding.evidence_id].source == "user"
                for binding in edge.bindings
            )
            for edge in owned_edges
        ):
            issues.add(
                "ASSESSMENT_STATUS_MISMATCH",
                f"Assessment {assessment.assessment_id} has no user evidence edge.",
                claim_id=assessment.claim_id,
            )
        if assessment.status == "contradicted" and not any(
            edge.relation == "contradicts" for edge in owned_edges
        ):
            issues.add(
                "ASSESSMENT_STATUS_MISMATCH",
                f"Assessment {assessment.assessment_id} has no contradiction edge.",
                claim_id=assessment.claim_id,
            )
        if assessment.status == "unsupported" and any(
            edge.relation == "supports" for edge in owned_edges
        ):
            issues.add(
                "ASSESSMENT_STATUS_MISMATCH",
                (
                    f"Unsupported assessment {assessment.assessment_id} has a "
                    "support edge."
                ),
                claim_id=assessment.claim_id,
            )
        claim = claims.get(assessment.claim_id)
        if (
            assessment.status == "interpretive"
            and claim is not None
            and claim.verifiability not in {"interpretive", "normative"}
        ):
            issues.add(
                "ASSESSMENT_STATUS_MISMATCH",
                (
                    f"Assessment {assessment.assessment_id} mislabels a "
                    "non-interpretive claim."
                ),
                claim_id=assessment.claim_id,
            )
        if assessment.authoritative:
            authoritative[assessment.claim_id] += 1
    for claim in claims.values():
        count = authoritative[claim.claim_id]
        if claim.verifiability == "verifiable" and count != 1:
            issues.add(
                "AUTHORITATIVE_ASSESSMENT_CARDINALITY",
                (
                    f"Verifiable claim {claim.claim_id} requires exactly one "
                    "authoritative assessment."
                ),
                claim_id=claim.claim_id,
            )


def _validate_sources(evidence, evidence_spans, sources, issues):
    for span in evidence_spans.values():
        source = sources.get(span.source_id)
        if source is None:
            issues.add(
                "ORPHAN_EVIDENCE_SOURCE",
                f"Evidence span {span.span_id} references missing source.",
                span_id=span.span_id,
            )
        elif source.source_revision != span.source_revision:
            issues.add(
                "SOURCE_REVISION_MISMATCH",
                f"Evidence span {span.span_id} and source revisions differ.",
                span_id=span.span_id,
            )
    for item in evidence.values():
        if len(item.source_span_ids) != len(set(item.source_span_ids)):
            issues.add(
                "DUPLICATE_SOURCE_SPAN",
                f"Evidence {item.evidence_id} repeats a source span.",
                evidence_id=item.evidence_id,
            )
        if not item.source_span_ids:
            issues.add(
                "MISSING_SOURCE_SPAN",
                f"Evidence {item.evidence_id} has no source span.",
                evidence_id=item.evidence_id,
            )
        for span_id in item.source_span_ids:
            span = evidence_spans.get(span_id)
            if span is None:
                issues.add(
                    "ORPHAN_SOURCE_SPAN",
                    (
                        f"Evidence {item.evidence_id} references missing source "
                        f"span {span_id}."
                    ),
                    evidence_id=item.evidence_id,
                    span_id=span_id,
                )
                continue
            if span.source_revision != item.source_revision:
                issues.add(
                    "SOURCE_REVISION_MISMATCH",
                    f"Evidence {item.evidence_id} and span {span_id} revisions differ.",
                    evidence_id=item.evidence_id,
                    span_id=span_id,
                )
            source = sources.get(span.source_id)
            if source is not None and source.source_kind != item.source:
                issues.add(
                    "SOURCE_KIND_MISMATCH",
                    f"Evidence {item.evidence_id} and source kinds differ.",
                    evidence_id=item.evidence_id,
                    span_id=span_id,
                )
            if (
                getattr(span, "kind", None) == "structured"
                and span.locator != item.locator
            ):
                issues.add(
                    "SOURCE_LOCATOR_MISMATCH",
                    f"Evidence {item.evidence_id} and span {span_id} locators differ.",
                    evidence_id=item.evidence_id,
                    span_id=span_id,
                )


def _validate_quantities(items: Iterable[EvidenceItem], issues) -> None:
    for item in items:
        quantity = item.quantity
        if quantity is None:
            continue
        canonical_unit = _normalize_unit(quantity.canonical_unit)
        if quantity.dimension == "currency":
            expected = quantity.currency or ""
            if canonical_unit != expected:
                issues.add(
                    "QUANTITY_UNIT_MISMATCH",
                    f"Evidence {item.evidence_id} canonical unit and currency differ.",
                    evidence_id=item.evidence_id,
                )
        display = item.display_value
        named_count = quantity.dimension == "count" and canonical_unit.startswith("count:")
        if named_count:
            basis = canonical_unit.removeprefix("count:")
            suffix = f" {basis}" + (f"/{quantity.per_unit}" if quantity.per_unit else "")
            if not display.endswith(suffix):
                issues.add(
                    "QUANTITY_UNIT_MISMATCH",
                    "Displayed count has a different counting unit.",
                    evidence_id=item.evidence_id,
                )
            display = display.removesuffix(suffix)
        parsed = parse_visible_quantities(display)
        if len(parsed) != 1:
            issues.add(
                "QUANTITY_DISPLAY_NOT_CANONICAL",
                (
                    f"Evidence {item.evidence_id} display must contain exactly "
                    "one quantity."
                ),
                evidence_id=item.evidence_id,
            )
            continue
        visible = parsed[0]
        declared_presentation = next(
            (
                presentation
                for presentation in item.presentations
                if presentation.display_decimal == visible.decimal_value
                and presentation.canonical_unit == quantity.canonical_unit
            ),
            None,
        )
        if (
            visible.decimal_value != quantity.decimal_value
            and declared_presentation is None
        ):
            issues.add(
                "QUANTITY_VALUE_MISMATCH",
                (
                    f"Evidence {item.evidence_id} display value differs from its "
                    "exact Decimal identity without a declared deterministic "
                    "presentation transform."
                ),
                evidence_id=item.evidence_id,
            )
        visible_unit = _normalize_unit(visible.unit)
        expected_unit = (
            quantity.currency if quantity.dimension == "currency" else canonical_unit
        )
        # ``canonical_unit`` is semantic identity, not necessarily literal
        # display text. Count/share/ratio/scalar values are commonly rendered as
        # a bare slot and inflected by the surrounding sentence ("5 次",
        # "5 shares", "5x"). Reject a unit only when the display actually states
        # a conflicting one. Currency remains explicit because an omitted or
        # ambiguous currency changes the financial meaning of the value.
        unit_is_required = quantity.dimension == "currency"
        if (unit_is_required and visible_unit is None) or (
            visible_unit is not None and visible_unit != expected_unit
        ):
            issues.add(
                "QUANTITY_UNIT_MISMATCH",
                (
                    f"Evidence {item.evidence_id} display unit differs from its "
                    "canonical unit."
                ),
                evidence_id=item.evidence_id,
            )


def _claim_literal_texts(edges, evidence) -> dict[str, set[str]]:
    literals_by_claim: dict[str, set[str]] = defaultdict(set)
    for edge in edges:
        for binding in edge.bindings:
            item = evidence.get(binding.evidence_id)
            if (
                item is not None
                and item.literal is not None
                and item.literal.datatype == "string"
            ):
                literals_by_claim[edge.claim_id].add(item.literal.lexical_value)
    return literals_by_claim


def _claim_literal_ranges(
    leaves,
    answer_spans,
    leaves_by_container,
    literals_by_claim,
    *,
    entity_names_by_evidence=None,
    value_bindings=(),
):
    claim_by_leaf: dict[str, str] = {}
    literal_ranges_by_leaf: dict[str, list[tuple[int, int]]] = defaultdict(list)
    source_names = entity_names_by_evidence or {}
    entity_names = {name for names in source_names.values() for name in names}
    inline_nodes = {
        leaf.inline.mention_id: leaf.inline.node_id
        for leaf in leaves.values()
        if isinstance(leaf.inline, EvidenceValueInline)
    }
    values_by_node = {
        inline_nodes.get(node_id, node_id): binding.evidence_id
        for edge in value_bindings
        for binding in edge.bindings
        for node_id in binding.value_mention_ids
    }
    for span in answer_spans:
        start = leaves.get(span.start.leaf_id)
        end = leaves.get(span.end.leaf_id)
        if start is None or end is None or start.container_id != end.container_id:
            continue
        owned = _leaves_in_range(leaves_by_container, start, end)
        for leaf in owned:
            claim_by_leaf.setdefault(leaf.inline.node_id, span.claim_id)
        # Only authored text/link leaves are checked for bare quantities.
        # Native evidence cells already have exact value identities; searching
        # every source name for each such cell repeats irrelevant text work.
        if not any(isinstance(leaf.inline, TextInline | LinkInline) for leaf in owned):
            continue
        literal_texts = literals_by_claim.get(span.claim_id, ())
        if not literal_texts and not entity_names:
            continue
        left = _decode_offset(start.visible_text, span.start.utf8_offset)
        right = _decode_offset(end.visible_text, span.end.utf8_offset)
        if left is None or right is None:
            continue
        pieces = []
        offsets = []
        cursor = 0
        for leaf in owned:
            begin = left if leaf is start else 0
            finish = right if leaf is end else len(leaf.visible_text)
            piece = leaf.visible_text[begin:finish]
            offsets.append((leaf.inline.node_id, cursor, begin, len(piece)))
            pieces.append(piece)
            cursor += len(piece)
        text = "".join(pieces)
        # A source name can span an evidence-value leaf and adjacent text.
        # Match within this claim, then retain the existing leaf coordinates.
        protected_ranges = list(cited_literal_integer_spans(text, literal_texts))
        for name in sorted(entity_names):
            for begin, finish in source_entity_spans(text, (name,)):
                if all(
                    node_id not in values_by_node
                    or name in source_names.get(values_by_node[node_id], ())
                    for node_id, offset, _, length in offsets
                    if begin < offset + length and finish > offset
                ):
                    protected_ranges.append((begin, finish))
        for begin, finish in protected_ranges:
            for node_id, offset, leaf_start, length in offsets:
                if begin < offset + length and finish > offset:
                    literal_ranges_by_leaf[node_id].append(
                        (
                            leaf_start + max(begin - offset, 0),
                            leaf_start + min(finish - offset, length),
                        )
                    )
    return claim_by_leaf, literal_ranges_by_leaf


def _validate_authored_text(
    document,
    leaves,
    answer_spans,
    issues,
    *,
    leaves_by_container,
    edges,
    claims=(),
    evidence,
):
    heading_block_ids = frozenset(
        block.block_id
        for block in _walk_blocks(document.blocks)
        if isinstance(block, HeadingBlock)
    )
    claim_by_leaf, literal_ranges_by_leaf = _claim_literal_ranges(
        leaves,
        answer_spans.values(),
        leaves_by_container,
        _claim_literal_texts(edges, evidence),
        value_bindings=edges,
        entity_names_by_evidence={
            evidence_id: source_entity_names((item,))
            for evidence_id, item in evidence.items()
        },
    )
    web_numbers = {}
    web_trends = defaultdict(lambda: defaultdict(set))
    cited_passages = defaultdict(set)
    excerpt_quantities = {}
    web_claims = set()
    non_web_claims = set()
    for edge in edges:
        sources = [evidence[b.evidence_id] for b in edge.bindings if b.evidence_id in evidence]
        if sources and all(item.source == "web" for item in sources):
            web_claims.add(edge.claim_id)
            values = web_numbers.setdefault(edge.claim_id, set())
            for source in sources:
                if source.locator.endswith(("/snippet", "/content", ".content")):
                    cited_passages[edge.claim_id].add(source.display_value)
                    if source.evidence_id not in excerpt_quantities:
                        excerpt_quantities[source.evidence_id] = [
                            (q, quantity_trend(source.display_value, q))
                            for q in parse_visible_quantities(source.display_value)
                        ]
                    for q, trend in excerpt_quantities[source.evidence_id]:
                        values.add((q.decimal_value, q.unit))
                        if trend:
                            magnitude = q.decimal_value if trend.level else abs(q.decimal_value)
                            web_trends[edge.claim_id][(magnitude, q.unit)].add(trend)
        else:
            non_web_claims.add(edge.claim_id)
    web_claims -= non_web_claims
    for claim in claims:
        if claim.claim_id not in cited_passages or parse_visible_quantities(claim.claim_text):
            continue
        authored_trends = list(subject_directions(claim.claim_text))
        if not authored_trends:
            continue
        observed = defaultdict(set)
        for passage in cited_passages[claim.claim_id]:
            for subject, direction in subject_directions(passage):
                observed[subject].add(direction)
        for subject, direction in authored_trends:
            if observed.get(subject) == {-direction}:
                issues.add(
                    "WEB_DIRECTION_MISMATCH",
                    f"The cited excerpt reports the opposite direction for {subject!r}.",
                    severity="warning", claim_id=claim.claim_id,
                )
    source_literal_values = {
        node_id: item.display_value
        for edge in edges
        for binding in edge.bindings
        if (item := evidence.get(binding.evidence_id)) is not None
        and item.literal is not None
        for node_id in binding.value_mention_ids
    }
    # Headings contain structural ordinals and calendar labels. Parse their
    # complete inline text once so a formatting/claim split such as "4." +
    # " Overview" does not turn a layout ordinal into a financial quantity.
    heading_quantities = {}
    for container in leaves_by_container.values():
        if not container or container[0].block_id not in heading_block_ids:
            continue
        # Native value nodes already own their quantities. Keep offsets but
        # exclude those values from the scan of authored text around them.
        text = "".join(
            " " * len(leaf.visible_text)
            if isinstance(leaf.inline, EvidenceValueInline)
            else leaf.visible_text
            for leaf in container
        )
        quantities = parse_visible_quantities(text)
        offset = 0
        for leaf in container:
            right = offset + len(leaf.visible_text)
            heading_quantities[leaf.inline.node_id] = tuple(
                ParsedVisibleQuantity(
                    surface=q.surface,
                    decimal_value=q.decimal_value,
                    unit=q.unit,
                    start=max(0, q.start - offset),
                    end=min(right, q.end) - offset,
                    scale=q.scale,
                    granularity=q.granularity,
                )
                for q in quantities
                if q.start < right and q.end > offset
            )
            offset = right
    # Inline Markdown can put a predicate and its percentage in different leaves.
    trend_context = {}
    for container in leaves_by_container.values():
        if not any(claim_by_leaf.get(leaf.inline.node_id) in web_numbers for leaf in container):
            continue
        text = "".join(leaf.visible_text for leaf in container)
        offset = 0
        for leaf in container:
            trend_context[leaf.inline.node_id] = (text, offset)
            offset += len(leaf.visible_text)
    quantities_by_leaf = {}
    line_starts: dict[str, bool] = {}
    for leaf in sorted(
        leaves.values(), key=lambda item: (item.container_id, item.ordinal)
    ):
        inline = leaf.inline
        at_line_start = line_starts.get(leaf.container_id, True)
        if "\n" in leaf.visible_text:
            line_starts[leaf.container_id] = not leaf.visible_text.rsplit("\n", 1)[
                -1
            ].strip(" \t")
        elif leaf.visible_text.strip(" \t"):
            line_starts[leaf.container_id] = False
        if not isinstance(inline, TextInline | LinkInline):
            continue
        if source_literal_values.get(inline.node_id) == inline.text:
            continue
        if isinstance(inline, TextInline) and "code" not in inline.marks:
            for marker in UNBOUND_REFERENCE_RE.finditer(inline.text):
                issues.add(
                    "MALFORMED_ATTRIBUTION_MARKER",
                    f"Reference {marker.group()!r} is visible as text. Copy the "
                    "original answer_token or citation_marker from the source.",
                    severity="warning",
                    claim_id=claim_by_leaf.get(inline.node_id),
                )
        # The compiler has already established the canonical claim spans.
        # Layout labels outside those spans, and heading text owned by the
        # Markdown AST, are structural rather than unattributed claims.
        heading = leaf.block_id in heading_block_ids
        if inline.node_id not in claim_by_leaf and not heading:
            continue
        quantities = tuple(
            quantity
            for quantity in (
                heading_quantities[inline.node_id]
                if heading
                else parse_visible_quantities(
                    inline.text,
                    in_code="code" in inline.marks,
                    at_line_start=at_line_start,
                )
            )
            if not any(
                left <= quantity.start and quantity.end <= right
                for left, right in literal_ranges_by_leaf.get(inline.node_id, ())
            )
        )
        if quantities:
            quantities_by_leaf[inline.node_id] = quantities
        for quantity in quantities:
            claim_id = claim_by_leaf.get(inline.node_id)
            if claim_id in web_numbers:
                key = (quantity.decimal_value, quantity.unit)
                text, offset = trend_context[inline.node_id]
                authored = quantity_trend(text, replace(quantity, start=offset + quantity.start, end=offset + quantity.end))
                cited = set()
                if authored:
                    magnitude = quantity.decimal_value if authored.level else abs(quantity.decimal_value)
                    cited = web_trends[claim_id].get((magnitude, quantity.unit), set())
                    if conflicting_trend(authored, cited):
                        issues.add(
                            "WEB_DIRECTION_MISMATCH",
                            f"The direction reported for {quantity.surface!r} contradicts the cited excerpt.",
                            severity="warning", claim_id=claim_id,
                        )
                        continue
                if authored and key in web_numbers[claim_id] and not any(t.level == authored.level for t in cited):
                    issues.add(
                        "UNSUPPORTED_WEB_DIRECTION",
                        f"The cited excerpt does not establish the reported movement for {quantity.surface!r}.",
                        severity="warning", claim_id=claim_id,
                    )
                    continue
                if key in web_numbers[claim_id] or (authored and any(
                    trend.direction == authored.direction and trend.level == authored.level for trend in cited
                )):
                    continue
                if claim_id in web_claims:
                    issues.add(
                        "UNSUPPORTED_WEB_QUANTITY",
                        f"The cited web excerpts do not contain {quantity.surface!r} with its unit.",
                        severity="warning", claim_id=claim_id,
                    )
                    continue
            issues.add(
                "BARE_QUANTITY",
                (
                    f"Visible quantity {quantity.surface!r} is not owned by "
                    "an evidence_value node."
                ),
                severity="warning",
                claim_id=claim_by_leaf.get(inline.node_id),
            )
    return quantities_by_leaf


def _distinct_value(item):
    from datetime import datetime

    from vestry.attribution.formula_semantics import quantity_signature
    from vestry.canonical_json import canonical_json_bytes

    if item.quantity is not None:
        return quantity_signature(item.quantity)[:-1], item.quantity.decimal_value
    if item.literal is not None:
        value = item.literal.lexical_value
        if item.literal.datatype == "datetime":
            value = datetime.fromisoformat(value)
        return item.literal.datatype, value
    if item.structured is not None:
        return "structured", canonical_json_bytes(item.structured)
    return "display", item.display_value


def _verify_text_similarity(formula, output, source, invocations):
    from vestry.vql.text_match import TextFeatures, text_similarity

    value = source.literal
    if value is None or value.datatype not in {"string", "identifier", "null"}:
        raise ValueError("text_similarity requires text or an observed null")
    if value.datatype == "null":
        return output.literal is not None and output.literal.datatype == "null"
    features = invocations.setdefault(("text_similarity", "features"), {})
    for text in (formula.query, value.lexical_value):
        if text not in features:
            features[text] = TextFeatures.from_text(text)
    key = ("text_similarity", formula.query, value.lexical_value)
    if key not in invocations:
        score = text_similarity(
            features[formula.query], features[value.lexical_value]
        ).score
        invocations[key] = Decimal(str(score))
    quantity = output.quantity
    return quantity is not None and (
        quantity.dimension == "ratio"
        and quantity.canonical_unit == "ratio"
        and quantity.currency is None
        and quantity.per_unit is None
        and quantity.decimal_value == invocations[key]
    )


def _verify_distinct_value(output, inputs):
    from vestry.attribution.semantic_context import (
        combined_period_state,
        distinct_measure,
    )

    if output.quantity is not None and output.quantity.measure != distinct_measure(
        item.quantity.measure for item in inputs if item.quantity is not None
    ):
        return False
    expected = _distinct_value(output)
    return all(_distinct_value(item) == expected for item in inputs) and (
        output.metadata.get("period_is_partial") is combined_period_state(inputs)
    )


def _validate_formulas(*, formulas, evidence, edges, issues):
    outputs: dict[str, FormulaRecord] = {}
    invocations = {}
    for formula in formulas:
        previous = outputs.get(formula.output_evidence_id)
        if previous is not None:
            issues.add(
                "MULTIPLE_FORMULAS_FOR_OUTPUT",
                f"Evidence {formula.output_evidence_id} has multiple formulas.",
                evidence_id=formula.output_evidence_id,
            )
        outputs.setdefault(formula.output_evidence_id, formula)
        output = evidence.get(formula.output_evidence_id)
        inputs = [evidence.get(item) for item in formula.input_evidence_ids]
        if output is None:
            issues.add(
                "FORMULA_MISSING_OUTPUT",
                f"Formula {formula.formula_id} has no output evidence.",
                evidence_id=formula.output_evidence_id,
            )
            continue
        if output.kind != "calculation":
            issues.add(
                "FORMULA_OUTPUT_KIND_MISMATCH",
                f"Formula {formula.formula_id} output is not calculation evidence.",
                evidence_id=formula.output_evidence_id,
            )
        if any(item is None for item in inputs):
            issues.add(
                "FORMULA_MISSING_INPUT",
                f"Formula {formula.formula_id} has missing input evidence.",
                evidence_id=formula.output_evidence_id,
            )
            continue
        if formula.kind in {
            "date_bucket",
            "text_similarity",
            "literal_extremum",
            "distinct_value",
            "domain_function",
            "period_equivalent",
        }:
            from vestry.attribution.domain_functions import verify_domain_function
            from vestry.attribution.formula_semantics import verify_period_equivalent
            from vestry.attribution.literal_aggregates import verify_literal_extremum
            from vestry.attribution.temporal import verify_date_bucket

            try:
                matches = (
                    verify_date_bucket(formula, output, inputs[0])
                    if formula.kind == "date_bucket"
                    else _verify_text_similarity(
                        formula, output, inputs[0], invocations
                    )
                    if formula.kind == "text_similarity"
                    else verify_period_equivalent(formula, output, inputs[0])
                    if formula.kind == "period_equivalent"
                    else _verify_distinct_value(output, inputs)
                    if formula.kind == "distinct_value"
                    else verify_domain_function(formula, output, inputs, invocations)
                    if formula.kind == "domain_function"
                    else verify_literal_extremum(formula, output, inputs)
                )
            except (ValueError, KeyError, TypeError) as exc:
                issues.add(
                    "FORMULA_EVALUATION_ERROR",
                    str(exc),
                    evidence_id=formula.output_evidence_id,
                )
            else:
                if not matches:
                    issues.add(
                        "FORMULA_RESULT_MISMATCH",
                        "Calculation differs from its declared inputs and operation.",
                        evidence_id=formula.output_evidence_id,
                    )
            continue
        output_is_null = (
            output.literal is not None and output.literal.datatype == "null"
        )
        if output.quantity is None and not output_is_null:
            issues.add(
                "FORMULA_NON_NUMERIC_EVIDENCE",
                (f"Formula {formula.formula_id} requires a canonical output quantity."),
                evidence_id=formula.output_evidence_id,
            )
            continue
        quantities = [item.quantity for item in inputs if item is not None]
        if any(item is None for item in quantities):
            issues.add(
                "FORMULA_NON_NUMERIC_EVIDENCE",
                (
                    f"Formula {formula.formula_id} requires canonical quantities "
                    "for every Decimal input."
                ),
                evidence_id=formula.output_evidence_id,
            )
            continue
        if formula.evaluator_version != "decimal-expression-v1":
            issues.add(
                "UNSUPPORTED_FORMULA_EVALUATOR",
                f"Formula {formula.formula_id} uses an unsupported evaluator.",
                evidence_id=formula.output_evidence_id,
            )
            continue
        try:
            result, used, _ = evaluate_decimal_expression(
                formula.expression,
                tuple(item.decimal_value for item in quantities if item is not None),
                precision=formula.precision,
                rounding_mode=formula.rounding_mode,
            )
        except (ValueError, DecimalException) as exc:
            issues.add(
                "FORMULA_EVALUATION_ERROR",
                f"Formula {formula.formula_id} failed deterministic evaluation: {exc}.",
                evidence_id=formula.output_evidence_id,
            )
            continue
        expected_inputs = set(range(len(formula.input_evidence_ids)))
        if used != expected_inputs:
            issues.add(
                "FORMULA_UNUSED_INPUT",
                (
                    f"Formula {formula.formula_id} expression does not use every "
                    "declared input exactly by position."
                ),
                evidence_id=formula.output_evidence_id,
            )
        if result is None or output_is_null:
            if result is not None or not output_is_null:
                issues.add(
                    "FORMULA_RESULT_MISMATCH",
                    "Calculation's finite or undefined state differs from its inputs.",
                    evidence_id=formula.output_evidence_id,
                )
            # The expression and finite operand identities still determine its
            # output type even when the equation has no finite real solution.
            try:
                output_type = (
                    output.metadata["quantity_type"] if output_is_null else None
                )
                infer_formula_quantity_signature(
                    formula.expression,
                    tuple(quantity_signature(item.quantity) for item in inputs),
                    output_signature=(
                        *declared_quantity_signature(
                            unit=output_type["unit"],
                            currency=output_type.get("currency"),
                            per_unit=output_type.get("per_unit"),
                        )[:4],
                        output_type.get("measure"),
                    )
                    if output_is_null
                    else quantity_signature(output.quantity),
                )
            except (KeyError, ValueError) as exc:
                issues.add(
                    "FORMULA_QUANTITY_IDENTITY_MISMATCH",
                    f"Formula {formula.formula_id} mixes quantity identities: {exc}.",
                    evidence_id=formula.output_evidence_id,
                )
            continue
        # Re-evaluate at full Decimal precision and compare at the canonical
        # output's declared precision. Visible rounding is validated separately
        # as a presentation transform and never replaces this formula identity.
        output_value = output.quantity.decimal_value
        exponent = output_value.as_tuple().exponent
        rounding = getattr(decimal, formula.rounding_mode, decimal.ROUND_HALF_EVEN)
        try:
            quantum = Decimal(1).scaleb(exponent)
            canonical_result = result.quantize(quantum, rounding=rounding)
        except DecimalException:
            canonical_result = result
        if canonical_result != output_value:
            issues.add(
                "FORMULA_RESULT_MISMATCH",
                (
                    f"Formula {formula.formula_id} result differs from its "
                    "canonical rounded output quantity."
                ),
                evidence_id=formula.output_evidence_id,
            )
        input_signatures = tuple(quantity_signature(item.quantity) for item in inputs)
        output_signature = quantity_signature(output.quantity)
        try:
            infer_formula_quantity_signature(
                formula.expression,
                input_signatures,
                output_signature=output_signature,
            )
        except ValueError as exc:
            issues.add(
                "FORMULA_QUANTITY_IDENTITY_MISMATCH",
                f"Formula {formula.formula_id} mixes quantity identities: {exc}.",
                evidence_id=formula.output_evidence_id,
            )

    _detect_formula_cycles(outputs, issues)
    uncertain = {
        item.evidence_id
        for item in evidence.values()
        if item.kind == "observation"
        and item.quantity is not None
        and item.quantity.semantic_role != "formula_constant"
    } | {
        issue.evidence_id
        for issue in issues.issues
        if issue.evidence_id and issue.claim_id is None
    }
    # A new arithmetic step preserves the quality of its source dependencies.
    # Claim-local authoring errors do not invalidate the source quantity itself.
    # This also covers historical receipts without adding another status schema.
    pending = list(formulas)
    while pending:
        remaining = []
        for formula in pending:
            if formula.output_evidence_id in uncertain:
                continue
            if any(key in uncertain for key in formula.input_evidence_ids):
                uncertain.add(formula.output_evidence_id)
                issues.add(
                    "OPAQUE_DERIVATION",
                    "A calculation input has unresolved evidence quality.",
                    evidence_id=formula.output_evidence_id,
                )
            else:
                remaining.append(formula)
        if len(remaining) == len(pending):
            break
        pending = remaining
    for item in evidence.values():
        if item.kind == "calculation" and item.evidence_id not in outputs:
            issues.add(
                "CALCULATION_MISSING_FORMULA",
                f"Calculation evidence {item.evidence_id} has no formula record.",
                evidence_id=item.evidence_id,
            )
    formula_ids = {formula.formula_id for formula in formulas}
    for edge in edges.values():
        if edge.support_mode != "derived":
            continue
        if edge.formula_id not in formula_ids:
            issues.add(
                "DERIVED_EDGE_MISSING_FORMULA",
                f"Derived edge {edge.edge_id} has no formula record.",
                claim_id=edge.claim_id,
            )
            continue
        formula = next(item for item in formulas if item.formula_id == edge.formula_id)
        if formula.output_evidence_id not in {
            binding.evidence_id for binding in edge.bindings
        }:
            issues.add(
                "DERIVED_EDGE_OUTPUT_MISMATCH",
                f"Derived edge {edge.edge_id} does not bind its formula output.",
                claim_id=edge.claim_id,
                evidence_id=formula.output_evidence_id,
            )


def _detect_formula_cycles(outputs: dict[str, FormulaRecord], issues) -> None:
    from graphlib import CycleError, TopologicalSorter

    graph = {
        key: tuple(i for i in formula.input_evidence_ids if i in outputs)
        for key, formula in outputs.items()
    }
    try:
        TopologicalSorter(graph).prepare()
    except CycleError as exc:
        cycle = exc.args[1]
        issues.add(
            "FORMULA_CYCLE",
            "Formula dependency graph contains a cycle: " + " -> ".join(cycle) + ".",
            evidence_id=cycle[0],
        )


__all__ = [
    "AttributionValidationReport",
    "binding_target_analysis",
    "binding_target_issues",
    "literal_integer_ranges",
    "validate_attribution",
]
