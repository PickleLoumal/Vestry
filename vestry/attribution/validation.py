"""Deterministic, fail-closed validation for attributed answers.

This module validates identities and graph closure.  It deliberately does not
guess provenance from numeric proximity: visible quantities are either owned by
an ``evidence_value`` node or reported as leaks.
"""

from __future__ import annotations

import ast
import decimal
import hashlib
import json
import re
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from decimal import Decimal, DecimalException, localcontext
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
)
from vestry.attribution.quantity_parser import (
    ParsedVisibleQuantity,
    parse_visible_quantities,
)
from vestry.attribution.quantity_parser import (
    normalize_visible_unit as _normalize_unit,
)

_VARIABLE_RE = re.compile(r"^x(?P<ordinal>[0-9]+)$")
_HEADING_ORDINAL_RE = re.compile(r"^\s*\d+\s*[.)、]")
_HEADING_CJK_DATE_RE = re.compile(
    r"(?<!\d)(?:(?:19|20)\d{2}\s*年\s*)?"
    r"(?:1[0-2]|0?[1-9])\s*月"
    r"(?:\s*(?:3[01]|[12]\d|0?[1-9])\s*日)?(?!\d)"
)
_HEADING_CJK_YEAR_RE = re.compile(r"(?<!\d)(?:19|20)\d{2}\s*年(?!\d)")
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
) -> AttributionValidationReport:
    """Validate an attributed answer without fuzzy matching or LLM calls."""

    issues = _IssueCollector(attribution.issues)
    _validate_payload_hashes(document, attribution, issues)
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

    leaves, mentions, terminal_citations = _document_index(document, evidence, issues)
    _validate_claim_span_closure(
        claims=claims,
        answer_spans=answer_spans,
        leaves=leaves,
        issues=issues,
    )
    _validate_mention_edge_closure(
        mentions=mentions,
        evidence=evidence,
        evidence_spans=evidence_spans,
        claims=claims,
        edges=edges,
        issues=issues,
    )
    _validate_citation_groups(
        document=document,
        groups=citation_groups,
        sentence_spans=sentence_spans,
        answer_spans=answer_spans,
        terminal_citations=terminal_citations,
        claims=claims,
        edges=edges,
        evidence=evidence,
        leaves=leaves,
        issues=issues,
    )
    _validate_assessments(attribution, claims, edges, issues)
    _validate_sources(evidence, evidence_spans, sources, issues)
    _validate_quantities(evidence.values(), issues)
    _validate_bare_quantities(document, leaves, answer_spans, issues)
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


def _unique_index(items, attribute, code, issues):
    result = {}
    for item in items:
        identity = getattr(item, attribute)
        if identity in result:
            issues.add(code, f"Duplicate {attribute}: {identity}.")
            continue
        result[identity] = item
    return result


def _canonical_hash(payload: object) -> str:
    return hashlib.sha256(
        json.dumps(
            payload,
            ensure_ascii=False,
            separators=(",", ":"),
            sort_keys=True,
        ).encode("utf-8")
    ).hexdigest()


def _validate_payload_hashes(document, attribution, issues) -> None:
    document_payload = document.model_dump(mode="json", exclude={"digest"})
    if document.digest != _canonical_hash(document_payload):
        issues.add(
            "DOCUMENT_DIGEST_MISMATCH",
            "Document digest does not match its canonical payload.",
        )
    graph_payload = attribution.model_dump(mode="json", exclude={"graph_hash"})
    if attribution.graph_hash != _canonical_hash(graph_payload):
        issues.add(
            "ATTRIBUTION_HASH_MISMATCH",
            "Attribution graph hash does not match its canonical payload.",
        )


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
        return item.display_value if item is not None else ""
    if isinstance(inline, SoftBreakInline | HardBreakInline):
        return "\n"
    return ""


def _document_index(document, evidence, issues):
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
                if not isinstance(inline, EvidenceValueInline):
                    continue
                mention = _Mention(
                    mention_id=inline.mention_id,
                    evidence_ids=frozenset((inline.evidence_id,)),
                    claim_id=inline.claim_id,
                    edge_id=inline.edge_id,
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


def _validate_claim_span_closure(*, claims, answer_spans, leaves, issues):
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
        elif span.quote != claim.claim_text:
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
        _validate_answer_span(span, leaves, issues)
    _validate_non_overlapping_spans(answer_spans.values(), leaves, issues)


def _validate_answer_span(span: AnswerSpan, leaves: dict[str, _Leaf], issues) -> None:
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
    block_leaves = sorted(
        (
            leaf
            for leaf in leaves.values()
            if leaf.container_id == start.container_id
            and start.ordinal <= leaf.ordinal <= end.ordinal
        ),
        key=lambda leaf: leaf.ordinal,
    )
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
    *, mentions, evidence, evidence_spans, claims, edges, issues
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
                if set(binding.evidence_span_ids) - set(evidence_spans):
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

    for mention in mentions.values():
        missing = mention.evidence_ids - set(evidence)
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
    document,
    groups,
    sentence_spans,
    answer_spans,
    terminal_citations,
    claims,
    edges,
    evidence,
    leaves,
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

    blocks = {block.block_id: block for block in _walk_blocks(document.blocks)}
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
        block = blocks.get(terminal_leaf.block_id)
        if isinstance(block, HeadingBlock | TableBlock):
            issues.add(
                "TERMINAL_CITATION_CONTEXT",
                "Headings and table cells cannot contain terminal citations.",
            )

        rendered = _render_span_quote(span, leaves)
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
        if set(group.claim_ids) - set(claims):
            issues.add(
                "ORPHAN_CITATION_GROUP_CLAIM",
                f"Citation group {group.citation_group_id} references a missing claim.",
            )
        bound_evidence = {
            binding.evidence_id for edge in group_edges for binding in edge.bindings
        }
        if bound_evidence - set(evidence):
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


def _render_span_quote(span, leaves: dict[str, _Leaf]) -> str | None:
    start = leaves.get(span.start.leaf_id)
    end = leaves.get(span.end.leaf_id)
    if start is None or end is None or start.container_id != end.container_id:
        return None
    start_offset = _decode_offset(start.visible_text, span.start.utf8_offset)
    end_offset = _decode_offset(end.visible_text, span.end.utf8_offset)
    if start_offset is None or end_offset is None or start.ordinal > end.ordinal:
        return None
    selected = sorted(
        (
            leaf
            for leaf in leaves.values()
            if leaf.container_id == start.container_id
            and start.ordinal <= leaf.ordinal <= end.ordinal
        ),
        key=lambda leaf: leaf.ordinal,
    )
    parts: list[str] = []
    for leaf in selected:
        left = start_offset if leaf.ordinal == start.ordinal else 0
        right = end_offset if leaf.ordinal == end.ordinal else len(leaf.visible_text)
        if left > right:
            return None
        parts.append(leaf.visible_text[left:right])
    return "".join(parts)


def _validate_assessments(attribution, claims, edges, issues):
    authoritative: defaultdict[str, int] = defaultdict(int)
    evidence_by_id = {item.evidence_id: item for item in attribution.evidence}
    for assessment in attribution.assessments:
        if assessment.claim_id not in claims:
            issues.add(
                "ORPHAN_ASSESSMENT_CLAIM",
                f"Assessment {assessment.assessment_id} references missing claim.",
                claim_id=assessment.claim_id,
            )
        if set(assessment.edge_ids) - set(edges):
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
            if getattr(span, "kind", None) == "structured":
                value_payload = (
                    item.quantity.model_dump(mode="json")
                    if item.quantity is not None
                    else item.display_value
                )
                if span.value_hash != _canonical_hash(value_payload):
                    issues.add(
                        "SOURCE_VALUE_HASH_MISMATCH",
                        (
                            f"Evidence {item.evidence_id} and structured span "
                            "values differ."
                        ),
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
        parsed = parse_visible_quantities(item.display_value)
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
        if visible.decimal_value != quantity.decimal_value:
            issues.add(
                "QUANTITY_VALUE_MISMATCH",
                (
                    f"Evidence {item.evidence_id} display value differs from its "
                    "exact Decimal identity."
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


def _validate_bare_quantities(
    document,
    leaves,
    answer_spans,
    issues,
):
    heading_block_ids = {
        block.block_id
        for block in _walk_blocks(document.blocks)
        if isinstance(block, HeadingBlock)
    }
    claim_by_leaf: dict[str, str] = {}
    for span in answer_spans.values():
        start = leaves.get(span.start.leaf_id)
        end = leaves.get(span.end.leaf_id)
        if start is None or end is None or start.container_id != end.container_id:
            continue
        for leaf in leaves.values():
            if (
                leaf.container_id == start.container_id
                and start.ordinal <= leaf.ordinal <= end.ordinal
            ):
                claim_by_leaf.setdefault(leaf.inline.node_id, span.claim_id)
    for leaf in sorted(
        leaves.values(), key=lambda item: (item.container_id, item.ordinal)
    ):
        inline = leaf.inline
        if not isinstance(inline, TextInline | LinkInline) or "code" in inline.marks:
            continue
        for quantity in parse_visible_quantities(inline.text):
            if leaf.block_id in heading_block_ids and _is_heading_structure_quantity(
                inline.text,
                quantity,
            ):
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


def _is_heading_structure_quantity(
    text: str,
    quantity: ParsedVisibleQuantity,
) -> bool:
    """Ignore only ordinals and calendar labels in otherwise factual headings."""

    structural_spans = (
        *(match.span() for match in _HEADING_ORDINAL_RE.finditer(text)),
        *(match.span() for match in _HEADING_CJK_DATE_RE.finditer(text)),
        *(match.span() for match in _HEADING_CJK_YEAR_RE.finditer(text)),
    )
    return any(
        quantity.start < end and quantity.end > start
        for start, end in structural_spans
    )


def _validate_formulas(*, formulas, evidence, edges, issues):
    outputs: dict[str, FormulaRecord] = {}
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
        if len(set(formula.input_evidence_ids)) != len(formula.input_evidence_ids):
            issues.add(
                "FORMULA_DUPLICATE_INPUT",
                f"Formula {formula.formula_id} repeats an input evidence ID.",
                evidence_id=formula.output_evidence_id,
            )
        if any(item is None for item in inputs):
            issues.add(
                "FORMULA_MISSING_INPUT",
                f"Formula {formula.formula_id} has missing input evidence.",
                evidence_id=formula.output_evidence_id,
            )
            continue
        quantities = [item.quantity for item in inputs if item is not None]
        if output.quantity is None or any(item is None for item in quantities):
            issues.add(
                "FORMULA_NON_NUMERIC_EVIDENCE",
                (
                    f"Formula {formula.formula_id} requires canonical quantities "
                    "for every node."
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
            result, used, has_additive_operation = _evaluate_formula(
                formula,
                tuple(item.decimal_value for item in quantities if item is not None),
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
        # Tool evidence deliberately pins the canonical quantity to the
        # precision rendered to the user. Re-evaluate at full Decimal precision,
        # then quantize once with the formula's declared rounding mode before
        # comparing exact identities. A wrong rounded value still fails closed.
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
        if has_additive_operation:
            input_signatures = tuple(
                _quantity_signature(item) for item in inputs if item is not None
            )
            output_signature = _quantity_signature(output)
            try:
                inferred_signature = _infer_formula_quantity_signature(
                    formula,
                    input_signatures,
                )
            except ValueError as exc:
                issues.add(
                    "FORMULA_QUANTITY_IDENTITY_MISMATCH",
                    f"Formula {formula.formula_id} mixes quantity identities: {exc}.",
                    evidence_id=formula.output_evidence_id,
                )
            else:
                if not _quantity_signatures_compatible(
                    inferred_signature,
                    output_signature,
                ):
                    issues.add(
                        "FORMULA_QUANTITY_IDENTITY_MISMATCH",
                        (
                            f"Formula {formula.formula_id} output quantity identity "
                            "does not match its dimensionally inferred result."
                        ),
                        evidence_id=formula.output_evidence_id,
                    )

    _detect_formula_cycles(outputs, issues)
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


def _quantity_signature(item: EvidenceItem):
    quantity = item.quantity
    if quantity is None:
        return None
    return (
        quantity.dimension,
        _normalize_unit(quantity.canonical_unit),
        quantity.currency,
        quantity.per_unit,
        quantity.measure,
    )


_SCALAR_QUANTITY_SIGNATURE = ("scalar", "1", None, None, None)
_DIMENSIONLESS_QUANTITY_DIMENSIONS = frozenset(
    {"scalar", "percentage", "ratio", "rate"}
)


def _quantity_signatures_compatible(left, right) -> bool:
    if left == right:
        return True
    if left is None or right is None:
        return False
    return (
        left[0] in _DIMENSIONLESS_QUANTITY_DIMENSIONS
        and right[0] in _DIMENSIONLESS_QUANTITY_DIMENSIONS
    )


def _infer_formula_quantity_signature(
    formula: FormulaRecord,
    input_signatures: tuple[tuple[object, ...] | None, ...],
):
    """Infer expression dimensions while validating identities at each node.

    Add/subtract require identical quantity identities at the operation itself.
    Multiplication and division then propagate or cancel dimensionless values.
    This permits valid growth formulas such as ``(currency - currency) /
    currency * 100`` without allowing a raw currency difference to masquerade
    as a percentage.
    """

    try:
        tree = ast.parse(formula.expression, mode="eval")
    except SyntaxError as exc:
        raise ValueError("invalid expression syntax") from exc

    def visit(node: ast.AST):
        if isinstance(node, ast.Expression):
            return visit(node.body)
        if isinstance(node, ast.Name):
            match = _VARIABLE_RE.fullmatch(node.id)
            if match is None:
                raise ValueError(f"unknown variable {node.id}")
            ordinal = int(match.group("ordinal"))
            if ordinal >= len(input_signatures):
                raise ValueError(f"input x{ordinal} is not declared")
            signature = input_signatures[ordinal]
            if signature is None:
                raise ValueError(f"input x{ordinal} has no canonical quantity")
            return signature
        if isinstance(node, ast.Constant) and type(node.value) in {int, float}:
            return _SCALAR_QUANTITY_SIGNATURE
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
            return visit(node.operand)
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "round"
            and len(node.args) == 2
            and not node.keywords
        ):
            return visit(node.args[0])
        if isinstance(node, ast.BinOp):
            left = visit(node.left)
            right = visit(node.right)
            if isinstance(node.op, (ast.Add, ast.Sub)):
                if left != right:
                    raise ValueError("additive operands have different identities")
                return left
            if isinstance(node.op, ast.Mult):
                left_dimensionless = (
                    left[0] in _DIMENSIONLESS_QUANTITY_DIMENSIONS
                )
                right_dimensionless = (
                    right[0] in _DIMENSIONLESS_QUANTITY_DIMENSIONS
                )
                if left_dimensionless and right_dimensionless:
                    return _SCALAR_QUANTITY_SIGNATURE
                if left_dimensionless:
                    return right
                if right_dimensionless:
                    return left
                raise ValueError("multiplication requires a dimensionless operand")
            if isinstance(node.op, ast.Div):
                left_dimensionless = (
                    left[0] in _DIMENSIONLESS_QUANTITY_DIMENSIONS
                )
                right_dimensionless = (
                    right[0] in _DIMENSIONLESS_QUANTITY_DIMENSIONS
                )
                if left == right or (left_dimensionless and right_dimensionless):
                    return _SCALAR_QUANTITY_SIGNATURE
                if right_dimensionless:
                    return left
                raise ValueError(
                    "division requires matching identities or a dimensionless divisor"
                )
        raise ValueError(f"unsupported expression node {type(node).__name__}")

    return visit(tree)


def _evaluate_formula(
    formula: FormulaRecord,
    values: tuple[Decimal, ...],
) -> tuple[Decimal, set[int], bool]:
    try:
        tree = ast.parse(formula.expression, mode="eval")
    except SyntaxError as exc:
        raise ValueError("invalid expression syntax") from exc
    rounding = getattr(decimal, formula.rounding_mode, None)
    if not isinstance(rounding, str):
        raise ValueError("unknown Decimal rounding mode")
    used: set[int] = set()
    additive = False

    def visit(node: ast.AST) -> Decimal:
        nonlocal additive
        if isinstance(node, ast.Expression):
            return visit(node.body)
        if isinstance(node, ast.Name):
            match = _VARIABLE_RE.fullmatch(node.id)
            if match is None:
                raise ValueError(f"unknown variable {node.id}")
            ordinal = int(match.group("ordinal"))
            if ordinal >= len(values):
                raise ValueError(f"input x{ordinal} is not declared")
            used.add(ordinal)
            return values[ordinal]
        if isinstance(node, ast.Constant) and type(node.value) in {int, float}:
            surface = ast.get_source_segment(formula.expression, node)
            if surface is None:
                raise ValueError("numeric literal has no source representation")
            return Decimal(surface)
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
            value = visit(node.operand)
            return value if isinstance(node.op, ast.UAdd) else -value
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "round"
            and len(node.args) == 2
            and not node.keywords
        ):
            places_node = node.args[1]
            if (
                not isinstance(places_node, ast.Constant)
                or type(places_node.value) is not int
            ):
                raise ValueError("round decimal places must be an integer literal")
            places = places_node.value
            if places < 0 or places > formula.precision:
                raise ValueError("round decimal places are outside formula precision")
            quantum = Decimal(1).scaleb(-places)
            return visit(node.args[0]).quantize(quantum, rounding=rounding)
        if isinstance(node, ast.BinOp):
            left = visit(node.left)
            right = visit(node.right)
            if isinstance(node.op, ast.Add):
                additive = True
                return left + right
            if isinstance(node.op, ast.Sub):
                additive = True
                return left - right
            if isinstance(node.op, ast.Mult):
                return left * right
            if isinstance(node.op, ast.Div):
                return left / right
        raise ValueError(f"unsupported expression node {type(node).__name__}")

    with localcontext() as context:
        context.prec = formula.precision
        context.rounding = rounding
        result = visit(tree)
    if not result.is_finite():
        raise ValueError("formula result is not finite")
    return result, used, additive


def _detect_formula_cycles(outputs: dict[str, FormulaRecord], issues) -> None:
    state: dict[str, int] = {}
    path: list[str] = []
    reported: set[frozenset[str]] = set()

    def visit(evidence_id: str) -> None:
        status = state.get(evidence_id, 0)
        if status == 2:
            return
        if status == 1:
            start = path.index(evidence_id)
            cycle = frozenset(path[start:])
            if cycle not in reported:
                reported.add(cycle)
                issues.add(
                    "FORMULA_CYCLE",
                    "Formula dependency graph contains a cycle: "
                    + " -> ".join((*path[start:], evidence_id))
                    + ".",
                    evidence_id=evidence_id,
                )
            return
        state[evidence_id] = 1
        path.append(evidence_id)
        formula = outputs[evidence_id]
        for dependency in formula.input_evidence_ids:
            if dependency in outputs:
                visit(dependency)
        path.pop()
        state[evidence_id] = 2

    for evidence_id in outputs:
        visit(evidence_id)


__all__ = ["AttributionValidationReport", "validate_attribution"]
