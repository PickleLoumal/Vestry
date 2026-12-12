"""Compile authored prose and native result tables into attributed answers."""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass, field, replace
from datetime import date
from decimal import ROUND_HALF_EVEN, ROUND_HALF_UP, Decimal
from typing import Literal

from markdown_it import MarkdownIt
from markdown_it.rules_inline import StateInline
from markdown_it.token import Token
from mdit_py_plugins.dollarmath import dollarmath_plugin
from mdit_py_plugins.tasklists import tasklists_plugin

from vestry.attribution.anchors import MARKER_RE as _MARKER_RE
from vestry.attribution.anchors import RESULT_ANCHOR_REFERENCE_PATTERN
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
from vestry.attribution.dependencies import EvidenceDependencies
from vestry.attribution.financial_evidence import format_quantity_reference
from vestry.attribution.markdown import cjk_emphasis_plugin
from vestry.attribution.quantity_parser import (
    normalize_visible_unit,
    parse_adjacent_quantity_unit,
    parse_value_label,
    parse_visible_quantities,
    percentage_as_ratio,
    source_entity_names,
    source_entity_spans,
)
from vestry.attribution.references import (
    UNBOUND_REFERENCE_RE,
    ModelEvidenceReferenceIndex,
    is_model_evidence_reference,
)
from vestry.attribution.web_sources import WEB_REFERENCE_MARKER, WebSourceIndex
from vestry.vql.coordinates import (
    field_reference,
    result_reference,
    result_table_cell_id,
)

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
        "result",
        "records",
        "artifact",
        "proposal",
    ]
    text: str = ""
    marks: tuple[TextMark, ...] = ()
    href: str | None = None
    title: str | None = None
    evidence_ids: tuple[str, ...] = ()
    issue_code: str | None = None
    issue_evidence_id: str | None = None
    display_value: str | None = None
    format_spec: str | None = None
    scale: str = "units"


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
    result_evidence_ids: list[str] = field(default_factory=list)
    entity_names: tuple[str, ...] = field(init=False)
    references: ModelEvidenceReferenceIndex = field(init=False)

    def __post_init__(self) -> None:
        self.references = ModelEvidenceReferenceIndex.from_snapshot(self.snapshot)
        self.entity_names = source_entity_names(self.snapshot.evidence)
        self.evidence_by_id = self.references.evidence_by_id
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

    def evidence_for_reference(self, reference: str) -> EvidenceItem | None:
        """Bind a native coordinate or a canonical document identity directly."""
        evidence = (
            self.references.evidence_for_reference(reference)
            or self.evidence_by_alias.get(reference)
            or self.evidence_by_id.get(reference)
        )
        if evidence and reference.startswith("vql://") and "#" in reference:
            root = self.references.evidence_for_reference(reference.partition("#")[0])
            if (
                root
                and root.metadata["vql_result"]["scope"].get("scope_kind")
                == "named_metric"
            ):
                self.result_evidence_ids.append(root.evidence_id)
        return evidence


class AnswerAttributor:
    """Compile explicit evidence references into a typed document and graph."""

    @staticmethod
    def compile(
        *,
        raw_markdown: str,
        evidence: AttributionRunSnapshot,
        for_publication: bool = False,
        visibility: Literal["user", "transient"] = "user",
        revision: int = 1,
        document_id: str | None = None,
        artifact_evidence_ids: tuple[str, ...] = (),
        artifact_source_ids: tuple[str, ...] = (),
        proposal_group_ids: tuple[str, ...] = (),
    ) -> AttributedAnswer:
        if not raw_markdown.strip():
            raise AttributionContractError("Answer markdown must not be blank")
        prepared = AnswerAttributor.prepare(
            raw_markdown=raw_markdown,
            evidence=evidence,
            proposal_group_ids=proposal_group_ids,
            for_publication=for_publication,
        )
        return prepared.finish(
            visibility=visibility,
            revision=revision,
            document_id=document_id,
            artifact_evidence_ids=artifact_evidence_ids,
            artifact_source_ids=artifact_source_ids,
        )

    @staticmethod
    def prepare(
        *,
        raw_markdown: str,
        evidence: AttributionRunSnapshot,
        proposal_group_ids: tuple[str, ...] = (),
        for_publication: bool = False,
    ) -> PreparedAnswer:
        compiler = _MarkdownAttributionCompiler(
            evidence, proposal_group_ids, for_publication=for_publication
        )
        tokens = compiler.parse(raw_markdown)
        return PreparedAnswer(
            compiler,
            tokens,
        )

    @staticmethod
    def compile_results(
        *,
        references: tuple[str, ...],
        evidence: AttributionRunSnapshot,
        visibility: Literal["user", "transient"] = "user",
        revision: int = 1,
        document_id: str | None = None,
        layout: Literal["table", "records"] = "table",
        format_spec: str | None = None,
    ) -> AttributedAnswer:
        """Render VQL result references directly, without a model or Markdown.

        Each reference identifies an immutable result whose VQL view owns its
        selected columns. The same cell compiler and graph closure serve native
        reports and tables embedded in an agent answer.
        """
        compiler = _MarkdownAttributionCompiler(evidence)
        blocks = tuple(
            block
            for reference in references
            for block in (
                compiler._result_records(
                    compiler._result_root(reference),
                    presentation=_RawInline(type="result", format_spec=format_spec),
                )
                if layout == "records"
                else (
                    compiler._result_table(
                        compiler.state.next_id("block"),
                        compiler._result_root(reference),
                        presentation=_RawInline(type="result", format_spec=format_spec),
                    ),
                )
            )
        )
        return AnswerAttributor._finish(
            compiler,
            blocks,
            visibility=visibility,
            revision=revision,
            document_id=document_id,
        )

    @staticmethod
    def _finish(
        compiler,
        blocks,
        *,
        visibility,
        revision,
        document_id,
        artifact_evidence_ids=(),
        artifact_source_ids=(),
    ) -> AttributedAnswer:
        evidence = compiler.state.snapshot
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
                (*artifact_evidence_ids, *state.result_evidence_ids),
                artifact_source_ids,
                document_text=plain_text,
            )
        )
        web_evidence_ids = {
            item.evidence_id for item in evidence.evidence
            if item.source == "web" and item.origin_run_id == evidence.run_id
        }
        if state.claims and web_evidence_ids and not any(
            binding.evidence_id in web_evidence_ids
            for edge in state.edges for binding in edge.bindings
        ):
            state.issues.append(AttributionIssue(
                code="UNBOUND_WEB_RESEARCH", severity="warning",
                message="No claim in the draft is linked to the retrieved web sources.",
            ))
        graph = AttributionGraphSnapshot.from_records(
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


@dataclass
class PreparedAnswer:
    compiler: _MarkdownAttributionCompiler
    tokens: list[Token]

    def finish(
        self,
        *,
        visibility="user",
        revision=1,
        document_id=None,
        artifact_evidence_ids=(),
        artifact_source_ids=(),
    ) -> AttributedAnswer:
        return AnswerAttributor._finish(
            self.compiler,
            self.compiler.compile_tokens(self.tokens),
            visibility=visibility,
            revision=revision,
            document_id=document_id,
            artifact_evidence_ids=artifact_evidence_ids,
            artifact_source_ids=artifact_source_ids,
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


_MEASURE_HEADERS = (
    (
        "percentage",
        re.compile(r"^(?:占比|佔比|百分比|percentage|share)(?:$|\s|[（(])|^%$", re.I),
    ),
    (
        "count",
        re.compile(r"^(?:笔数|筆數|(?:transaction\s+)?count)(?:$|\s|[（(])", re.I),
    ),
    (
        "currency",
        re.compile(
            r"^(?:金额|金額|余额|餘額|支出额|支出額|amount|balance)"
            r"(?:$|\s|[\uFF08(])", re.I,
        ),
    ),
)


class _MarkdownAttributionCompiler:
    def __init__(
        self,
        snapshot: AttributionRunSnapshot,
        proposal_group_ids: tuple[str, ...] = (),
        *, for_publication: bool = False,
    ) -> None:
        self.for_publication = for_publication
        self.state = _CompilationState(snapshot=snapshot)
        self.pending_proposals = dict.fromkeys(proposal_group_ids)
        self.web_sources = WebSourceIndex(snapshot.evidence)
        self.displayed_selections = set()

    def compile_blocks(self, raw_markdown: str) -> tuple[AnswerBlock, ...]:
        return self.compile_tokens(self.parse(raw_markdown))

    def parse(self, raw_markdown: str) -> list[Token]:
        markdown = (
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
        markdown.inline.ruler.before("link", "attribution_marker", _attribution_marker)

        self._markdown = markdown
        return markdown.parse(raw_markdown)

    def compile_tokens(self, tokens: list[Token]) -> tuple[AnswerBlock, ...]:
        blocks, index = self._parse_sequence(tokens, 0, closing=None)
        if index != len(tokens):
            raise AttributionContractError(
                "Markdown token stream did not close cleanly"
            )
        blocks.extend(
            ProposalRefBlock(block_id=self.state.next_id("block"), group_id=group_id)
            for group_id in self.pending_proposals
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
                raw = self._parse_inlines(inline.children or [], result_blocks=True)
                blocks.extend(self._paragraph_blocks(block_id, raw))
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
                if table is not None:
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

    def _parse_table(
        self, tokens: list[Token], index: int
    ) -> tuple[TableBlock | ParagraphBlock | None, int]:
        block_id = self.state.next_id("block")
        grid = []
        index += 1
        while index < len(tokens) and tokens[index].type != "table_close":
            token = tokens[index]
            if token.type == "tr_open":
                grid.append([])
            elif token.type in {"th_open", "td_open"}:
                inline = _require_inline(tokens, index + 1)
                raw = self._parse_inlines(inline.children or [])
                grid[-1].append((raw, token.attrGet("style")))
                index += 2
            index += 1
        if index >= len(tokens) or not grid:
            raise AttributionContractError("Unclosed Markdown table")

        header, *body = grid
        evidence = self.state.evidence_by_id
        labels = [_raw_visible_text(raw, evidence).strip() for raw, _ in header]
        measures = [
            next(
                (kind for kind, pattern in _MEASURE_HEADERS if pattern.search(label)),
                None,
            )
            for label in labels
        ]
        values = {
            eid
            for row in body
            for raw, _ in row
            for node in raw
            for eid in node.evidence_ids
            if evidence[eid].quantity is not None
        }
        roots = [
            item
            for item in self.state.snapshot.evidence
            if isinstance(item.metadata.get("vql_result"), dict)
        ]
        uses_ledger = any(evidence[eid].tool_name == "vql" for eid in values) or (
            bool(values)
            and any(
                not values.isdisjoint(
                    root.metadata["vql_result"].get("evidence_bindings", {}).values()
                )
                for root in roots
            )
        )
        # Decide ownership before creating claims. Withheld cells must never
        # leave evidence edges or spans pointing into a missing document block.
        scalar_headers = None
        if uses_ledger:
            selection = self._match_result_cells(body, measures, roots)
            if selection is not None:
                root, columns, ordinals = selection
                key = (root.evidence_id, columns, ordinals)
                if key in self.displayed_selections:
                    return None, index + 1
                return self._result_table(
                    block_id, root, columns=columns, ordinals=ordinals
                ), index + 1
            scalar_headers = self._scalar_projection(body, measures, roots)
            if scalar_headers is not None:
                # The coordinates own both the metric names and the values.
                grid[0] = [
                    ([_RawInline(type="text", text=label)], style)
                    for label, (_, style) in zip(scalar_headers, header, strict=True)
                ]
        if (
            (uses_ledger and scalar_headers is None)
            or (not body and any(measures))
            or any(
                dimension
                and not any(
                    node.type == "evidence"
                    and (q := evidence[node.evidence_ids[0]].quantity)
                    and q.dimension == dimension
                    for node in row[col][0]
                )
                for row in body
                for col, dimension in enumerate(measures)
            )
        ):
            self.state.issues.append(
                AttributionIssue(
                    code="LEDGER_TABLE_REQUIRES_RESULT",
                    severity="error",
                    message="The ledger table does not match a verified selection.",
                )
            )
            if self.for_publication:
                # Keep the failure local, including when this is the only block.
                message = (
                    "已省略无法与查询结果逐项核对的表格。"
                    if any(re.search(r"[\u3400-\u9fff]", label) for label in labels)
                    else "The table was omitted because its values could not be verified."
                )
                return ParagraphBlock(
                    block_id=block_id,
                    inlines=self._materialize_structural(
                        [_RawInline(type="text", text=message)]
                    ),
                ), index + 1

        ordinal_columns = {
            i
            for i, (raw, _) in enumerate(header)
            if _is_structural_ordinal_table_header(raw, evidence)
        }
        rows = []
        cell_seq = 0
        for row in grid:
            cells = []
            for column, (raw, style) in enumerate(row):
                cell_seq += 1
                cell_id = f"{block_id}:cell:{cell_seq}"
                structural = column in ordinal_columns or (
                    labels[column].casefold()
                    in {"date", "transaction date", "日期", "交易日期"}
                    and _is_calendar_day(_raw_visible_text(raw, evidence))
                )
                cells.append(
                    TableCell(
                        cell_id=cell_id,
                        alignment={
                            "text-align:left": "left",
                            "text-align:center": "center",
                            "text-align:right": "right",
                        }.get(style),
                        inlines=self._materialize_structural(raw)
                        if structural
                        and not any(
                            node.evidence_ids or node.issue_code for node in raw
                        )
                        else self._bind_table_cell(block_id, raw, container_id=cell_id),
                    )
                )
            rows.append(tuple(cells))
        return TableBlock(
            block_id=block_id, header=rows[0], rows=tuple(rows[1:])
        ), index + 1

    def _scalar_projection(self, body, measures, roots):
        """Project independent scalar columns from one VQL call."""
        if len(body) != 1 or len(body[0]) < 2:
            return None
        selected = {}
        for (raw, _), dimension in zip(body[0], measures, strict=True):
            if len(raw) != 1 or raw[0].type != "evidence" or raw[0].issue_code:
                return None
            item = self.state.evidence_by_id[raw[0].evidence_ids[0]]
            if not item.quantity or (
                dimension and item.quantity.dimension != dimension
            ):
                return None
            selected[item.evidence_id] = raw[0].href or ""
        if len(selected) != len(measures):
            return None

        owners = defaultdict(dict)
        for root in roots:
            manifest = root.metadata["vql_result"]
            if (
                manifest.get("scope", {}).get("scope_kind") != "named_metric"
                or len(manifest["rows"]) != 1
                or tuple(manifest["columns"]) != ("value",)
            ):
                continue
            locator = manifest["rows"][0]["cells"].get("value")
            cell = self._result_cell_evidence(root, manifest, locator)
            if not cell or cell.evidence_id not in selected:
                continue
            ref = selected[cell.evidence_id]
            if ref.startswith("vql://") and ref != field_reference(
                manifest["presentation_id"], 0, "value"
            ):
                continue
            owners[root.origin_run_id, root.origin_call_id][cell.evidence_id] = root
        matches = [
            group for group in owners.values() if all(key in group for key in selected)
        ]
        if len(matches) != 1:
            return None
        group = matches[0]
        self.state.result_evidence_ids.extend(
            group[key].evidence_id for key in selected
        )
        return [
            group[key].metadata["vql_result"]["columns"]["value"]["label"]
            for key in selected
        ]

    def _match_result_cells(self, body, measures, roots):
        """Bind a rectangular projection to its source rows and fields."""
        evidence = self.state.evidence_by_id
        authored = []
        root_refs = set()
        for row in body:
            cells = []
            for (raw, _), dimension in zip(row, measures, strict=True):
                ids = [eid for node in raw for eid in node.evidence_ids]
                text = _raw_visible_text(raw, evidence).strip()
                if (
                    not text
                    or len(ids) > 1
                    or any(
                        node.issue_code or node.type not in {"evidence", "text"}
                        for node in raw
                    )
                ):
                    return None
                item = evidence[ids[0]] if ids else None
                if dimension and not (
                    item and item.quantity and item.quantity.dimension == dimension
                ):
                    return None
                if (
                    item
                    and text != item.display_value
                    and (len(raw) != 1 or raw[0].type != "evidence")
                ):
                    return None
                ref = next(
                    (
                        node.href
                        for node in raw
                        if node.type == "evidence"
                        and (node.href or "").startswith("vql://")
                    ),
                    None,
                )
                if ref:
                    root_refs.add(ref.partition("#")[0])
                cells.append((item.evidence_id if item else None, text, ref))
            if not any(eid for eid, _, _ in cells):
                return None
            authored.append(cells)

        match = None
        anchors = {eid for row in authored for eid, _, _ in row if eid}
        labels = {text for row in authored for eid, text, _ in row if not eid}
        owners = {
            (evidence[eid].origin_run_id, evidence[eid].origin_call_id)
            for eid in anchors
        }
        for root in roots:
            manifest = root.metadata["vql_result"]
            result_id = manifest["presentation_id"]
            if root_refs and root_refs != {result_reference(result_id)}:
                continue
            if (
                root.origin_run_id,
                root.origin_call_id,
            ) not in owners and anchors.isdisjoint(
                manifest.get("evidence_bindings", {}).values()
            ):
                continue
            positions = defaultdict(set)
            row_fields = {}
            for ordinal, row in enumerate(manifest["rows"]):
                fields = defaultdict(set)
                for column, locator in row["cells"].items():
                    item = self._result_cell_evidence(root, manifest, locator)
                    if item is None:
                        continue
                    if item.evidence_id in anchors:
                        positions[item.evidence_id].add(ordinal)
                        fields[item.evidence_id, None].add(column)
                    if item.quantity is None and item.display_value in labels:
                        fields[None, item.display_value].add(column)
                if fields:
                    row_fields[ordinal] = fields

            columns = None
            ordinals = []
            for cells in authored:
                candidates = set.intersection(
                    *(positions[eid] for eid, _, _ in cells if eid)
                )
                matches = []
                for ordinal in candidates:
                    choices = []
                    for eid, text, ref in cells:
                        fields = row_fields[ordinal].get(
                            (eid, None) if eid else (None, text), ()
                        )
                        if ref:
                            fields = {
                                col
                                for col in fields
                                if field_reference(result_id, ordinal, col) == ref
                            }
                        choices.append(fields)
                    if all(len(choice) == 1 for choice in choices):
                        names = tuple(next(iter(choice)) for choice in choices)
                        if len(set(names)) == len(names) and (
                            columns is None or columns == names
                        ):
                            matches.append((ordinal, names))
                if len(matches) != 1:
                    break
                ordinal, columns = matches[0]
                ordinals.append(ordinal)
            else:
                if columns and len(set(ordinals)) == len(ordinals):
                    if match is not None:
                        return None
                    default_columns = tuple(
                        manifest.get("default_columns") or manifest["columns"]
                    )
                    if (
                        columns == default_columns
                        and len(ordinals) == len(manifest["rows"])
                        and all(i == ordinal for i, ordinal in enumerate(ordinals))
                    ):
                        match = root, None, None
                    else:
                        match = root, columns, tuple(ordinals)
        return match

    def _paragraph_blocks(
        self, block_id: str, raw: list[_RawInline]
    ) -> list[AnswerBlock]:
        """Realize source references as data; citations are explicit inline nodes."""
        blocks = []
        segment = []

        def flush():
            if not segment:
                return
            inlines = self._bind_claims(block_id, segment, container_id=block_id)
            if inlines:
                blocks.append(ParagraphBlock(block_id=block_id, inlines=inlines))
            segment.clear()

        for item in raw:
            if item.type in {"artifact", "proposal"}:
                if item.type == "proposal":
                    if item.text not in self.pending_proposals:
                        self.state.issues.append(
                            AttributionIssue(
                                code="INVALID_PROPOSAL_REFERENCE",
                                severity="warning",
                                message="The proposal reference is unknown or has already been displayed.",
                            )
                        )
                        continue
                    del self.pending_proposals[item.text]
                flush()
                if blocks and blocks[-1].block_id == block_id:
                    block_id = self.state.next_id("block")
                blocks.append(
                    ProposalRefBlock(block_id=block_id, group_id=item.text)
                    if item.type == "proposal"
                    else ArtifactRefBlock(block_id=block_id, artifact_id=item.text)
                )
                block_id = self.state.next_id("block")
            elif item.type in {"result", "records"}:
                root = self.state.evidence_by_id[item.evidence_ids[0]]
                native_key = (root.evidence_id, None, None)
                if native_key in self.displayed_selections:
                    continue
                flush()
                if blocks and blocks[-1].block_id == block_id:
                    block_id = self.state.next_id("block")
                if item.type == "records":
                    self.displayed_selections.add(native_key)
                    blocks.extend(self._result_records(root, presentation=item))
                else:
                    blocks.append(self._result_table(block_id, root, presentation=item))
                block_id = self.state.next_id("block")
            else:
                segment.append(item)
        flush()
        return blocks

    def _result_root(self, reference: str) -> EvidenceItem | None:
        return (
            self.state.evidence_for_reference(reference)
            if re.fullmatch(RESULT_ANCHOR_REFERENCE_PATTERN, reference)
            else None
        )

    def _result_table(
        self,
        block_id: str,
        root: EvidenceItem | None,
        *,
        presentation: _RawInline | None = None,
        columns=None,
        ordinals=None,
    ) -> TableBlock | ParagraphBlock:
        """Realize an immutable result directly as typed cells, never Markdown."""
        manifest = root.metadata.get("vql_result") if root else None
        if not isinstance(manifest, dict):
            raise AttributionContractError("Table layout requires a VQL result")
        self.state.result_evidence_ids.append(root.evidence_id)
        self.displayed_selections.add((root.evidence_id, columns, ordinals))
        columns = (
            columns or manifest.get("default_columns") or tuple(manifest["columns"])
        )
        if ordinals is None:
            ordinals = range(len(manifest["rows"]))
        if not columns or any(c not in manifest["columns"] for c in columns):
            raise AttributionContractError("Unknown result column")
        header = tuple(
            TableCell(
                cell_id=f"{block_id}:header:{i}",
                inlines=self._materialize_structural(
                    [
                        _RawInline(
                            type="text", text=manifest["columns"][c].get("label", c)
                        )
                    ]
                ),
            )
            for i, c in enumerate(columns)
        )
        rows = []
        for ordinal in ordinals:
            row = manifest["rows"][ordinal]
            cells = []
            for col, column in enumerate(columns):
                raw = [self._result_field(root, manifest, row, column, presentation)]
                cell_id = result_table_cell_id(block_id, ordinal, col)
                cells.append(
                    TableCell(
                        cell_id=cell_id,
                        inlines=self._bind_table_cell(
                            block_id, raw, container_id=cell_id
                        ),
                    )
                )
            rows.append(tuple(cells))
        return TableBlock(
            block_id=block_id,
            header=header,
            rows=tuple(rows),
            result_evidence_id=root.evidence_id,
            result_columns=tuple(columns),
        )

    def _result_cell_evidence(self, root, manifest, locator):
        binding = manifest.get("evidence_bindings", {}).get(locator)
        return (
            self.state.references.evidence_by_id.get(binding)
            if binding
            else self.state.references.evidence_by_locator.get(
                (root.origin_run_id, root.origin_call_id, locator)
            )
        )

    def _result_field(self, root, manifest, row, column, presentation=None):
        locator = row["cells"].get(column)
        if locator is None:
            return _RawInline(type="text", text="—")
        item = self._result_cell_evidence(root, manifest, locator)
        if item is None:
            raise AttributionContractError("Result field evidence is unavailable")
        display = None
        if (
            item.quantity is not None
            and presentation is not None
            and (presentation.format_spec is not None or presentation.scale != "units")
        ):
            display = format_quantity_reference(
                item.quantity,
                format_spec=presentation.format_spec,
                scale=presentation.scale,
            )
        return _RawInline(
            type="evidence",
            text=item.display_value,
            evidence_ids=(item.evidence_id,),
            display_value=display,
        )

    def _result_records(self, root, *, presentation=None):
        """Render complete selected rows; financial interpretation belongs to VQL."""
        manifest = root.metadata.get("vql_result")
        if not isinstance(manifest, dict):
            raise AttributionContractError("Record layout requires a VQL result")
        columns = manifest.get("default_columns") or list(manifest["columns"])
        self.state.result_evidence_ids.append(root.evidence_id)
        blocks = []
        for row in manifest["rows"]:
            raw = []
            for index, column in enumerate(columns):
                label = manifest["columns"][column].get("label", column)
                raw.append(
                    _RawInline(type="text", text=(", " if index else "") + label + ": ")
                )
                raw.append(
                    self._result_field(root, manifest, row, column, presentation)
                )
            block_id = self.state.next_id("block")
            blocks.append(
                ParagraphBlock(
                    block_id=block_id,
                    inlines=self._bind_claims(block_id, raw, container_id=block_id),
                )
            )
        return blocks

    def _parse_inlines(
        self,
        tokens: list[Token],
        *,
        result_blocks: bool = False,
        initial_marks: tuple[TextMark, ...] = (),
    ) -> list[_RawInline]:
        result: list[_RawInline] = []
        marks: list[TextMark] = list(initial_marks)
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
                result.extend(
                    self._split_text_markers(
                        token.content, tuple(marks), block_references=result_blocks
                    )
                )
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
                label = "".join(text_parts)
                href = token.attrGet("href") or "#"
                if href.lower().startswith("value:"):
                    evidence = self.state.evidence_for_reference(href[6:])
                    value_parts = (
                        _value_label_parts(label, evidence)
                        if evidence is not None
                        else None
                    )
                    code = (
                        "UNKNOWN_EVIDENCE_ALIAS"
                        if evidence is None
                        else "VALUE_LABEL_MISMATCH"
                        if value_parts is None
                        else None
                    )
                    if value_parts and value_parts[0]:
                        result.append(
                            _RawInline(
                                type="text", text=value_parts[0], marks=tuple(marks)
                            )
                        )
                    numeral = value_parts[1] if value_parts is not None else label
                    result.append(
                        _RawInline(
                            type="text" if code else "evidence",
                            # Affixes already own separate text nodes. Keep
                            # only this node's numeral for unit-error demotion.
                            text=numeral,
                            href=href[6:],
                            marks=tuple(marks),
                            display_value=numeral if evidence and not code else None,
                            issue_code=code,
                            issue_evidence_id=(
                                evidence.evidence_id if evidence and code else None
                            ),
                            evidence_ids=(evidence.evidence_id,)
                            if evidence and not code
                            else (),
                        )
                    )
                    if value_parts and value_parts[2]:
                        result.append(
                            _RawInline(
                                type="text", text=value_parts[2], marks=tuple(marks)
                            )
                        )
                elif href.lower().startswith("result:"):
                    root = self._result_root(href[7:])
                    if root is None or not isinstance(
                        root.metadata.get("vql_result"), dict
                    ):
                        result.append(
                            _RawInline(
                                type="text",
                                text=label,
                                marks=tuple(marks),
                                issue_code="UNKNOWN_EVIDENCE_ALIAS",
                            )
                        )
                    elif result_blocks:
                        result.append(
                            _RawInline(type="result", evidence_ids=(root.evidence_id,))
                        )
                    else:
                        if label.casefold() != "result":
                            result.append(
                                _RawInline(type="text", text=label, marks=tuple(marks))
                            )
                        result.append(
                            _RawInline(
                                type="citation",
                                text=href,
                                issue_code="INVALID_RESULT_POSITION",
                            )
                        )
                elif href.lower().startswith("citation:"):
                    if label and not is_model_evidence_reference(label):
                        result.append(
                            _RawInline(type="text", text=label, marks=tuple(marks))
                        )
                    result.append(
                        _RawInline(
                            type="citation",
                            text=href,
                            issue_code="MALFORMED_ATTRIBUTION_MARKER",
                        )
                    )
                elif href.lower().startswith("cite:"):
                    if label and not is_model_evidence_reference(label):
                        result.append(
                            _RawInline(type="text", text=label, marks=tuple(marks))
                        )
                    result.extend(
                        self._split_text_markers(f"[cite:{href[5:]}]", tuple(marks))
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
        return result

    def _split_text_markers(
        self,
        text: str,
        marks: tuple[TextMark, ...],
        *,
        block_references: bool = False,
    ) -> list[_RawInline]:
        result: list[_RawInline] = []
        cursor = 0

        def append_text(value: str) -> None:
            start = 0
            for marker in UNBOUND_REFERENCE_RE.finditer(value):
                if prefix := value[start : marker.start()] + (
                    marker.group("label") or ""
                ):
                    result.append(_RawInline(type="text", text=prefix, marks=marks))
                result.append(
                    _RawInline(
                        type="citation",
                        text=marker.group(),
                        issue_code="MALFORMED_ATTRIBUTION_MARKER",
                    )
                )
                start = marker.end()
            if start < len(value):
                result.append(_RawInline(type="text", text=value[start:], marks=marks))

        for match in _MARKER_RE.finditer(text):
            if match.start() > cursor:
                append_text(text[cursor : match.start()])
            kind = match.group("kind").lower()
            raw_ids = tuple(
                item.strip() for item in match.group("ids").split(",") if item.strip()
            )
            if kind in {"artifact", "proposal"}:
                if not block_references:
                    raise AttributionContractError(f"[{kind}:…] belongs in a paragraph")
                result.append(_RawInline(type=kind, text=match.group("ids").strip()))
            elif kind in {"value", "fact"}:
                evidence = (
                    self.state.evidence_for_reference(raw_ids[0])
                    if len(raw_ids) == 1
                    else None
                )
                result_reference = (
                    evidence is not None and "vql_result" in evidence.metadata
                )
                if result_reference:
                    evidence = None
                if kind == "fact" and evidence is not None:
                    result.append(
                        _RawInline(type="text", text=f"{evidence.label}: ", marks=marks)
                    )
                result.append(
                    _RawInline(
                        type="evidence" if evidence is not None else "text",
                        href=raw_ids[0] if evidence else None,
                        text=evidence.display_value
                        if evidence is not None
                        else "value unavailable",
                        marks=marks,
                        evidence_ids=(evidence.evidence_id,)
                        if evidence is not None
                        else (),
                        issue_code=None
                        if evidence is not None
                        else "INVALID_VALUE_MARKER"
                        if result_reference
                        else "UNKNOWN_EVIDENCE_ALIAS"
                        if len(raw_ids) == 1
                        else "INVALID_VALUE_MARKER",
                    )
                )
            else:
                evidence_items = tuple(
                    item
                    for reference in raw_ids
                    if (item := self.state.evidence_for_reference(reference))
                    is not None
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
            append_text(text[cursor:])
        return result

    def _claim_sentences(self, raw: list[_RawInline]) -> list[list[_RawInline]]:
        raw = self._web_references(raw)
        sentences = _segment_sentences(raw)
        if not self.web_sources.pages:
            return sentences
        result: list[list[_RawInline]] = []
        for sentence in sentences:
            suffix = self._web_source_suffix(sentence) if result else None
            if suffix and result[-1][-1].type == "text":
                # Sentence segmentation already separated the preceding prose.
                # A hard break or a completed citation is its own boundary.
                result[-1].extend(suffix)
            else:
                result.append(sentence)
        return result

    def _web_references(self, raw: list[_RawInline]) -> list[_RawInline]:
        """Resolve explicit source links before sentence/claim segmentation."""
        result: list[_RawInline] = []
        raw = raw.copy()
        for index, item in enumerate(raw):
            if item.type == "link" and item.text.strip().casefold() in {
                "原文", "来源", "來源", "source", "original", "original article",
            } and _raw_segment_has_claim_content(result):
                following = raw[index + 1] if index + 1 < len(raw) else None
                # A link inside a sentence can be ordinary navigation. Only
                # source labels at the end of a clause denote attribution.
                tail = following.text.lstrip() if following and following.type == "text" else ""
                if not tail or tail[0] in "）)。.，,、;；!！?？【[":
                    explicit = following.evidence_ids if following and following.type == "citation" else ()
                    evidence_id = self.web_sources.resolve(item.href or "", explicit)
                    if evidence_id:
                        if result[-1].type == "text" and following and following.type == "text":
                            lead = re.search(r"[（(][^（）()\n]{0,60}?[，,]\s*$", result[-1].text)
                            close = re.match(r"\s*[）)]", following.text)
                            if lead and close:
                                result[-1] = replace(result[-1], text=result[-1].text[:lead.start()])
                                raw[index + 1] = replace(following, text=following.text[close.end():])
                        result.append(_RawInline(type="citation", evidence_ids=(evidence_id,)))
                        continue
                    if self.web_sources.pages:
                        self.state.issues.append(AttributionIssue(
                            code="UNRESOLVED_WEB_CITATION", severity="warning",
                            message=f"No unique captured source supports the citation link {item.href!r}.",
                        ))
            if item.type == "text" and "code" not in item.marks:
                matches = list(WEB_REFERENCE_MARKER.finditer(item.text))
                if matches:
                    previous = next((node for node in reversed(result) if node.type != "text" or node.text.strip()), None)
                    cursor = 0
                    bound = previous is not None and previous.type == "citation"
                    for marker in matches:
                        if item.text[cursor:marker.start()].strip():
                            bound = False
                        if not bound:
                            self.state.issues.append(AttributionIssue(
                                code="UNRESOLVED_WEB_CITATION", severity="warning",
                                message=f"Provider reference {marker[0]!r} has no captured page binding.",
                            ))
                        cursor = marker.end()
                    item = replace(item, text=WEB_REFERENCE_MARKER.sub("", item.text))
            if item.type != "text" or item.text:
                result.append(item)
        return result

    def _web_source_suffix(self, sentence: list[_RawInline]) -> list[_RawInline] | None:
        """Bind an isolated list of retrieved links to the preceding sentence."""
        suffix = [
            item
            for item in sentence
            if not (item.type == "text" and not item.text.strip())
        ]
        if not any(item.type == "link" for item in suffix):
            return None
        explicit = {
            eid
            for item in suffix
            if item.type == "citation"
            for eid in item.evidence_ids
        }
        citations = []
        for item in suffix:
            if item.type == "citation":
                citations.append(item)
            elif item.type == "link":
                evidence_id = self.web_sources.resolve(item.href or "", explicit)
                if evidence_id is None:
                    return None
                citations.append(_RawInline(type="citation", evidence_ids=(evidence_id,)))
            else:
                return None
        return citations

    def _bind_claims(
        self,
        block_id: str,
        raw: list[_RawInline],
        *,
        container_id: str,
    ) -> tuple[InlineNode, ...]:
        output: list[InlineNode] = []
        for sentence in self._claim_sentences(raw):
            trailing_break = bool(sentence and sentence[-1].type == "hard_break")
            sentence_content = sentence[:-1] if trailing_break else sentence
            sentence_nodes: list[InlineNode] = []
            citation_claim_ids: list[str] = []
            citation_edge_ids: list[str] = []

            for segment in _segment_atomic_claims(sentence_content):
                visible_text = _raw_visible_text(
                    segment, self.state.evidence_by_id
                ).strip()
                if not visible_text:
                    for item in segment:
                        self._record_binding_issue(item)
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
                typed, evidence_ids, value_nodes = self._materialize_segment(
                    segment,
                    claim_id=claim_id,
                    edge_id=edge_id,
                )
                sentence_nodes.extend(typed)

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

                    value_evidence_ids = {
                        evidence_id
                        for item in segment
                        if item.type == "evidence"
                        for evidence_id in item.evidence_ids
                    }
                    opaque_derivation = formula is None and any(
                        item.kind == "observation" and item.quantity is not None
                        for item in evidence_items
                    )
                    exact_value_cell = _is_exact_value_cell(
                        segment,
                        self.state.evidence_by_id,
                    )
                    binding_checked = not opaque_derivation and bool(value_evidence_ids)
                    # A typed value proves its value/unit/source (and an explicit
                    # formula), not arbitrary prose attached to that value.
                    deterministic_support = binding_checked and exact_value_cell
                    bindings = tuple(
                        EvidenceBinding(
                            evidence_id=evidence_id,
                            value_mention_ids=tuple(value_nodes.get(evidence_id, ())),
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
                            (
                                "This evidence cell is deterministically bound to its "
                                "canonical value and source."
                            )
                            if deterministic_support
                            else (
                                "Semantic support has not been established on the hot "
                                "path."
                            )
                        ),
                    )
                    self.state.edges.append(edge)
                    # Numeric value nodes already expose their own evidence.
                    # Explicit citations and bound literal text need a terminal
                    # entry in every container, including headings and tables.
                    bound_value_ids = {
                        value_id for ids in value_nodes.values() for value_id in ids
                    }
                    if any(
                        item.type == "citation" and item.evidence_ids
                        for item in segment
                    ) or any(
                        isinstance(node, TextInline) and node.node_id in bound_value_ids
                        for node in typed
                    ):
                        citation_claim_ids.append(claim_id)
                        citation_edge_ids.append(edge_id)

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

            if citation_edge_ids and sentence_nodes:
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
                    )
                )
                self.state.citation_groups.append(
                    SentenceCitationGroup(
                        citation_group_id=group_id,
                        ordinal=len(self.state.citation_groups),
                        sentence_span_id=sentence_span_id,
                        claim_ids=tuple(citation_claim_ids),
                        edge_ids=tuple(citation_edge_ids),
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
        )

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
        )

    def _record_binding_issue(
        self, item: _RawInline, claim_id: str | None = None
    ) -> None:
        if item.issue_code is None:
            return
        if item.issue_code == "INVALID_RESULT_POSITION":
            message = f"Table reference {item.text!r} occurs inside a claim. Use the supporting field token here."
        elif item.issue_code == "MALFORMED_ATTRIBUTION_MARKER":
            message = f"Invalid evidence reference {item.text!r}."
        else:
            message = "Value binding failed; check the source token."
        self.state.issues.append(
            AttributionIssue(
                code=item.issue_code,
                evidence_id=item.issue_evidence_id,
                severity="warning",
                claim_id=claim_id,
                message=message,
            )
        )

    def _materialize_structural(
        self,
        raw: list[_RawInline],
    ) -> tuple[InlineNode, ...]:
        """Render labels/headings without admitting them into the claim graph."""

        nodes: list[InlineNode] = []
        for item in raw:
            self._record_binding_issue(item)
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
        value_nodes: dict[str, list[str]] = defaultdict(list)
        for item in raw:
            self._record_binding_issue(item, claim_id)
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
                evidence = self.state.evidence_by_id[item.evidence_ids[0]]
                if evidence.quantity is None and evidence.source != "web":
                    for evidence_id in item.evidence_ids:
                        value_nodes[evidence_id].append(leaf_id)
                    nodes.append(
                        TextInline(
                            node_id=leaf_id,
                            text=item.display_value
                            if item.display_value is not None
                            else evidence.display_value,
                            marks=item.marks,
                        )
                    )
                    continue
                mention_id = self.state.next_id("mention")
                for evidence_id in item.evidence_ids:
                    value_nodes[evidence_id].append(mention_id)
                nodes.append(
                    EvidenceValueInline(
                        node_id=leaf_id,
                        mention_id=mention_id,
                        evidence_id=item.evidence_ids[0],
                        claim_id=claim_id,
                        edge_id=edge_id,
                        marks=item.marks,
                        display_value=item.display_value,
                    )
                )
        return nodes, tuple(evidence_ids), dict(value_nodes)


def _value_label_parts(
    label: str, evidence: EvidenceItem
) -> tuple[str, str, str] | None:
    """Bind one explicitly selected quantity; surrounding prose stays prose."""
    if label == evidence.display_value:
        return "", label, ""
    quantity = evidence.quantity
    if quantity is None:
        if evidence.literal is not None and evidence.literal.datatype == "date":
            match = re.fullmatch(
                r"(?:(?P<year>[0-9]{4})年)?(?P<month>[0-9]{1,2})月(?P<day>[0-9]{1,2})日",
                label,
            )
            if match is not None:
                selected = date.fromisoformat(evidence.literal.lexical_value)
                if (
                    (match["year"] is None or int(match["year"]) == selected.year)
                    and int(match["month"]) == selected.month
                    and int(match["day"]) == selected.day
                ):
                    return "", label, ""
        return None
    if quantity.dimension == "count" and quantity.canonical_unit.startswith("count:"):
        # A named count is displayable at another decimal precision, but its
        # pricing basis must survive the authored label.
        basis = quantity.canonical_unit.removeprefix("count:")
        suffix = f" {basis}" + (f"/{quantity.per_unit}" if quantity.per_unit else "")
        if label.endswith(suffix):
            parsed_count = parse_value_label(label.removesuffix(suffix))
            if parsed_count:
                number, before, after = parsed_count
                if not before.strip() and not after.strip() and number.decimal_value == quantity.decimal_value:
                    return "", label, ""
        return None
    parsed = parse_value_label(label)
    if parsed is None:
        return None
    authored, prefix, suffix = parsed
    if quantity.dimension == "count" and quantity.canonical_unit == "count":
        if (
            normalize_visible_unit(authored.unit) not in {None, "count"}
            or authored.decimal_value != quantity.decimal_value
            or authored.decimal_value != authored.decimal_value.to_integral_value()
        ):
            return None
        return (
            prefix,
            label[len(prefix) : len(label) - len(suffix) if suffix else None],
            suffix,
        )
    explicit_unit = normalize_visible_unit(authored.unit)
    source_unit = normalize_visible_unit(quantity.canonical_unit)
    if source_unit in {"1", "scalar", "multiple", "x", "ratio"}:
        source_unit = "ratio"
        authored = percentage_as_ratio(authored)
    if (
        authored.unit is not None
        and normalize_visible_unit(authored.unit) != source_unit
    ):
        return None
    if explicit_unit == "ratio" and quantity.dimension != "ratio":
        return None
    suffix = label[authored.end :]
    _, per_unit, _ = parse_adjacent_quantity_unit(suffix)
    if suffix.lstrip().startswith("/") and (
        per_unit is None or per_unit != normalize_visible_unit(quantity.per_unit)
    ):
        return None

    if authored.decimal_value != quantity.decimal_value:
        if quantity.dimension == "count":
            return None
        rounding = (
            evidence.presentations[0].rounding_mode
            if evidence.presentations
            else ROUND_HALF_UP
            if quantity.dimension == "currency"
            else ROUND_HALF_EVEN
        )
        from vestry.attribution.quantity_parser import quantize_visible

        if authored.decimal_value != quantize_visible(
            quantity.decimal_value, authored.granularity, rounding=rounding
        ):
            return None
    return label[: authored.start], label[authored.start : authored.end], suffix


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
                current.append(replace(item, text=item.text[cursor:end]))
            if current:
                segments.append(current)
                current = []
            cursor = end
        if cursor < len(item.text):
            current.append(replace(item, text=item.text[cursor:]))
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
    return text in {"#", "no", "no.", "rank", "index", "序号", "排名", "行号"}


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
            parts.append(
                item.display_value
                if item.display_value is not None
                else evidence[item.evidence_ids[0]].display_value
            )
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
            parts.append(
                inline.display_value
                if inline.display_value is not None
                else evidence[inline.evidence_id].display_value
            )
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
            text = (
                inline.display_value
                if inline.display_value is not None
                else evidence[inline.evidence_id].display_value
            )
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
    inlines: list[_RawInline],
    evidence: dict[str, EvidenceItem],
) -> bool:
    """Recognize source-selected values before choosing their display nodes."""

    values = [
        evidence.get(evidence_id)
        for inline in inlines
        if inline.type == "evidence"
        for evidence_id in inline.evidence_ids
    ]
    if not values or any(
        item is None or (item.literal is None and item.quantity is None)
        for item in values
    ):
        return False
    text = "".join(inline.text for inline in inlines if inline.type in {"text", "link"})
    # A producer's exact field label and punctuation are a labelled cell, not
    # an authored economic predicate. Never infer synonyms or causal wording.
    if len(values) == 1:
        text = text.replace(values[0].label, "", 1)
    if text.strip(" \t\r\n.,:;!?。；，：！？()（）"):  # noqa: RUF001
        return False
    return all(
        inline.type
        in {"evidence", "citation", "text", "link", "soft_break", "hard_break"}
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
    graph = EvidenceDependencies(snapshot.evidence, snapshot.formulas)
    included_formula_ids: set[str] = set()
    pending = list(evidence_ids)
    while pending:
        evidence_id = pending.pop()
        if formula := graph.formulas.get(evidence_id):
            included_formula_ids.add(formula.formula_id)
        for input_id in graph.inputs(evidence_id):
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
