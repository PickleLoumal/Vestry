"""The sole provider-Markdown to attributed answer adapter."""

from __future__ import annotations

import hashlib
import json
import re
from calendar import monthrange
from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_EVEN, Decimal
from itertools import pairwise
from typing import Literal

from markdown_it import MarkdownIt
from markdown_it.token import Token

from vestry.attribution.anchors import MARKER_RE as _MARKER_RE
from vestry.attribution.anchors import value_anchor
from vestry.attribution.contracts import (
    DETERMINISTIC_FORMULA_TOOL_NAME,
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
    CanonicalQuantity,
    ClaimAssessment,
    ClaimEvidenceEdge,
    CodeBlock,
    DocPoint,
    EvidenceBinding,
    EvidenceHandle,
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
    NoticeBlock,
    ParagraphBlock,
    ProposalRefBlock,
    QuantityPresentationTransform,
    QuantitySemanticKey,
    SentenceCitationGroup,
    SentenceSpan,
    SoftBreakInline,
    SourceRecord,
    StructuredEvidenceSpan,
    TableBlock,
    TableCell,
    TerminalCitationInline,
    TextInline,
    TextMark,
    ThematicBreakBlock,
)
from vestry.attribution.quantity_parser import (
    ParsedVisibleQuantity,
    normalize_visible_unit,
    parse_visible_quantities,
)
from vestry.attribution.references import (
    EvidenceRecordField,
    EvidenceRecordIndex,
)

_CLAIM_BOUNDARY_RE = re.compile(
    # CJK prose normally has no whitespace after sentence punctuation. Latin
    # punctuation keeps the whitespace/end guard so decimal points and dotted
    # identifiers are never treated as answer boundaries.
    r"(?<=[。！？])|(?<=[.!?])(?=\s|$)",  # noqa: RUF001
)
_STRUCTURED_SCOPE_QUALIFIER_KEYS = (
    r"field|time|entity|measure|aggregation|scenario"
)
_STRUCTURED_SCOPE_QUALIFIER_PREFIX = (
    rf"\s*(?:{_STRUCTURED_SCOPE_QUALIFIER_KEYS})\s*="
)
_STRUCTURED_SCOPE_QUALIFIER_RE = re.compile(
    rf"(?<![A-Za-z0-9_])(?P<key>{_STRUCTURED_SCOPE_QUALIFIER_KEYS})\s*="
    rf"\s*(?P<value>.*?)(?=\s*(?:;|\uFF1B)\s*"
    rf"(?:{_STRUCTURED_SCOPE_QUALIFIER_KEYS})\s*=|$)",
    re.IGNORECASE,
)
_ATOMIC_BOUNDARY_RE = re.compile(
    rf"(?<=[；;])(?!{_STRUCTURED_SCOPE_QUALIFIER_PREFIX})|"  # noqa: RUF001
    r"(?<=[，,])(?=\s*(?:但|而|因此|所以|不过|然而|同时|其中|but\b|while\b|therefore\b|however\b|so\b))|(?<=——)",  # noqa: RUF001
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
_CALENDAR_LABEL_RE = re.compile(
    r"^\s*(?:(?:19|20)\d{2}\s*[年/-]\s*)?"
    r"(?:1[0-2]|0?[1-9])\s*(?:月|月份)?\s*$"
)
_FENCED_CODE_RE = re.compile(
    r"(?ms)^ {0,3}(?:`{3,}|~{3,})[^\n]*\n.*?^ {0,3}(?:`{3,}|~{3,})[ \t]*$"
)
_INLINE_CODE_RE = re.compile(r"(?s)(?P<fence>`+).*?(?P=fence)")
_MARKDOWN_LINK_DESTINATION_RE = re.compile(r"\]\((?:\\.|[^)\n])+\)")
_MARKUP_OR_URL_RE = re.compile(r"<[^>\n]+>|https?://[^\s<]+")
_SCOPE_METADATA_KEYS = (
    "account_name",
    "budget_scope_name",
    "category",
    "category_name",
    "entity_name",
    "name",
    "transaction_description",
)
_GENERIC_ENTITY_SCOPES = frozenset(
    {
        "accounts",
        "budget_diagnostics",
        "budget_plan",
        "credit_cards",
        "ledger_transactions",
        "subscriptions",
    }
)
_MONTH_SCOPE_NAMES = (
    ("january", "jan"),
    ("february", "feb"),
    ("march", "mar"),
    ("april", "apr"),
    ("may", "may"),
    ("june", "jun"),
    ("july", "jul"),
    ("august", "aug"),
    ("september", "sep"),
    ("october", "oct"),
    ("november", "nov"),
    ("december", "dec"),
)
_ENGLISH_MONTH_NUMBER = {
    name: month
    for month, names in enumerate(_MONTH_SCOPE_NAMES, start=1)
    for name in names
}
_ENGLISH_MONTH_PATTERN = "(?:" + "|".join(
    sorted(_ENGLISH_MONTH_NUMBER, key=len, reverse=True)
) + ")"
_CHINESE_MONTH_SCOPE_NAMES = (
    "一月",
    "二月",
    "三月",
    "四月",
    "五月",
    "六月",
    "七月",
    "八月",
    "九月",
    "十月",
    "十一月",
    "十二月",
)
_VALUE_PLACEHOLDER_RE = re.compile(
    r"(?<![A-Za-z0-9_])(?:…|\.{3})(?![A-Za-z0-9_])"
)
_VALUE_CUE_RE = re.compile(
    r"(?:amount|balance|budget|count|expense|income|percentage|rate|spending|"
    r"total|value|余额|收入|支出|数值|数量|比例|预算|金额)"
    r"\s*(?:is|was|为|是)?\s*$",
    re.IGNORECASE,
)
_CURRENCY_VALUE_SLOT_RE = re.compile(
    r"(?:HKD|USD|CNY|EUR|GBP|JPY|INR|SGD|TWD|AUD|CAD)\s*$",
    re.IGNORECASE,
)
_LOCAL_QUANTITY_CONTEXT_BOUNDARY_RE = re.compile(
    rf"(?:\.(?!\d)|[!?。！？\n，、]|,(?!\s*(?:19|20)\d{{2}}\b)|"  # noqa: RUF001
    rf"[;；](?!{_STRUCTURED_SCOPE_QUALIFIER_PREFIX}))"  # noqa: RUF001
)
_ATX_HEADING_RE = re.compile(
    r"(?m)^ {0,3}(?P<marks>#{1,6})[ \t]+(?P<body>.+?)[ \t]*#*[ \t]*$"
)
_LEADING_REPORT_CONTEXT_RE = re.compile(
    r"\A[ \t]*(?P<body>[^\r\n]{1,160}?)[ \t]*\r?\n[ \t]*\r?\n"
)
_CJK_LATIN_BOUNDARY_SPACE_RE = re.compile(
    r"(?<=[\u3400-\u9fff])\s+(?=[A-Za-z0-9])|"
    r"(?<=[A-Za-z0-9])\s+(?=[\u3400-\u9fff])"
)
_ALIAS_CANDIDATE_RE = re.compile(r"^e_[a-f0-9]{19,21}$", re.IGNORECASE)
_CONTEXT_TOKEN_RE = re.compile(r"[^\W_]+", re.UNICODE)
_CLAIM_ANCHOR_TEXT_RE = re.compile(r"[^\W_]", re.UNICODE)
_GENERIC_CONTEXT_TOKENS = frozenset(
    {
        "amount",
        "balance",
        "budget",
        "count",
        "expense",
        "income",
        "percentage",
        "rate",
        "spending",
        "total",
        "value",
        "余额",
        "收入",
        "支出",
        "数值",
        "数量",
        "比例",
        "预算",
        "金额",
    }
)
_QUANTITY_IDENTITY_STOPWORDS = frozenset(
    {
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "for",
        "from",
        "has",
        "have",
        "in",
        "is",
        "of",
        "on",
        "the",
        "to",
        "was",
        "were",
        "with",
    }
)
_QUANTITY_IDENTITY_CANONICAL_TOKENS = {
    "amounts": "amount",
    "assets": "asset",
    "counts": "count",
    "dates": "date",
    "expenses": "expense",
    "liabilities": "liability",
    "sums": "total",
    "summed": "total",
    "summing": "total",
    "transactions": "transaction",
    "sum": "total",
}
_CRITICAL_QUANTITY_SCOPE_FACETS = frozenset(
    {"entity", "temporal", "scenario"}
)
class AttributionContractError(ValueError):
    """Fail-closed provider/output contract violation."""


@dataclass(frozen=True, slots=True)
class _ResolvedDerivation:
    expression: str
    inputs: tuple[EvidenceItem, ...]
    value: Decimal
    dimension: Literal["currency", "duration", "percentage", "ratio"]
    canonical_unit: str
    currency: str | None = None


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


@dataclass(frozen=True, slots=True)
class _QuantityBindingCandidate:
    handle: EvidenceHandle
    source_priority: int
    source_authority: str
    semantic_identity: tuple[str, ...] | None
    presentation_transform_id: str | None
    reference_date: date | None
    temporal_scope: str | None
    field_tokens: tuple[str, ...]
    entity_tokens: tuple[str, ...]
    temporal_tokens: tuple[str, ...]
    scenario_tokens: tuple[str, ...]
    measure_tokens: tuple[str, ...]
    aggregation_tokens: tuple[str, ...]
    identity_phrases: tuple[str, ...]
    identity_tokens: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class _ContextualValueCandidate:
    handle: EvidenceHandle
    canonical_unit: str
    identity_phrases: tuple[str, ...]
    identity_tokens: tuple[str, ...]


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
    claim_by_leaf: dict[str, str] = field(default_factory=dict)
    structural_leaf_ids: set[str] = field(default_factory=set)
    value_marker_evidence_ids: set[str] = field(default_factory=set)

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
    def compile_model_draft(
        *,
        raw_markdown: str,
        evidence: AttributionRunSnapshot,
        visibility: Literal["user", "transient"] = "user",
        revision: int = 1,
        document_id: str | None = None,
    ) -> AttributedAnswer:
        """Compile the runtime model-authoring interface without legacy recovery.

        Model evidence references are explicit replacement slots. Provider-written
        quantities remain visible but unbound so a misplaced marker can never turn
        into a second, apparently verified value through the legacy recovery path.
        """

        return AnswerAttributor.compile(
            raw_markdown=raw_markdown,
            evidence=evidence,
            visibility=visibility,
            revision=revision,
            binding_mode="explicit",
            document_id=document_id,
        )

    @staticmethod
    def compile_legacy_markdown(
        *,
        raw_markdown: str,
        evidence: AttributionRunSnapshot,
        visibility: Literal["user", "transient"] = "user",
        revision: int = 1,
        document_id: str | None = None,
    ) -> AttributedAnswer:
        """Compile compatibility Markdown with deterministic quantity recovery."""

        return AnswerAttributor.compile(
            raw_markdown=raw_markdown,
            evidence=evidence,
            visibility=visibility,
            revision=revision,
            binding_mode="recovery",
            document_id=document_id,
        )

    @staticmethod
    def repair_value_references(
        *,
        raw_markdown: str,
        evidence: AttributionRunSnapshot,
    ) -> str:
        """Repair uniquely resolvable provider alias-copy and placeholder defects."""

        return _repair_model_value_references(raw_markdown, snapshot=evidence)

    @staticmethod
    def compile(
        *,
        raw_markdown: str,
        evidence: AttributionRunSnapshot,
        visibility: Literal["user", "transient"] = "user",
        revision: int = 1,
        binding_mode: Literal["recovery", "explicit"] = "recovery",
        document_id: str | None = None,
    ) -> AttributedAnswer:
        if not raw_markdown.strip():
            raise AttributionContractError("Answer markdown must not be blank")
        if binding_mode == "recovery":
            raw_markdown = AnswerAttributor.repair_value_references(
                raw_markdown=raw_markdown,
                evidence=evidence,
            )
            raw_markdown = _bind_unique_snapshot_record_fields(
                raw_markdown,
                snapshot=evidence,
            )
            raw_markdown = _bind_unique_snapshot_quantities(
                raw_markdown,
                snapshot=evidence,
            )
        compiler = _MarkdownAttributionCompiler(
            evidence,
            explicit_value_references=binding_mode == "explicit",
        )
        blocks = compiler.compile_blocks(raw_markdown)
        compiler.detect_bare_quantities(blocks)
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
            _answer_graph_closure(state.snapshot, state.edges)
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
        _validate_document_mentions(document, graph)
        return AttributedAnswer(document=document, attribution=graph)

    @staticmethod
    def from_unverified_text(
        *,
        raw_text: str,
        evidence: AttributionRunSnapshot,
        issue: AttributionIssue,
        visibility: Literal["user", "transient"] = "user",
        revision: int = 1,
        document_id: str | None = None,
    ) -> AttributedAnswer:
        """Build the last-resort canonical envelope without parsing Markdown.

        This is not a second attribution path. It is the terminal safety branch
        of the same adapter: preserve visible provider text and expose one
        explicit verification notice when structured compilation is unavailable.
        """

        text = raw_text.strip()
        if not text:
            raise AttributionContractError("Answer text must not be blank")
        block_id = f"{evidence.run_id}:fallback:block:0001"
        notice_id = f"{evidence.run_id}:fallback:notice:0001"
        notice_text = (
            "Verification could not be completed; treat financial figures in "
            "this answer as low confidence."
        )
        blocks: tuple[AnswerBlock, ...] = (
            ParagraphBlock(
                block_id=block_id,
                inlines=(
                    TextInline(
                        node_id=f"{evidence.run_id}:fallback:leaf:0001",
                        text=text,
                    ),
                ),
            ),
            NoticeBlock(
                block_id=notice_id,
                tone="warning",
                inlines=(
                    TextInline(
                        node_id=f"{evidence.run_id}:fallback:leaf:0002",
                        text=notice_text,
                    ),
                ),
            ),
        )
        resolved_document_id = document_id or evidence.run_id
        document = AnswerDocument.create(
            document_id=resolved_document_id,
            revision=revision,
            visibility=visibility,
            blocks=blocks,
            plain_text=f"{text}\n\n{notice_text}",
        )
        graph = AttributionGraphSnapshot.create(
            graph_id=f"{resolved_document_id}:attribution:1",
            run_id=evidence.run_id,
            session_id=evidence.session_id,
            document_id=document.document_id,
            revision=document.revision,
            issues=(issue,),
        )
        return AttributedAnswer(document=document, attribution=graph)


def _repair_model_value_references(
    raw_markdown: str,
    *,
    snapshot: AttributionRunSnapshot,
) -> str:
    """Recover only unique current-run evidence references before compilation."""

    candidates = _contextual_value_candidates(snapshot)
    known_aliases = tuple(handle.alias for handle in snapshot.handles)
    display_by_alias = {
        handle.alias: handle.display_value for handle in snapshot.handles
    }
    quantity_candidates = _quantity_binding_candidates(snapshot)
    quantity_candidate_by_alias = {
        candidate.handle.alias: candidate
        for group in quantity_candidates.values()
        for candidate in group
    }
    scope_owners = _quantity_binding_scope_owners(quantity_candidates)

    def _scope_allows_alias(
        alias: str,
        *,
        line: str,
        require_scope: bool = False,
    ) -> bool:
        candidate = quantity_candidate_by_alias.get(alias)
        return candidate is not None and _quantity_binding_candidate_is_compatible(
            candidate,
            line=line,
            scope_owners=scope_owners,
            require_scope=require_scope,
        )

    def _scope_explicitly_conflicts(alias: str, *, line: str) -> bool:
        candidate = quantity_candidate_by_alias.get(alias)
        if candidate is None:
            return False
        if not _structured_scope_is_compatible(candidate, line=line):
            return True
        normalized_line = _normalize_scope_phrase(line)
        evidence_id = candidate.handle.evidence_id
        for facet, phrases in _quantity_binding_candidate_facets(candidate):
            if not phrases:
                continue
            if any(
                _scope_phrase_is_present(phrase, normalized_line)
                and evidence_id not in evidence_ids
                for phrase, evidence_ids in scope_owners[facet].items()
            ):
                return True
        return _candidate_temporal_conflicts_with_context(candidate, line)

    def _repair_marker(match: re.Match[str]) -> str:
        if match.group("kind").lower() != "value":
            return match.group(0)
        raw_aliases = tuple(
            alias.strip() for alias in match.group("ids").split(",") if alias.strip()
        )
        if len(raw_aliases) != 1:
            return match.group(0)
        alias = raw_aliases[0]
        if alias in known_aliases:
            local_context = _local_quantity_context(
                raw_markdown,
                start=match.start(),
                end=match.end(),
            )
            if _scope_explicitly_conflicts(alias, line=local_context):
                return display_by_alias[alias]
            return match.group(0)
        line = _line_containing(raw_markdown, match.start(), match.end())
        if _ALIAS_CANDIDATE_RE.fullmatch(alias) is not None:
            # A well-formed but unknown opaque handle is never guessed back to a
            # current-run identity. Finalization removes only the bad binding and
            # records a claim-local verification flag.
            return match.group(0)
        candidate = _resolve_contextual_value_candidate(candidates, line=line)
        contextual_alias = candidate.handle.alias if candidate is not None else None
        repaired_alias = (
            contextual_alias
            if contextual_alias is not None
            and _scope_allows_alias(contextual_alias, line=line)
            else None
        )
        return (
            value_anchor(repaired_alias)
            if repaired_alias is not None
            else match.group(0)
        )

    repaired = _MARKER_RE.sub(_repair_marker, raw_markdown)
    protected = _quantity_binding_protected_spans(repaired)
    replacements: list[tuple[int, int, str]] = []
    for match in _VALUE_PLACEHOLDER_RE.finditer(repaired):
        if any(
            match.start() < protected_end and match.end() > protected_start
            for protected_start, protected_end in protected
        ):
            continue
        line_start = repaired.rfind("\n", 0, match.start()) + 1
        line_end = repaired.find("\n", match.end())
        line_end = len(repaired) if line_end == -1 else line_end
        if not _looks_like_value_slot(
            prefix=repaired[line_start : match.start()],
            suffix=repaired[match.end() : line_end],
        ):
            continue
        line = repaired[line_start:line_end]
        candidate = _resolve_contextual_value_candidate(candidates, line=line)
        if candidate is not None and _scope_allows_alias(
            candidate.handle.alias,
            line=line,
        ):
            replacement_start, replacement_end = _placeholder_replacement_span(
                repaired,
                match=match,
                candidate=candidate,
                line_start=line_start,
                line_end=line_end,
            )
            replacements.append(
                (
                    replacement_start,
                    replacement_end,
                    value_anchor(candidate.handle.alias),
                )
            )
    for start, end, replacement in reversed(replacements):
        repaired = f"{repaired[:start]}{replacement}{repaired[end:]}"
    return repaired


def _looks_like_value_slot(*, prefix: str, suffix: str) -> bool:
    preceding = prefix.rstrip()
    following = suffix.lstrip()
    return bool(
        preceding.endswith((":", "\uFF1A", "|", "="))
        or _VALUE_CUE_RE.search(preceding)
        or _CURRENCY_VALUE_SLOT_RE.search(preceding)
        or following.startswith(("|", "%"))
    )


def _placeholder_replacement_span(
    text: str,
    *,
    match: re.Match[str],
    candidate: _ContextualValueCandidate,
    line_start: int,
    line_end: int,
) -> tuple[int, int]:
    start = match.start()
    end = match.end()
    unit = candidate.canonical_unit
    if len(unit) == 3 and unit.isalpha():
        prefix_match = re.search(
            rf"(?i)\b{re.escape(unit)}\s*$",
            text[line_start:start],
        )
        if prefix_match is not None:
            start = line_start + prefix_match.start()
        suffix_match = re.match(
            rf"(?i)\s*{re.escape(unit)}\b",
            text[end:line_end],
        )
        if suffix_match is not None:
            end += suffix_match.end()
    elif unit == "percent":
        suffix_match = re.match(r"\s*%", text[end:line_end])
        if suffix_match is not None:
            end += suffix_match.end()
    return start, end


def _contextual_value_candidates(
    snapshot: AttributionRunSnapshot,
) -> tuple[_ContextualValueCandidate, ...]:
    handle_by_id = {handle.evidence_id: handle for handle in snapshot.handles}
    candidates: list[_ContextualValueCandidate] = []
    for item in snapshot.evidence:
        handle = handle_by_id.get(item.evidence_id)
        if handle is None or item.quantity is None:
            continue
        raw_phrases = (
            item.label,
            item.quantity.entity_scope,
            item.quantity.temporal_scope,
            item.quantity.scenario_id,
            *(item.metadata.get(key) for key in _SCOPE_METADATA_KEYS),
        )
        phrases = tuple(
            dict.fromkeys(
                value.strip().casefold()
                for value in raw_phrases
                if isinstance(value, str)
                and len(value.strip()) >= 2
                and any(character.isalpha() for character in value)
            )
        )
        tokens = tuple(
            dict.fromkeys(
                token
                for phrase in phrases
                for token in _context_identity_tokens(phrase)
            )
        )
        if phrases:
            candidates.append(
                _ContextualValueCandidate(
                    handle=handle,
                    canonical_unit=normalize_visible_unit(
                        item.quantity.currency or item.quantity.canonical_unit
                    )
                    or item.quantity.canonical_unit,
                    identity_phrases=phrases,
                    identity_tokens=tokens,
                )
            )
    return tuple(candidates)


def _context_identity_tokens(value: str) -> tuple[str, ...]:
    return tuple(
        token
        for token in _CONTEXT_TOKEN_RE.findall(value.casefold())
        if len(token) >= 2 and token not in _GENERIC_CONTEXT_TOKENS
    )


def _resolve_contextual_value_candidate(
    candidates: tuple[_ContextualValueCandidate, ...],
    *,
    line: str,
) -> _ContextualValueCandidate | None:
    if not candidates:
        return None
    normalized_line = line.casefold()
    phrase_owners: defaultdict[str, set[str]] = defaultdict(set)
    token_owners: defaultdict[str, set[str]] = defaultdict(set)
    for candidate in candidates:
        for phrase in candidate.identity_phrases:
            phrase_owners[phrase].add(candidate.handle.evidence_id)
        for token in candidate.identity_tokens:
            token_owners[token].add(candidate.handle.evidence_id)

    scored: list[tuple[tuple[int, int], _ContextualValueCandidate]] = []
    for candidate in candidates:
        unique_phrase_hits = sum(
            phrase in normalized_line and len(phrase_owners[phrase]) == 1
            for phrase in candidate.identity_phrases
        )
        unique_token_hits = sum(
            token in normalized_line and len(token_owners[token]) == 1
            for token in candidate.identity_tokens
        )
        if unique_phrase_hits == 0 and unique_token_hits < 2:
            continue
        scored.append(((unique_phrase_hits, unique_token_hits), candidate))
    if not scored:
        return None
    best_score = max(score for score, _candidate in scored)
    best = tuple(candidate for score, candidate in scored if score == best_score)
    return best[0] if len(best) == 1 else None


def _line_containing(text: str, start: int, end: int) -> str:
    line_start = text.rfind("\n", 0, start) + 1
    line_end = text.find("\n", end)
    return text[line_start:] if line_end == -1 else text[line_start:line_end]


_TEMPORAL_INHERITANCE_BOUNDARY_RE = re.compile(
    r"(?:\.(?!\d)|[!?\u3002\uff01\uff1f\n;\uff1b])"
)


def _local_quantity_context(text: str, *, start: int, end: int) -> str:
    previous_boundaries = tuple(
        _LOCAL_QUANTITY_CONTEXT_BOUNDARY_RE.finditer(text, 0, start)
    )
    context_start = (
        previous_boundaries[-1].end() if previous_boundaries else 0
    )
    next_boundary = _LOCAL_QUANTITY_CONTEXT_BOUNDARY_RE.search(text, end)
    context_end = next_boundary.start() if next_boundary is not None else len(text)
    return text[context_start:context_end]


_TABLE_DELIMITER_CELL_RE = re.compile(r"^:?-{3,}:?$")
_TABLE_DERIVATION_HEADER_RE = re.compile(
    r"(?:change|delta|difference|growth|average|mean|"
    r"变动|变化|差额|增长|增幅|降幅|平均|均值)",
    re.IGNORECASE,
)
_COMPARISON_GROWTH_RE = re.compile(
    r"(?:growth|growth rate|increase rate|decrease rate|"
    r"增长率|增幅|降幅|同比|环比|增长|上升|下降)",
    re.IGNORECASE,
)
_COMPARISON_MEAN_RE = re.compile(
    r"(?:average|mean|平均|均值)",
    re.IGNORECASE,
)
_COMPARISON_CHANGE_RE = re.compile(
    r"(?:change|delta|difference|变动|变化|差额|增加|减少)",
    re.IGNORECASE,
)


def _comparison_derivation_hint(
    text: str,
) -> Literal["change", "growth", "mean"] | None:
    """Resolve the one deterministic comparison operation named by context."""

    if _COMPARISON_MEAN_RE.search(text):
        return "mean"
    if _COMPARISON_GROWTH_RE.search(text):
        return "growth"
    if _COMPARISON_CHANGE_RE.search(text):
        return "change"
    return None


def _table_quantity_context(
    text: str,
    *,
    start: int,
    end: int,
) -> str:
    """Return one cell together with its row and column headers."""

    lines = text.splitlines(keepends=True)
    line_offsets: list[int] = []
    offset = 0
    current_index: int | None = None
    for index, line in enumerate(lines):
        line_offsets.append(offset)
        if offset <= start < offset + len(line):
            current_index = index
        offset += len(line)
    if current_index is None:
        return ""
    current_line = lines[current_index].rstrip("\r\n")
    if "|" not in current_line:
        return ""

    delimiter_index: int | None = None
    for index in range(current_index - 1, -1, -1):
        candidate_line = lines[index].rstrip("\r\n")
        if "|" not in candidate_line:
            break
        cells = _markdown_table_cells(
            candidate_line,
            absolute_start=line_offsets[index],
        )
        if cells and all(
            _TABLE_DELIMITER_CELL_RE.fullmatch(cell[2].strip())
            for cell in cells
        ):
            delimiter_index = index
            break
    if delimiter_index is None or delimiter_index == 0:
        return ""

    header_cells = _markdown_table_cells(
        lines[delimiter_index - 1].rstrip("\r\n"),
        absolute_start=line_offsets[delimiter_index - 1],
    )
    row_cells = _markdown_table_cells(
        current_line,
        absolute_start=line_offsets[current_index],
    )
    if not header_cells or len(header_cells) != len(row_cells):
        return ""
    cell_index = next(
        (
            index
            for index, (cell_start, cell_end, _content) in enumerate(row_cells)
            if start < cell_end and end > cell_start
        ),
        None,
    )
    if cell_index is None:
        return ""
    parts = [
        header_cells[cell_index][2].strip(),
        row_cells[0][2].strip() if cell_index > 0 else "",
        row_cells[cell_index][2].strip(),
    ]
    return "\uff1b".join(part for part in parts if part)


def _markdown_table_cells(
    line: str,
    *,
    absolute_start: int,
) -> tuple[tuple[int, int, str], ...]:
    pipe_positions = [
        match.start()
        for match in re.finditer(r"(?<!\\)\|", line)
    ]
    if not pipe_positions:
        return ()
    boundaries = [-1, *pipe_positions, len(line)]
    cells: list[tuple[int, int, str]] = []
    for left, right in pairwise(boundaries):
        content_start = left + 1
        content_end = right
        content = line[content_start:content_end]
        if (left == -1 or right == len(line)) and not content.strip():
            continue
        cells.append(
            (
                absolute_start + content_start,
                absolute_start + content_end,
                content.replace(r"\|", "|"),
            )
        )
    return tuple(cells)


def _snapshot_reference_date(
    snapshot: AttributionRunSnapshot,
) -> date | None:
    """Return the one current-run live-tool ``as_of`` date, if it is unique."""

    dates: set[date] = set()
    for item in snapshot.evidence:
        if (
            item.origin_run_id != snapshot.run_id
            or item.tool_name == "user_input"
            or item.tool_name.startswith("dream_profile")
        ):
            continue
        raw_scope = item.metadata.get("scope_payload")
        if not isinstance(raw_scope, dict):
            continue
        raw_as_of = raw_scope.get("as_of")
        if not isinstance(raw_as_of, str):
            continue
        try:
            dates.add(date.fromisoformat(raw_as_of))
        except ValueError:
            continue
    return next(iter(dates)) if len(dates) == 1 else None


def _active_heading_contexts(text: str, *, position: int) -> tuple[str, ...]:
    """Return active Markdown headings from nearest section to document root."""

    active: dict[int, str] = {}
    fenced_spans = tuple(match.span() for match in _FENCED_CODE_RE.finditer(text))
    for match in _ATX_HEADING_RE.finditer(text, 0, position):
        if any(
            match.start() < span_end and match.end() > span_start
            for span_start, span_end in fenced_spans
        ):
            continue
        level = len(match.group("marks"))
        active = {
            heading_level: body
            for heading_level, body in active.items()
            if heading_level < level
        }
        active[level] = match.group("body")
    return tuple(active[level] for level in sorted(active, reverse=True))


def _leading_report_context(text: str, *, position: int) -> str:
    """Return an isolated leading report title that governs later prose."""

    match = _LEADING_REPORT_CONTEXT_RE.match(text)
    if match is None or position < match.end():
        return ""
    return match.group("body").strip()


def _context_mentions_known_temporal_scope(
    context: str,
    *,
    scope_owners: dict[str, dict[str, frozenset[str]]],
) -> bool:
    normalized = _normalize_scope_phrase(context)
    return any(
        _scope_phrase_is_present(phrase, normalized)
        for phrase in scope_owners["temporal"]
    )


def _scope_phrase_last_position(phrase: str, normalized_text: str) -> int | None:
    normalized_phrase = _normalize_scope_phrase(phrase)
    if not normalized_phrase:
        return None
    if re.search(r"[a-z0-9]", normalized_phrase):
        matches = tuple(
            re.finditer(
                rf"(?<![a-z0-9]){re.escape(normalized_phrase)}(?![a-z0-9])",
                normalized_text,
            )
        )
        return matches[-1].start() if matches else None
    position = normalized_text.rfind(normalized_phrase)
    return position if position >= 0 else None


def _nearest_preceding_temporal_context(
    text: str,
    *,
    position: int,
    scope_owners: Mapping[str, Mapping[str, frozenset[str]]],
) -> str:
    sentence_start = 0
    for boundary in _TEMPORAL_INHERITANCE_BOUNDARY_RE.finditer(text, 0, position):
        sentence_start = boundary.end()
    prefix = _normalize_scope_phrase(text[sentence_start:position])
    best: tuple[int, int, str] | None = None
    for phrase in scope_owners.get("temporal", {}):
        phrase_position = _scope_phrase_last_position(phrase, prefix)
        if phrase_position is None:
            continue
        candidate = (phrase_position, len(_normalize_scope_phrase(phrase)), phrase)
        if best is None or candidate[:2] > best[:2]:
            best = candidate
    return best[2] if best is not None else ""


def _inherited_temporal_context(
    text: str,
    *,
    position: int,
    local_context: str,
    scope_owners: dict[str, dict[str, frozenset[str]]],
) -> str:
    """Apply local > preceding > heading/title time without inventing fact time."""

    if _context_mentions_known_temporal_scope(
        local_context,
        scope_owners=scope_owners,
    ):
        return local_context
    nearest_temporal_context = _nearest_preceding_temporal_context(
        text,
        position=position,
        scope_owners=scope_owners,
    )
    if nearest_temporal_context:
        return nearest_temporal_context
    for heading_context in _active_heading_contexts(text, position=position):
        if _context_mentions_known_temporal_scope(
            heading_context,
            scope_owners=scope_owners,
        ):
            return heading_context
    report_context = _leading_report_context(text, position=position)
    if report_context and _context_mentions_known_temporal_scope(
        report_context,
        scope_owners=scope_owners,
    ):
        return report_context
    # A run reference date may resolve relative producer aliases such as
    # "today"; it is not a universal fact period for earlier evidence.
    return ""


def _quantity_binding_key(
    visible: ParsedVisibleQuantity,
) -> tuple[Decimal, str]:
    unit = normalize_visible_unit(visible.unit)
    return (visible.decimal_value, unit or "count")


def _structured_quantity_context_is_singular(
    context: str,
    *,
    candidates_by_key: dict[
        tuple[Decimal, str],
        tuple[_QuantityBindingCandidate, ...],
    ],
) -> bool:
    if not _structured_scope_qualifiers(context):
        return True
    candidate_quantity_count = sum(
        bool(candidates_by_key.get(_quantity_binding_key(visible)))
        for visible in parse_visible_quantities(context)
    )
    return candidate_quantity_count == 1


def _bind_unique_snapshot_quantities(
    raw_markdown: str,
    *,
    snapshot: AttributionRunSnapshot,
) -> str:
    """Repair provider authoring against the existing evidence snapshot.

    Only canonical identity or a producer-declared presentation, an explicit
    unit, and exact scope may create a value marker. Ambiguous values remain
    ordinary text and flow through the existing confidence policy.
    """

    candidates_by_key = _quantity_binding_candidates(snapshot)
    scope_owners = _quantity_binding_scope_owners(candidates_by_key)
    protected = _quantity_binding_protected_spans(raw_markdown)
    replacements: list[tuple[int, int, str]] = []
    for visible in parse_visible_quantities(raw_markdown):
        if any(
            visible.start < protected_end and visible.end > protected_start
            for protected_start, protected_end in protected
        ):
            continue
        candidates = candidates_by_key.get(_quantity_binding_key(visible), ())
        if not candidates:
            continue
        context = _table_quantity_context(
            raw_markdown,
            start=visible.start,
            end=visible.end,
        ) or _local_quantity_context(
            raw_markdown,
            start=visible.start,
            end=visible.end,
        )
        inherited_temporal_context = _inherited_temporal_context(
            raw_markdown,
            position=visible.start,
            local_context=context,
            scope_owners=scope_owners,
        )
        if (
            not _structured_quantity_context_is_singular(
                context,
                candidates_by_key=candidates_by_key,
            )
            and len(
                {
                    _quantity_binding_candidate_semantic_key(candidate)
                    for candidate in candidates
                }
            )
            != 1
        ):
            # A table row may intentionally contain several producer values.
            # Bind each one only when its exact value/unit still resolves to a
            # single semantic producer identity. Duplicate amounts owned by
            # different records remain visible and flagged.
            continue
        candidate = _resolve_quantity_binding_candidate(
            candidates,
            line=context,
            inherited_temporal_context=inherited_temporal_context,
            scope_owners=scope_owners,
        )
        if candidate is not None:
            replacements.append(
                (
                    visible.start,
                    visible.end,
                    value_anchor(candidate.handle.alias),
                )
            )

    repaired = raw_markdown
    for start, end, replacement in reversed(replacements):
        repaired = f"{repaired[:start]}{replacement}{repaired[end:]}"
    return repaired


def _record_field_match_span(
    line: str,
    *,
    field: EvidenceRecordField,
    global_line_start: int,
    protected_spans: tuple[tuple[int, int], ...],
) -> tuple[int, int] | None:
    """Return one exact producer-field occurrence, otherwise abstain."""

    item = field.evidence
    local_spans: set[tuple[int, int]] = set()
    if item.quantity is not None:
        canonical_unit = normalize_visible_unit(item.quantity.canonical_unit)
        for visible in parse_visible_quantities(line):
            visible_unit = normalize_visible_unit(visible.unit)
            if (visible_unit or "count") != (canonical_unit or "count"):
                continue
            if visible.decimal_value == item.quantity.decimal_value or any(
                presentation.canonical_unit == item.quantity.canonical_unit
                and presentation.display_decimal == visible.decimal_value
                for presentation in item.presentations
            ):
                local_spans.add((visible.start, visible.end))
    elif item.literal is not None:
        literal_values = tuple(
            dict.fromkeys(
                value
                for value in (item.display_value, item.literal.lexical_value)
                if value
            )
        )
        for value in literal_values:
            local_spans.update(
                match.span() for match in re.finditer(re.escape(value), line)
            )

    unprotected = tuple(
        span
        for span in local_spans
        if not any(
            global_line_start + span[0] < protected_end
            and global_line_start + span[1] > protected_start
            for protected_start, protected_end in protected_spans
        )
    )
    return unprotected[0] if len(unprotected) == 1 else None


def _bind_unique_snapshot_record_fields(
    raw_markdown: str,
    *,
    snapshot: AttributionRunSnapshot,
) -> str:
    """Bind producer-record fields in ordinary Markdown without a terminal IR.

    A line must uniquely identify one current-run producer record through at
    least two exact child fields. Ambiguous or partially transformed rows stay
    visible and flow to claim-local verification flags.
    """

    records = EvidenceRecordIndex.from_snapshot(snapshot).records
    if not records:
        return raw_markdown

    protected_spans = _quantity_binding_protected_spans(raw_markdown)
    replacements: list[tuple[int, int, str]] = []
    line_start = 0
    for raw_line in raw_markdown.splitlines(keepends=True):
        line = raw_line.rstrip("\r\n")
        if not line:
            line_start += len(raw_line)
            continue
        candidates: list[
            tuple[int, tuple[tuple[EvidenceRecordField, tuple[int, int]], ...]]
        ] = []
        for record in records:
            matches = tuple(
                (field, span)
                for field in record.fields
                if (
                    span := _record_field_match_span(
                        line,
                        field=field,
                        global_line_start=line_start,
                        protected_spans=protected_spans,
                    )
                )
                is not None
            )
            spans = tuple(span for _field, span in matches)
            spans_are_distinct = len(set(spans)) == len(spans)
            spans_do_not_overlap = all(
                left_end <= right_start or right_end <= left_start
                for index, (left_start, left_end) in enumerate(spans)
                for right_start, right_end in spans[index + 1 :]
            )
            if len(matches) >= 2 and spans_are_distinct and spans_do_not_overlap:
                candidates.append((len(matches), matches))
        if candidates:
            best_score = max(score for score, _matches in candidates)
            best = tuple(
                matches
                for score, matches in candidates
                if score == best_score
            )
            selected: tuple[
                tuple[EvidenceRecordField, tuple[int, int]], ...
            ] = ()
            if len(best) == 1:
                selected = best[0]
            else:
                combined = tuple(match for matches in best for match in matches)
                combined_spans = tuple(span for _field, span in combined)
                if len(set(combined_spans)) == len(combined_spans) and all(
                    left_end <= right_start or right_end <= left_start
                    for index, (left_start, left_end) in enumerate(combined_spans)
                    for right_start, right_end in combined_spans[index + 1 :]
                ):
                    # Multiple complete producer records may intentionally share
                    # one row. Their fields are independently bindable only
                    # when every matched surface is disjoint.
                    selected = combined
            if selected:
                for field, (start, end) in selected:
                    replacements.append(
                        (
                            line_start + start,
                            line_start + end,
                            value_anchor(field.handle.alias),
                        )
                    )
        line_start += len(raw_line)

    repaired = raw_markdown
    for start, end, replacement in sorted(
        replacements,
        key=lambda item: (item[0], item[1]),
        reverse=True,
    ):
        repaired = f"{repaired[:start]}{replacement}{repaired[end:]}"
    return repaired


def _quantity_binding_candidates(
    snapshot: AttributionRunSnapshot,
) -> dict[tuple[Decimal, str], tuple[_QuantityBindingCandidate, ...]]:
    handle_by_id = {handle.evidence_id: handle for handle in snapshot.handles}
    reference_date = _snapshot_reference_date(snapshot)
    grouped: defaultdict[tuple[Decimal, str], list[_QuantityBindingCandidate]] = (
        defaultdict(list)
    )
    for item in snapshot.evidence:
        quantity = item.quantity
        handle = handle_by_id.get(item.evidence_id)
        if quantity is None or handle is None:
            continue
        expected_unit = normalize_visible_unit(
            quantity.currency or quantity.canonical_unit
        )
        if expected_unit is None:
            continue
        parsed_display = parse_visible_quantities(item.display_value)
        if len(parsed_display) != 1:
            continue
        visible = parsed_display[0]
        visible_unit = normalize_visible_unit(visible.unit)
        if (
            visible_unit != expected_unit
            and not (
                visible.unit is None
                and quantity.dimension in {"count", "ratio", "scalar"}
            )
        ):
            continue
        declared_display_values = {
            presentation.display_decimal
            for presentation in item.presentations
            if presentation.canonical_unit == quantity.canonical_unit
        }
        if (
            visible.decimal_value != quantity.decimal_value
            and visible.decimal_value not in declared_display_values
        ):
            continue
        source_authority = _quantity_binding_source_authority(
            item,
            current_run_id=snapshot.run_id,
        )
        semantic_identity = _quantity_binding_typed_semantic_identity(item)
        candidate_values = [
            (quantity.decimal_value, None),
            *(
                (
                    presentation.display_decimal,
                    presentation.transform_id,
                )
                for presentation in item.presentations
                if presentation.canonical_unit == quantity.canonical_unit
            ),
        ]
        seen_candidate_values: set[tuple[Decimal, str | None]] = set()
        identity_phrases = _quantity_binding_identity_phrases(item)
        for candidate_value, transform_id in candidate_values:
            candidate_identity = (candidate_value, transform_id)
            if candidate_identity in seen_candidate_values:
                continue
            seen_candidate_values.add(candidate_identity)
            grouped[(candidate_value, expected_unit)].append(
                _QuantityBindingCandidate(
                    handle=handle,
                    source_priority=_quantity_binding_source_priority(
                        item,
                        current_run_id=snapshot.run_id,
                    ),
                    source_authority=source_authority,
                    semantic_identity=semantic_identity,
                    presentation_transform_id=transform_id,
                    reference_date=reference_date,
                    temporal_scope=quantity.temporal_scope,
                    field_tokens=_quantity_binding_field_tokens(item),
                    entity_tokens=_quantity_binding_scope_tokens(
                        item,
                        facet="entity",
                        reference_date=reference_date,
                    ),
                    temporal_tokens=_quantity_binding_scope_tokens(
                        item,
                        facet="temporal",
                        reference_date=reference_date,
                    ),
                    scenario_tokens=_quantity_binding_scope_tokens(
                        item,
                        facet="scenario",
                        reference_date=reference_date,
                    ),
                    measure_tokens=_quantity_binding_scope_tokens(
                        item,
                        facet="measure",
                        reference_date=reference_date,
                    ),
                    aggregation_tokens=_quantity_binding_scope_tokens(
                        item,
                        facet="aggregation",
                        reference_date=reference_date,
                    ),
                    identity_phrases=identity_phrases,
                    identity_tokens=tuple(
                        dict.fromkeys(
                            token
                            for phrase in identity_phrases
                            for token in _quantity_identity_tokens(phrase)
                        )
                    ),
                )
            )
    return {key: tuple(value) for key, value in grouped.items()}


def _quantity_binding_source_priority(
    item: EvidenceItem,
    *,
    current_run_id: str,
) -> int:
    """Prefer current-run sources without treating equality as provenance."""

    authority = _quantity_binding_source_authority(
        item,
        current_run_id=current_run_id,
    )
    return {
        "parametric_unattributed": 0,
        "historical_profile": 1,
        "user_current_turn": 2,
        "current_run_live": 3,
        "current_run_derivation": 4,
    }.get(authority, 0)


def _quantity_binding_source_authority(
    item: EvidenceItem,
    *,
    current_run_id: str,
) -> str:
    # Authority is run-relative. An immutable item keeps the authority it had
    # when produced, but replaying it into a later run must not let it compete
    # with evidence produced for the current request.
    if item.origin_run_id != current_run_id:
        return "historical_profile"
    if item.source_authority is not None:
        return item.source_authority
    if item.tool_name.startswith("dream_profile"):
        return "historical_profile"
    if item.tool_name == "user_input":
        return "user_current_turn"
    if item.kind == "calculation":
        return "current_run_derivation"
    return "current_run_live"


def _quantity_binding_typed_semantic_identity(
    item: EvidenceItem,
) -> tuple[str, ...] | None:
    quantity = item.quantity
    if quantity is None or quantity.semantic_key is None:
        return None
    key = quantity.semantic_key
    return (
        key.metric_id,
        key.entity_id or "",
        key.period_id or "",
        key.aggregation or "",
        key.scenario_id or "",
        key.canonical_unit,
    )


def _quantity_binding_field_tokens(item: EvidenceItem) -> tuple[str, ...]:
    semantic = item.quantity.semantic_key if item.quantity is not None else None
    raw_values = (
        item.locator,
        item.metadata.get("field"),
        item.metadata.get("metric_id"),
        semantic.metric_id if semantic is not None else None,
    )
    return tuple(
        dict.fromkeys(
            _normalize_scope_phrase(value)
            for value in raw_values
            if isinstance(value, str) and value.strip()
        )
    )


def _quantity_binding_identity_phrases(item: EvidenceItem) -> tuple[str, ...]:
    raw_values: list[object] = [
        item.label,
        *(item.metadata.get(key) for key in _SCOPE_METADATA_KEYS),
    ]
    return tuple(
        dict.fromkeys(
            _normalize_scope_phrase(value)
            for value in raw_values
            if isinstance(value, str) and len(value.strip()) >= 2
        )
    )


def _producer_temporal_aliases(item) -> tuple[str, ...]:
    raw_values: list[object] = [item.label]
    for key in ("date", "due_date", "period_end_date", "as_of"):
        raw_values.append(item.metadata.get(key))

    aliases: list[str] = []
    for raw_value in raw_values:
        if not isinstance(raw_value, str):
            continue
        aliases.extend(
            match.group(0)
            for match in re.finditer(
                r"\b(?:19|20)\d{2}-\d{1,2}-\d{1,2}\b",
                raw_value,
            )
        )
    return tuple(dict.fromkeys(aliases))


def _quantity_binding_scope_tokens(
    item: EvidenceItem,
    *,
    facet: Literal["entity", "temporal", "scenario", "measure", "aggregation"],
    reference_date: date | None,
) -> tuple[str, ...]:
    quantity = item.quantity
    if quantity is None:
        return ()
    semantic = quantity.semantic_key
    if facet == "entity":
        raw_values = [
            quantity.entity_scope,
            semantic.entity_id if semantic is not None else None,
            *(item.metadata.get(key) for key in _SCOPE_METADATA_KEYS),
        ]
    elif facet == "temporal":
        raw_values = [
            quantity.temporal_scope,
            semantic.period_id if semantic is not None else None,
            *_producer_temporal_aliases(item),
        ]
    elif facet == "scenario":
        raw_values = [
            quantity.scenario_id,
            semantic.scenario_id if semantic is not None else None,
        ]
    elif facet == "measure":
        raw_values = [
            quantity.measure,
            semantic.metric_id if semantic is not None else None,
            item.metadata.get("field"),
            item.metadata.get("metric_id"),
        ]
        if quantity.measure is not None:
            raw_values.append(item.label)
    else:
        raw_values = [
            quantity.aggregation,
            semantic.aggregation if semantic is not None else None,
        ]
    phrases: list[str] = []
    for value in raw_values:
        if not isinstance(value, str) or len(value.strip()) < 2:
            continue
        if (
            facet == "entity"
            and _entity_scope_is_model_identifier(value)
        ):
            continue
        phrases.extend(
            _scope_phrase_variants(
                value,
                facet=facet,
                reference_date=reference_date,
            )
        )
    return tuple(dict.fromkeys(phrases))


def _scope_phrase_variants(
    value: str,
    *,
    facet: Literal["entity", "temporal", "scenario", "measure", "aggregation"],
    reference_date: date | None = None,
) -> tuple[str, ...]:
    normalized = _normalize_scope_phrase(value)
    variants = [normalized]
    if facet == "temporal":
        date_range = re.fullmatch(
            r"(?P<start>(?:19|20)\d{2}-(?:0[1-9]|1[0-2])-"
            r"(?:0[1-9]|[12]\d|3[01]))/"
            r"(?P<end>(?:19|20)\d{2}-(?:0[1-9]|1[0-2])-"
            r"(?:0[1-9]|[12]\d|3[01]))",
            value.strip(),
        )
        if date_range is not None:
            try:
                start = date.fromisoformat(date_range.group("start"))
                end = date.fromisoformat(date_range.group("end"))
            except ValueError:
                pass
            else:
                variants.extend(_natural_date_range_variants(start, end))
        full_date = re.fullmatch(
            r"(?:19|20)\d{2}-(?:0[1-9]|1[0-2])-"
            r"(?:0[1-9]|[12]\d|3[01])",
            value.strip(),
        )
        if full_date is not None:
            try:
                parsed_date = date.fromisoformat(value.strip())
            except ValueError:
                pass
            else:
                variants.extend(
                    _natural_date_variants(
                        parsed_date,
                        reference_date=reference_date,
                    )
                )
        year_month = re.fullmatch(
            r"(?P<year>(?:19|20)\d{2})-(?P<month>0?[1-9]|1[0-2])",
            value.strip(),
        )
        if year_month is not None:
            year = year_month.group("year")
            month = int(year_month.group("month"))
            full_name, short_name = _MONTH_SCOPE_NAMES[month - 1]
            chinese_name = _CHINESE_MONTH_SCOPE_NAMES[month - 1]
            variants.extend(
                (
                    f"{full_name} {year}",
                    f"{short_name} {year}",
                    f"{year} {full_name}",
                    f"{year} {short_name}",
                    f"{year}年{month}月",
                    f"{year} 年 {month} 月",
                )
            )
            if reference_date is not None and int(year) == reference_date.year:
                variants.extend(
                    (
                        f"{month}月",
                        f"{month}月份",
                        f"{month} 月",
                        f"{month} 月份",
                        chinese_name,
                        f"{chinese_name}份",
                    )
                )
                if month == reference_date.month:
                    variants.extend(
                        ("this month", "current month", "本月", "当月", "當月")
                    )
    return tuple(
        dict.fromkeys(
            _normalize_scope_phrase(variant)
            for variant in variants
            if variant
        )
    )


def _natural_date_variants(
    value: date,
    *,
    reference_date: date | None = None,
) -> tuple[str, ...]:
    full_name, short_name = _MONTH_SCOPE_NAMES[value.month - 1]
    day = value.day
    year = value.year
    variants = [
        f"{full_name} {day}, {year}",
        f"{full_name} {day} {year}",
        f"{short_name} {day}, {year}",
        f"{short_name} {day} {year}",
        f"{day} {full_name} {year}",
        f"{day} {short_name} {year}",
        f"{year}年{value.month}月{day}日",
        f"{year}年{value.month}月{day}号",
        f"{year} 年 {value.month} 月 {day} 日",
        f"{year} 年 {value.month} 月 {day} 号",
    ]
    if reference_date is not None and value.year == reference_date.year:
        variants.extend(
            (
                f"{full_name} {day}",
                f"{short_name} {day}",
                f"{value.month}月{day}日",
                f"{value.month}月{day}号",
                f"{value.month} 月 {day} 日",
                f"{value.month} 月 {day} 号",
                f"{value.month}/{day}",
            )
        )
        if value == reference_date:
            variants.extend(("today", "今日", "今天"))
    return tuple(variants)


def _natural_date_range_variants(start: date, end: date) -> tuple[str, ...]:
    start_full, start_short = _MONTH_SCOPE_NAMES[start.month - 1]
    end_full, end_short = _MONTH_SCOPE_NAMES[end.month - 1]
    if start.year == end.year:
        year = end.year
        variants = [
            f"{start_full} {start.day} to {end_full} {end.day}, {year}",
            f"{start_short} {start.day} to {end_short} {end.day}, {year}",
            f"{start_full} {start.day} through {end_full} {end.day}, {year}",
            f"{start_full} {start.day} - {end_full} {end.day}, {year}",
            f"{start_full} {start.day}\u2013{end_full} {end.day}, {year}",
            (
                f"{start_full} {start.day} to {end.day}, {year}"
                if start.month == end.month
                else ""
            ),
            (
                f"{start_full} {start.day}\u2013{end.day}, {year}"
                if start.month == end.month
                else ""
            ),
            (
                f"{year}年{start.month}月{start.day}日至"
                f"{end.month}月{end.day}日"
            ),
        ]
        quarter = _calendar_quarter_for_range(start, end)
        if quarter is not None:
            variants.extend(
                (
                    f"Q{quarter} {year}",
                    f"{year} Q{quarter}",
                    f"{year}年Q{quarter}",
                    f"{year}年第{quarter}季度",
                    f"第{quarter}季度",
                    f"{quarter}季度",
                    f"Q{quarter}",
                )
            )
        return tuple(variants)
    return (
        (
            f"{start_full} {start.day}, {start.year} to "
            f"{end_full} {end.day}, {end.year}"
        ),
        (
            f"{start_short} {start.day}, {start.year} to "
            f"{end_short} {end.day}, {end.year}"
        ),
        (
            f"{start.year}年{start.month}月{start.day}日至"
            f"{end.year}年{end.month}月{end.day}日"
        ),
    )


def _calendar_quarter_for_range(start: date, end: date) -> int | None:
    quarter = (start.month - 1) // 3 + 1
    expected_start_month = (quarter - 1) * 3 + 1
    expected_end_month = expected_start_month + 2
    if (
        start.month != expected_start_month
        or start.day != 1
        or end.month != expected_end_month
        or end.day != monthrange(end.year, end.month)[1]
    ):
        return None
    return quarter


def _entity_scope_is_model_identifier(value: str) -> bool:
    stripped = value.strip()
    normalized = stripped.casefold()
    return bool(
        normalized in _GENERIC_ENTITY_SCOPES
        or ":" in stripped
        or re.fullmatch(r"[a-z0-9]+(?:_[a-z0-9]+)+", normalized)
        or re.fullmatch(
            r"[0-9a-f]{8}-[0-9a-f]{4}-[1-5][0-9a-f]{3}-"
            r"[89ab][0-9a-f]{3}-[0-9a-f]{12}",
            normalized,
        )
    )


def _normalize_scope_phrase(value: str) -> str:
    normalized = " ".join(value.strip().casefold().replace("_", " ").split())
    return _CJK_LATIN_BOUNDARY_SPACE_RE.sub("", normalized)


def _quantity_identity_tokens(value: str) -> tuple[str, ...]:
    tokens: list[str] = []
    for raw_token in _CONTEXT_TOKEN_RE.findall(value.casefold()):
        if len(raw_token) < 2 or raw_token in _QUANTITY_IDENTITY_STOPWORDS:
            continue
        token = _QUANTITY_IDENTITY_CANONICAL_TOKENS.get(raw_token, raw_token)
        if token not in tokens:
            tokens.append(token)
    return tuple(tokens)


def _scope_phrase_is_present(phrase: str, normalized_line: str) -> bool:
    if not phrase:
        return False
    if any(character.isascii() and character.isalnum() for character in phrase):
        leading_boundary = (
            r"(?<![A-Za-z0-9])"
            if phrase[0].isascii() and phrase[0].isalnum()
            else ""
        )
        trailing_boundary = (
            r"(?![A-Za-z0-9])"
            if phrase[-1].isascii() and phrase[-1].isalnum()
            else ""
        )
        trailing_scope_guard = (
            r"(?!-\d)"
            if re.fullmatch(r"(?:19|20)\d{2}-(?:0?[1-9]|1[0-2])", phrase)
            else ""
        )
        return (
            re.search(
                rf"{leading_boundary}{re.escape(phrase)}"
                rf"{trailing_boundary}{trailing_scope_guard}",
                normalized_line,
            )
            is not None
        )
    return phrase in normalized_line


def _quantity_binding_candidate_facets(
    candidate: _QuantityBindingCandidate,
) -> tuple[tuple[str, tuple[str, ...]], ...]:
    return (
        ("entity", candidate.entity_tokens),
        ("temporal", candidate.temporal_tokens),
        ("scenario", candidate.scenario_tokens),
        ("measure", candidate.measure_tokens),
        ("aggregation", candidate.aggregation_tokens),
    )


def _structured_scope_qualifiers(
    line: str,
) -> dict[str, tuple[str, ...]]:
    values: defaultdict[str, list[str]] = defaultdict(list)
    for match in _STRUCTURED_SCOPE_QUALIFIER_RE.finditer(line):
        values[match.group("key").casefold()].append(
            _normalize_scope_phrase(match.group("value"))
        )
    return {key: tuple(items) for key, items in values.items()}


def _structured_scope_is_compatible(
    candidate: _QuantityBindingCandidate,
    *,
    line: str,
) -> bool:
    qualifiers = _structured_scope_qualifiers(line)
    if not qualifiers:
        return True
    candidate_values = {
        "field": candidate.field_tokens,
        "time": candidate.temporal_tokens,
        "entity": candidate.entity_tokens,
        "measure": candidate.measure_tokens,
        "aggregation": candidate.aggregation_tokens,
        "scenario": candidate.scenario_tokens,
    }
    return all(
        candidate_values[key]
        and all(value in candidate_values[key] for value in values)
        for key, values in qualifiers.items()
    )


def _quantity_binding_scope_owners(
    candidates_by_key: dict[
        tuple[Decimal, str],
        tuple[_QuantityBindingCandidate, ...],
    ],
) -> dict[str, dict[str, frozenset[str]]]:
    owners: dict[str, defaultdict[str, set[str]]] = {
        facet: defaultdict(set)
        for facet in (
            "entity",
            "temporal",
            "scenario",
            "measure",
            "aggregation",
        )
    }
    for candidates in candidates_by_key.values():
        for candidate in candidates:
            evidence_id = candidate.handle.evidence_id
            for facet, phrases in _quantity_binding_candidate_facets(candidate):
                for phrase in phrases:
                    owners[facet][phrase].add(evidence_id)
    return {
        facet: {
            phrase: frozenset(evidence_ids)
            for phrase, evidence_ids in phrase_owners.items()
        }
        for facet, phrase_owners in owners.items()
    }


def _quantity_binding_candidate_is_compatible(
    candidate: _QuantityBindingCandidate,
    *,
    line: str,
    scope_owners: dict[str, dict[str, frozenset[str]]],
    require_scope: bool,
) -> bool:
    return (
        _quantity_binding_candidate_match_score(
            candidate,
            line=line,
            scope_owners=scope_owners,
            require_scope=require_scope,
        )
        is not None
    )


def _safe_scope_date(year: int, month: int, day: int) -> date | None:
    try:
        return date(year, month, day)
    except ValueError:
        return None


def _temporal_scope_bounds(scope: str | None) -> tuple[date, date] | None:
    if not scope:
        return None
    normalized = scope.strip()
    full_date = re.fullmatch(r"(\d{4})-(\d{1,2})-(\d{1,2})", normalized)
    if full_date:
        parsed = _safe_scope_date(*(int(part) for part in full_date.groups()))
        return (parsed, parsed) if parsed is not None else None

    date_range = re.fullmatch(
        r"(\d{4})-(\d{1,2})-(\d{1,2})/(\d{4})-(\d{1,2})-(\d{1,2})",
        normalized,
    )
    if date_range:
        parts = tuple(int(part) for part in date_range.groups())
        start = _safe_scope_date(*parts[:3])
        end = _safe_scope_date(*parts[3:])
        if start is not None and end is not None and start <= end:
            return start, end
        return None

    month_scope = re.fullmatch(r"(\d{4})-(\d{1,2})", normalized)
    if not month_scope:
        return None
    year, month = (int(part) for part in month_scope.groups())
    start = _safe_scope_date(year, month, 1)
    if start is None:
        return None
    next_month = (
        date(year + 1, 1, 1)
        if month == 12
        else date(year, month + 1, 1)
    )
    return start, date.fromordinal(next_month.toordinal() - 1)


def _temporal_context_dates(
    context: str,
    *,
    reference_date: date | None,
) -> tuple[date, ...]:
    normalized = _normalize_scope_phrase(context)
    dates: list[date] = []

    def add(year: int, month: int, day: int) -> None:
        parsed = _safe_scope_date(year, month, day)
        if parsed is not None and parsed not in dates:
            dates.append(parsed)

    for match in re.finditer(r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b", normalized):
        add(*(int(part) for part in match.groups()))
    for match in re.finditer(
        r"(\d{4})年(\d{1,2})月(\d{1,2})(?:日|号)",
        normalized,
    ):
        add(*(int(part) for part in match.groups()))
    for match in re.finditer(
        rf"\b({_ENGLISH_MONTH_PATTERN})\s+(\d{{1,2}})\s*"
        rf"(?:to|through|-|\u2013)\s*"
        rf"(?:({_ENGLISH_MONTH_PATTERN})\s+)?"
        r"(\d{1,2}),?\s+(\d{4})\b",
        normalized,
    ):
        start_month_name, start_day, end_month_name, end_day, year = match.groups()
        start_month = _ENGLISH_MONTH_NUMBER[start_month_name]
        end_month = _ENGLISH_MONTH_NUMBER[end_month_name or start_month_name]
        add(int(year), start_month, int(start_day))
        add(int(year), end_month, int(end_day))
    for match in re.finditer(
        rf"\b({_ENGLISH_MONTH_PATTERN})\s+(\d{{1,2}}),?\s+(\d{{4}})\b",
        normalized,
    ):
        month_name, day, year = match.groups()
        add(int(year), _ENGLISH_MONTH_NUMBER[month_name], int(day))
    for match in re.finditer(
        rf"\b(\d{{1,2}})\s+({_ENGLISH_MONTH_PATTERN})\s+(\d{{4}})\b",
        normalized,
    ):
        day, month_name, year = match.groups()
        add(int(year), _ENGLISH_MONTH_NUMBER[month_name], int(day))
    if reference_date is not None:
        if any(token in normalized for token in ("today", "今日", "今天")):
            add(reference_date.year, reference_date.month, reference_date.day)
        for match in re.finditer(
            r"(?<!\d)(\d{1,2})月(\d{1,2})(?:日|号)",
            normalized,
        ):
            add(reference_date.year, *(int(part) for part in match.groups()))
        for match in re.finditer(
            r"(?<![\d/])(\d{1,2})/(\d{1,2})(?![/\d])",
            normalized,
        ):
            add(reference_date.year, *(int(part) for part in match.groups()))
    return tuple(dates)


def _temporal_context_months(
    context: str,
    *,
    reference_date: date | None,
) -> tuple[tuple[int, int], ...]:
    normalized = _normalize_scope_phrase(context)
    months: list[tuple[int, int]] = []

    def add(year: int, month: int) -> None:
        value = (year, month)
        if 1 <= month <= 12 and value not in months:
            months.append(value)

    for match in re.finditer(r"\b(\d{4})-(\d{1,2})(?:-\d{1,2})?\b", normalized):
        add(*(int(part) for part in match.groups()))
    if reference_date is not None:
        if any(token in normalized for token in ("本月", "当月", "當月")):
            add(reference_date.year, reference_date.month)
        for match in re.finditer(r"(?<!\d)(\d{1,2})月", normalized):
            add(reference_date.year, int(match.group(1)))
        chinese_months = {
            "一月": 1,
            "二月": 2,
            "三月": 3,
            "四月": 4,
            "五月": 5,
            "六月": 6,
            "七月": 7,
            "八月": 8,
            "九月": 9,
            "十月": 10,
            "十一月": 11,
            "十二月": 12,
        }
        for token, month in chinese_months.items():
            if token in normalized:
                add(reference_date.year, month)
    return tuple(months)


def _candidate_temporal_matches_context(
    candidate: _QuantityBindingCandidate,
    context: str,
) -> bool:
    bounds = _temporal_scope_bounds(candidate.temporal_scope)
    if bounds is None or not context:
        return False
    start, end = bounds
    if any(
        start <= value <= end
        for value in _temporal_context_dates(
            context,
            reference_date=candidate.reference_date,
        )
    ):
        return True
    for year, month in _temporal_context_months(
        context,
        reference_date=candidate.reference_date,
    ):
        month_start = date(year, month, 1)
        next_month = (
            date(year + 1, 1, 1)
            if month == 12
            else date(year, month + 1, 1)
        )
        month_end = date.fromordinal(next_month.toordinal() - 1)
        if month_start <= end and start <= month_end:
            return True
    return False


def _candidate_temporal_conflicts_with_context(
    candidate: _QuantityBindingCandidate,
    context: str,
) -> bool:
    if _temporal_scope_bounds(candidate.temporal_scope) is None or not context:
        return False
    has_explicit_temporal_context = bool(
        _temporal_context_dates(
            context,
            reference_date=candidate.reference_date,
        )
        or _temporal_context_months(
            context,
            reference_date=candidate.reference_date,
        )
    )
    return has_explicit_temporal_context and not _candidate_temporal_matches_context(
        candidate,
        context,
    )


def _quantity_binding_candidate_match_score(
    candidate: _QuantityBindingCandidate,
    *,
    line: str,
    inherited_temporal_context: str = "",
    scope_owners: dict[str, dict[str, frozenset[str]]],
    require_scope: bool,
) -> tuple[int, int, int, int, int] | None:
    normalized_line = _normalize_scope_phrase(line)
    effective_temporal_context = inherited_temporal_context or line
    normalized_temporal_context = _normalize_scope_phrase(
        effective_temporal_context
    )
    semantic_temporal_match = _candidate_temporal_matches_context(
        candidate,
        effective_temporal_context,
    )
    if semantic_temporal_match:
        normalized_temporal_context = _normalize_scope_phrase(
            candidate.temporal_scope or ""
        )
    evidence_id = candidate.handle.evidence_id
    candidate_facets = _quantity_binding_candidate_facets(candidate)
    if not _structured_scope_is_compatible(candidate, line=line):
        return None
    facet_hits = {
        facet: tuple(
            phrase
            for phrase in phrases
            if _scope_phrase_is_present(
                phrase,
                (
                    normalized_temporal_context
                    if facet == "temporal"
                    else normalized_line
                ),
            )
        )
        for facet, phrases in candidate_facets
    }
    for facet, phrases in candidate_facets:
        if not phrases:
            continue
        if any(
            _scope_phrase_is_present(
                phrase,
                (
                    normalized_temporal_context
                    if facet == "temporal"
                    else normalized_line
                ),
            )
            and evidence_id not in evidence_ids
            for phrase, evidence_ids in scope_owners[facet].items()
        ):
            return None
    populated_critical_facets = tuple(
        facet
        for facet, phrases in candidate_facets
        if facet in _CRITICAL_QUANTITY_SCOPE_FACETS and phrases
    )
    identity_phrase_hits = sum(
        _scope_phrase_is_present(phrase, normalized_line)
        for phrase in candidate.identity_phrases
    )
    identity_token_hits = len(
        set(candidate.identity_tokens)
        & set(_quantity_identity_tokens(normalized_line))
    )
    secondary_facet_hits = sum(
        bool(facet_hits[facet])
        for facet in ("measure", "aggregation")
    )
    missing_critical_facets = tuple(
        facet for facet in populated_critical_facets if not facet_hits[facet]
    )
    if missing_critical_facets:
        if require_scope:
            return None
        if "scenario" in missing_critical_facets:
            return None
        if _candidate_temporal_conflicts_with_context(
            candidate,
            effective_temporal_context,
        ):
            return None
        if identity_phrase_hits == 0 and not (
            candidate.source_authority == "current_run_derivation"
            and identity_token_hits >= 1
        ):
            return None

    populated_facets = tuple(
        facet for facet, phrases in candidate_facets if phrases
    )
    if (
        populated_facets
        and not populated_critical_facets
        and identity_phrase_hits == 0
        and identity_token_hits < 2
        and secondary_facet_hits == 0
    ):
        return None
    return (
        len(populated_critical_facets) - len(missing_critical_facets),
        candidate.source_priority,
        identity_phrase_hits,
        identity_token_hits,
        secondary_facet_hits,
    )


def _quantity_binding_candidate_semantic_key(
    candidate: _QuantityBindingCandidate,
) -> tuple[object, ...]:
    if candidate.semantic_identity is not None:
        return ("typed", *candidate.semantic_identity)
    return (
        "legacy",
        candidate.entity_tokens,
        candidate.temporal_tokens,
        candidate.scenario_tokens,
        candidate.measure_tokens,
        candidate.aggregation_tokens,
        candidate.identity_phrases,
        candidate.identity_tokens,
    )


def _resolve_quantity_binding_candidate(
    candidates: tuple[_QuantityBindingCandidate, ...],
    *,
    line: str,
    inherited_temporal_context: str = "",
    scope_owners: dict[str, dict[str, frozenset[str]]],
) -> _QuantityBindingCandidate | None:
    def score_candidates(
        *,
        require_scope: bool,
    ) -> tuple[
        tuple[tuple[int, int, int, int, int], _QuantityBindingCandidate],
        ...,
    ]:
        return tuple(
            (score, candidate)
            for candidate in candidates
            if candidate.source_authority != "historical_profile"
            if (
                score := _quantity_binding_candidate_match_score(
                    candidate,
                    line=line,
                    inherited_temporal_context=inherited_temporal_context,
                    scope_owners=scope_owners,
                    require_scope=require_scope,
                )
            )
            is not None
        )

    scored = score_candidates(require_scope=True)
    if not scored:
        # Exact value/unit identity is already enforced before this resolver.
        # This fallback relaxes only an omitted scope facet and still requires
        # a unique current-run producer identity in the local claim.
        scored = score_candidates(require_scope=False)
    if not scored:
        return None
    if any(candidate.source_priority > 0 for _, candidate in scored):
        scored = [
            entry for entry in scored if entry[1].source_priority > 0
        ]
    representatives: dict[
        tuple[object, ...],
        tuple[tuple[int, int, int, int, int], _QuantityBindingCandidate],
    ] = {}
    for score, candidate in scored:
        semantic_key = _quantity_binding_candidate_semantic_key(candidate)
        current = representatives.get(semantic_key)
        if current is None or score > current[0]:
            representatives[semantic_key] = (score, candidate)
    best_score = max(score for score, _candidate in representatives.values())
    best = tuple(
        candidate
        for score, candidate in representatives.values()
        if score == best_score
    )
    return best[0] if len(best) == 1 else None


def _quantity_binding_protected_spans(
    text: str,
) -> tuple[tuple[int, int], ...]:
    spans = [
        *(match.span() for match in _MARKER_RE.finditer(text)),
        *(match.span() for match in _FENCED_CODE_RE.finditer(text)),
        *(match.span() for match in _INLINE_CODE_RE.finditer(text)),
        *(match.span() for match in _MARKDOWN_LINK_DESTINATION_RE.finditer(text)),
        *(match.span() for match in _MARKUP_OR_URL_RE.finditer(text)),
    ]
    return tuple(sorted(spans))


class _MarkdownAttributionCompiler:
    def __init__(
        self,
        snapshot: AttributionRunSnapshot,
        *,
        explicit_value_references: bool = False,
    ) -> None:
        self.state = _CompilationState(snapshot=snapshot)
        self._explicit_value_references = explicit_value_references
        self._markdown = (
            MarkdownIt("commonmark").enable("table").enable("strikethrough")
        )
        self._document_has_semantic_anchor = False

    def compile_blocks(self, raw_markdown: str) -> tuple[AnswerBlock, ...]:
        marker_free_markdown = _MARKER_RE.sub("", raw_markdown)
        self._document_has_semantic_anchor = bool(
            _CLAIM_ANCHOR_TEXT_RE.search(marker_free_markdown)
        )
        tokens = self._markdown.parse(raw_markdown)
        blocks, index = self._parse_sequence(tokens, 0, closing=None)
        if index != len(tokens):
            raise AttributionContractError(
                "Markdown token stream did not close cleanly"
            )
        return tuple(blocks)

    def detect_bare_quantities(
        self,
        blocks: tuple[AnswerBlock, ...],
    ) -> None:
        for inline in _iter_inlines(blocks):
            if not isinstance(inline, TextInline | LinkInline):
                continue
            if "code" in inline.marks:
                continue
            if inline.node_id in self.state.structural_leaf_ids:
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
                    item_blocks, index = self._parse_sequence(
                        tokens, index + 1, closing="list_item_close"
                    )
                    if item_blocks:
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
                column_index = len(current_row)
                raw = self._parse_inlines(inline.children or [])
                if in_header and _is_structural_ordinal_table_header(
                    raw,
                    self.state.evidence_by_id,
                ):
                    structural_ordinal_columns.add(column_index)
                header_text = (
                    _inline_visible_text(
                        header[column_index].inlines,
                        self.state.evidence_by_id,
                    )
                    if not in_header and column_index < len(header)
                    else ""
                )
                premise_evidence_ids = tuple(
                    dict.fromkeys(
                        inline.evidence_id
                        for cell in current_row
                        for inline in cell.inlines
                        if isinstance(inline, EvidenceValueInline)
                        and self.state.evidence_by_id[
                            inline.evidence_id
                        ].kind
                        != "calculation"
                    )
                )
                derivation_hint = (
                    _comparison_derivation_hint(header_text)
                    if _TABLE_DERIVATION_HEADER_RE.search(header_text)
                    else None
                )
                current_row.append(
                    TableCell(
                        cell_id=cell_id,
                        inlines=(
                            self._materialize_structural(raw)
                            if in_header or column_index in structural_ordinal_columns
                            else self._bind_table_cell(
                                block_id,
                                raw,
                                container_id=cell_id,
                                premise_evidence_ids=(
                                    premise_evidence_ids
                                    if derivation_hint is not None
                                    else ()
                                ),
                                derivation_hint=derivation_hint,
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
                prefix = text[cursor : match.start()]
                result.extend(
                    [_RawInline(type="text", text=prefix, marks=marks)]
                    if self._explicit_value_references
                    else self._bind_repeated_quantities(prefix, marks)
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
                self.state.value_marker_evidence_ids.add(evidence_items[0].evidence_id)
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
            suffix = text[cursor:]
            result.extend(
                [_RawInline(type="text", text=suffix, marks=marks)]
                if self._explicit_value_references
                else self._bind_repeated_quantities(suffix, marks)
            )
        return result

    def _bind_repeated_quantities(
        self,
        text: str,
        marks: tuple[TextMark, ...],
    ) -> list[_RawInline]:
        """Reuse an established value binding for unambiguous later copies.

        Models sometimes render a correct ``[value:alias]`` once and later
        restate its visible number as plain prose.  Only evidence established
        by an earlier value marker is eligible. Exact identity is preferred;
        any other visible form must be an exact producer-declared presentation
        transform. The compiler never manufactures a nearest-value rule.
        """

        if not text or not self.state.value_marker_evidence_ids:
            return [_RawInline(type="text", text=text, marks=marks)] if text else []

        output: list[_RawInline] = []
        cursor = 0
        for quantity in parse_visible_quantities(text):
            context = _local_quantity_context(
                text,
                start=quantity.start,
                end=quantity.end,
            )
            evidence_id = self._repeated_quantity_evidence_id(
                quantity,
                line=context,
            )
            if evidence_id is None:
                continue
            if quantity.start > cursor:
                output.append(
                    _RawInline(
                        type="text",
                        text=text[cursor : quantity.start],
                        marks=marks,
                    )
                )
            output.append(
                _RawInline(
                    type="evidence",
                    marks=marks,
                    evidence_ids=(evidence_id,),
                )
            )
            cursor = quantity.end
        if cursor < len(text):
            output.append(_RawInline(type="text", text=text[cursor:], marks=marks))
        return output

    def _repeated_quantity_evidence_id(
        self,
        visible: ParsedVisibleQuantity,
        *,
        line: str,
    ) -> str | None:
        visible_unit = normalize_visible_unit(visible.unit)
        exact: list[str] = []
        transformed: list[str] = []
        for evidence_id in sorted(self.state.value_marker_evidence_ids):
            item = self.state.evidence_by_id[evidence_id]
            quantity = item.quantity
            if quantity is None:
                continue
            if self._line_conflicts_with_evidence_scope(item, line=line):
                continue
            expected_unit = normalize_visible_unit(
                quantity.currency or quantity.canonical_unit
            )
            if visible_unit is not None:
                if visible_unit != expected_unit:
                    continue
            elif quantity.dimension == "currency":
                # A dimensionless surface can be a count, score, date fragment,
                # identifier, or amount. Keep it visible and unbound rather
                # than manufacturing currency authority from prose cues.
                continue
            elif quantity.dimension not in {"count", "scalar"}:
                continue

            if visible.decimal_value == quantity.decimal_value:
                exact.append(evidence_id)
                continue
            if any(
                presentation.canonical_unit == quantity.canonical_unit
                and presentation.display_decimal == visible.decimal_value
                for presentation in item.presentations
            ):
                transformed.append(evidence_id)

        if len(exact) == 1:
            return exact[0]
        if not exact and len(transformed) == 1:
            return transformed[0]
        return None

    def _line_conflicts_with_evidence_scope(
        self,
        item: EvidenceItem,
        *,
        line: str,
    ) -> bool:
        """Reject reuse only when the later text names another known scope."""

        candidates_by_key = _quantity_binding_candidates(self.state.snapshot)
        candidate = next(
            (
                candidate
                for candidates in candidates_by_key.values()
                for candidate in candidates
                if candidate.handle.evidence_id == item.evidence_id
            ),
            None,
        )
        if candidate is None:
            return False
        return not _quantity_binding_candidate_is_compatible(
            candidate,
            line=line,
            scope_owners=_quantity_binding_scope_owners(candidates_by_key),
            require_scope=True,
        )

    def _resolve_alias(self, alias: str) -> EvidenceItem:
        item = self.state.evidence_by_alias.get(alias)
        if item is None:
            raise AttributionContractError(f"Unknown evidence alias: {alias}")
        return item

    def _bind_claims(
        self,
        block_id: str,
        raw: list[_RawInline],
        *,
        container_id: str,
        terminal_citations: bool,
        derivation_hint: Literal["change", "growth", "mean"] | None = None,
        allow_value_only_claim: bool = False,
    ) -> tuple[InlineNode, ...]:
        output: list[InlineNode] = []
        for sentence in _segment_sentences(raw):
            trailing_break = bool(sentence and sentence[-1].type == "hard_break")
            sentence_content = sentence[:-1] if trailing_break else sentence
            sentence_nodes: list[InlineNode] = []
            sentence_claim_ids: list[str] = []
            sentence_edge_ids: list[str] = []

            for segment in _segment_atomic_claims(sentence_content):
                if (
                    any(item.type == "evidence" for item in segment)
                    and not _raw_segment_has_semantic_anchor(segment)
                    and not allow_value_only_claim
                    and self._document_has_semantic_anchor
                ):
                    self.state.issues.append(
                        AttributionIssue(
                            code="DETACHED_VALUE_MARKER",
                            severity="warning",
                            message=(
                                "A value marker had no claim-local semantic anchor "
                                "and was withheld."
                            ),
                        )
                    )
                    continue
                visible_text = _raw_visible_text(
                    segment, self.state.evidence_by_id
                ).strip()
                if not visible_text:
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

                if not self._explicit_value_references:
                    segment = self._materialize_deterministic_derivations(
                        segment,
                        derivation_hint=(
                            derivation_hint
                            or _comparison_derivation_hint(visible_text)
                        ),
                    )

                claim_id = self.state.next_id("claim")
                edge_id = self.state.next_id("edge")
                typed, evidence_ids, value_mentions = self._materialize_segment(
                    segment,
                    claim_id=claim_id,
                    edge_id=edge_id,
                )
                for inline in typed:
                    self.state.claim_by_leaf[inline.node_id] = claim_id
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
                claim_type, verifiability = _classify_claim(quote, evidence_items)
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
                        item.kind == "observation" for item in evidence_items
                    )
                    exact_literal_cell = _is_exact_literal_cell(
                        typed,
                        self.state.evidence_by_id,
                    )
                    deterministic_support = (
                        (
                            claim_type in {"numeric", "derived"}
                            or exact_literal_cell
                        )
                        and not opaque_derivation
                        and bool(value_evidence_ids)
                    )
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
                        ),
                        evaluator="deterministic-attributor-v2",
                        explanation=(
                            "Visible evidence values are structurally bound "
                            "to this atomic claim."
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
                        reason_codes = ("SEMANTIC_CHECK_PENDING",)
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
                        "interpretive"
                        if verifiability in {"interpretive", "normative"}
                        else "unsupported"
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
                sentence_nodes.append(
                    TerminalCitationInline(
                        node_id=self.state.next_id("leaf"),
                        citation_group_id=group_id,
                    )
                )

            output.extend(sentence_nodes)
            if trailing_break:
                output.extend(self._materialize_unclaimed([sentence[-1]]))
        return tuple(output)

    def _materialize_deterministic_derivations(
        self,
        raw: list[_RawInline],
        *,
        derivation_hint: Literal["change", "growth", "mean"] | None = None,
    ) -> list[_RawInline]:
        """Bind uniquely reproducible visible results to formula evidence.

        The model only needs to cite the premises in the sentence.  Arithmetic
        ownership stays deterministic and local to the compiler; ambiguous or
        unsupported values are left untouched and later receive the ordinary
        low-confidence warning.
        """

        cited_ids = tuple(
            dict.fromkeys(
                evidence_id
                for item in raw
                for evidence_id in item.evidence_ids
                if evidence_id in self.state.evidence_by_id
            )
        )
        premises = tuple(
            self.state.evidence_by_id[evidence_id]
            for evidence_id in cited_ids
            if self.state.evidence_by_id[evidence_id].quantity is not None
        )
        if len(premises) < 2:
            return raw

        resolved: list[_RawInline] = []
        for item in raw:
            if item.type != "text":
                resolved.append(item)
                continue
            quantities = parse_visible_quantities(item.text)
            if not quantities:
                resolved.append(item)
                continue
            cursor = 0
            for visible in quantities:
                derivation = _unique_derivation(
                    visible,
                    premises,
                    comparison_derivation=derivation_hint,
                )
                if derivation is None:
                    continue
                if visible.start > cursor:
                    resolved.append(
                        _RawInline(
                            type="text",
                            text=item.text[cursor : visible.start],
                            marks=item.marks,
                        )
                    )
                evidence, formula, handle, source, source_span = (
                    _derived_evidence_records(
                        snapshot=self.state.snapshot,
                        visible=visible,
                        derivation=derivation,
                        scope_relation=(
                            "comparison"
                            if derivation_hint is not None
                            else "same_scope"
                        ),
                    )
                )
                existing = self.state.evidence_by_id.get(evidence.evidence_id)
                if existing is None:
                    self.state.snapshot = self.state.snapshot.model_copy(
                        update={
                            "sources": (*self.state.snapshot.sources, source),
                            "evidence": (*self.state.snapshot.evidence, evidence),
                            "evidence_spans": (
                                *self.state.snapshot.evidence_spans,
                                source_span,
                            ),
                            "handles": (*self.state.snapshot.handles, handle),
                            "formulas": (*self.state.snapshot.formulas, formula),
                        }
                    )
                    self.state.evidence_by_id[evidence.evidence_id] = evidence
                    self.state.evidence_by_alias[handle.alias] = evidence
                    self.state.formula_by_output[evidence.evidence_id] = formula
                else:
                    evidence = existing
                resolved.append(
                    _RawInline(
                        type="evidence",
                        marks=item.marks,
                        alias=handle.alias,
                        evidence_ids=(evidence.evidence_id,),
                    )
                )
                cursor = visible.end
            if cursor < len(item.text):
                resolved.append(
                    _RawInline(
                        type="text",
                        text=item.text[cursor:],
                        marks=item.marks,
                    )
                )
        return resolved

    def _bind_table_cell(
        self,
        block_id: str,
        raw: list[_RawInline],
        *,
        container_id: str,
        premise_evidence_ids: tuple[str, ...] = (),
        derivation_hint: Literal["change", "growth", "mean"] | None = None,
    ) -> tuple[InlineNode, ...]:
        if _is_structural_table_cell(raw, self.state.evidence_by_id):
            return self._materialize_structural(raw)
        augmented = list(raw)
        if (
            not self._explicit_value_references
            and
            premise_evidence_ids
            and derivation_hint is not None
            and not any(item.type == "evidence" for item in raw)
            and parse_visible_quantities(
                _raw_visible_text(raw, self.state.evidence_by_id)
            )
        ):
            augmented.append(
                _RawInline(
                    type="citation",
                    evidence_ids=premise_evidence_ids,
                )
            )
        return self._bind_claims(
            block_id,
            augmented,
            container_id=container_id,
            terminal_citations=False,
            derivation_hint=derivation_hint,
            allow_value_only_claim=True,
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

        if not any(item.evidence_ids for item in raw):
            return self._materialize_structural(raw)

        bound = self._bind_claims(
            block_id,
            raw,
            container_id=block_id,
            terminal_citations=False,
        )
        self.state.structural_leaf_ids.update(
            inline.node_id
            for inline in bound
            if isinstance(inline, TextInline | LinkInline)
        )
        return bound

    def _materialize_structural(
        self,
        raw: list[_RawInline],
    ) -> tuple[InlineNode, ...]:
        """Render labels/headings without admitting them into the claim graph."""

        nodes: list[InlineNode] = []
        for item in raw:
            if item.type == "citation":
                continue
            leaf_id = self.state.next_id("leaf")
            self.state.structural_leaf_ids.add(leaf_id)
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
        if item.type not in {"text", "link"}:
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


def _raw_segment_has_semantic_anchor(raw: list[_RawInline]) -> bool:
    """Return whether a value slot is owned by claim-local authored language."""

    return any(
        item.type in {"text", "link", "inline_math"}
        and bool(_CLAIM_ANCHOR_TEXT_RE.search(item.text))
        for item in raw
    )


def _is_structural_table_cell(
    raw: list[_RawInline],
    evidence: dict[str, EvidenceItem],
) -> bool:
    """Identify table labels/calendar axes that are presentation, not claims."""

    if any(item.evidence_ids for item in raw):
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
        and not parse_visible_quantities(text)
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
    if any(item.evidence_ids for item in raw):
        return False
    text = _raw_visible_text(raw, evidence).strip()
    return bool(
        _CALENDAR_LABEL_RE.fullmatch(text) or re.fullmatch(r"\d+\s*[.)、]", text)
    )


def _derived_unit(
    visible: ParsedVisibleQuantity,
) -> tuple[
    Literal["currency", "duration", "percentage", "ratio"] | None,
    str | None,
    str | None,
]:
    unit = normalize_visible_unit(visible.unit)
    if unit in {
        "HKD",
        "USD",
        "CNY",
        "EUR",
        "GBP",
        "JPY",
        "INR",
        "SGD",
        "TWD",
        "AUD",
        "CAD",
    }:
        return "currency", unit, unit
    if unit == "percent":
        return "percentage", "percent", None
    if unit in {"month", "year", "day", "week"}:
        return "duration", unit, None
    # A unitless visible result can be a ratio (often followed by a prose `x`).
    if unit is None:
        return "ratio", "ratio", None
    return None, None, None


def _unique_derivation(
    visible: ParsedVisibleQuantity,
    premises: tuple[EvidenceItem, ...],
    *,
    comparison_derivation: Literal["change", "growth", "mean"] | None = None,
) -> _ResolvedDerivation | None:
    dimension, canonical_unit, currency = _derived_unit(visible)
    if dimension is None or canonical_unit is None:
        return None
    candidates: list[_ResolvedDerivation] = []

    same_unit = tuple(
        item
        for item in premises
        if item.quantity is not None
        and item.quantity.dimension == dimension
        and item.quantity.canonical_unit == canonical_unit
    )
    additive_scopes = {
        (
            item.quantity.per_unit,
            item.quantity.measure,
            item.quantity.temporal_scope,
            item.quantity.scenario_id,
        )
        for item in same_unit
        if item.quantity is not None
    }
    same_scope_addition = len(additive_scopes) == 1
    comparison_allowed = (
        comparison_derivation is not None
        and _comparison_premises_compatible(same_unit)
    )
    if (
        dimension in {"currency", "duration"}
        and len(same_unit) >= 2
        and (same_scope_addition or comparison_allowed)
    ):
        values = tuple(
            item.quantity.decimal_value for item in same_unit if item.quantity
        )
        if comparison_derivation == "mean" and comparison_allowed:
            candidates.append(
                _ResolvedDerivation(
                    expression=(
                        "("
                        + " + ".join(f"x{i}" for i in range(len(same_unit)))
                        + f") / {len(same_unit)}"
                    ),
                    inputs=same_unit,
                    value=sum(values, Decimal(0)) / Decimal(len(same_unit)),
                    dimension=dimension,
                    canonical_unit=canonical_unit,
                    currency=currency,
                )
            )
        elif comparison_derivation in {"change", "growth"} and comparison_allowed:
            if len(same_unit) == 2:
                old, new = same_unit
                candidates.append(
                    _ResolvedDerivation(
                        expression="x1 - x0",
                        inputs=(old, new),
                        value=new.quantity.decimal_value
                        - old.quantity.decimal_value,
                        dimension=dimension,
                        canonical_unit=canonical_unit,
                        currency=currency,
                    )
                )
        elif same_scope_addition:
            candidates.append(
                _ResolvedDerivation(
                    expression=" + ".join(f"x{i}" for i in range(len(same_unit))),
                    inputs=same_unit,
                    value=sum(values, Decimal(0)),
                    dimension=dimension,
                    canonical_unit=canonical_unit,
                    currency=currency,
                )
            )
            for minuend_index, minuend in enumerate(same_unit):
                others = tuple(
                    item
                    for index, item in enumerate(same_unit)
                    if index != minuend_index
                )
                ordered = (minuend, *others)
                result = minuend.quantity.decimal_value - sum(
                    (
                        item.quantity.decimal_value
                        for item in others
                        if item.quantity
                    ),
                    Decimal(0),
                )
                candidates.append(
                    _ResolvedDerivation(
                        expression="x0 - "
                        + " - ".join(
                            f"x{i}" for i in range(1, len(ordered))
                        ),
                        inputs=ordered,
                        value=result,
                        dimension=dimension,
                        canonical_unit=canonical_unit,
                        currency=currency,
                    )
                )

    numeric = tuple(item for item in premises if item.quantity is not None)
    if dimension in {"ratio", "percentage"}:
        if (
            dimension == "percentage"
            and comparison_derivation in {"change", "growth"}
            and len(numeric) == 2
            and _comparison_premises_compatible(numeric)
        ):
            old, new = numeric
            if (
                old.quantity is not None
                and new.quantity is not None
                and old.quantity.decimal_value > 0
            ):
                candidates.append(
                    _ResolvedDerivation(
                        expression="(x1 - x0) / x0 * 100",
                        inputs=(old, new),
                        value=(
                            (new.quantity.decimal_value - old.quantity.decimal_value)
                            / old.quantity.decimal_value
                            * Decimal(100)
                        ),
                        dimension=dimension,
                        canonical_unit=canonical_unit,
                    )
                )
        elif comparison_derivation is None:
            for numerator in numeric:
                for denominator in numeric:
                    if numerator.evidence_id == denominator.evidence_id:
                        continue
                    left = numerator.quantity
                    right = denominator.quantity
                    if (
                        left is None
                        or right is None
                        or left.dimension != right.dimension
                        or left.canonical_unit != right.canonical_unit
                        or right.decimal_value == 0
                    ):
                        continue
                    multiplier = (
                        Decimal(100)
                        if dimension == "percentage"
                        else Decimal(1)
                    )
                    candidates.append(
                        _ResolvedDerivation(
                            expression=(
                                "x0 / x1 * 100"
                                if multiplier == 100
                                else "x0 / x1"
                            ),
                            inputs=(numerator, denominator),
                            value=(
                                left.decimal_value
                                / right.decimal_value
                                * multiplier
                            ),
                            dimension=dimension,
                            canonical_unit=canonical_unit,
                        )
                    )

    exact_matches = [
        candidate
        for candidate in candidates
        if candidate.value == visible.decimal_value
    ]
    matches = exact_matches
    if not matches:
        matches = [
            candidate
            for candidate in candidates
            if candidate.value.quantize(
                visible.granularity,
                rounding=ROUND_HALF_EVEN,
            )
            == visible.decimal_value
        ]
    unique: dict[tuple[str, tuple[str, ...]], _ResolvedDerivation] = {
        (
            candidate.expression,
            tuple(item.evidence_id for item in candidate.inputs),
        ): candidate
        for candidate in matches
    }
    return next(iter(unique.values())) if len(unique) == 1 else None


def _comparison_premises_compatible(
    premises: tuple[EvidenceItem, ...],
) -> bool:
    """Require one semantic series and at least two explicit fact periods."""

    if len(premises) < 2:
        return False
    identities: set[tuple[str, str | None, str | None, str | None, str]] = set()
    periods: set[str] = set()
    for item in premises:
        quantity = item.quantity
        if quantity is None:
            return False
        semantic = quantity.semantic_key
        metric_id = (
            semantic.metric_id
            if semantic is not None
            else quantity.measure
            or _metadata_text(item.metadata, "metric_id", "metric_type")
        )
        if not metric_id:
            return False
        entity_id = (
            semantic.entity_id
            if semantic is not None
            else quantity.entity_scope
            or _metadata_text(
                item.metadata,
                "entity_id",
                "category_id",
                "account_id",
                "source_record_key",
            )
        )
        aggregation = (
            semantic.aggregation
            if semantic is not None
            else quantity.aggregation
        )
        scenario_id = (
            semantic.scenario_id
            if semantic is not None
            else quantity.scenario_id
        )
        period_id = (
            semantic.period_id
            if semantic is not None
            else quantity.temporal_scope
            or _metadata_text(
                item.metadata,
                "period_id",
                "period",
                "period_start_date",
                "period_end_date",
            )
        )
        if not period_id:
            return False
        identities.add(
            (
                metric_id,
                entity_id,
                aggregation,
                scenario_id,
                quantity.canonical_unit,
            )
        )
        periods.add(period_id)
    return len(identities) == 1 and len(periods) >= 2


def _metadata_text(metadata: Mapping[str, object], *keys: str) -> str | None:
    for key in keys:
        value = metadata.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def _derived_evidence_records(
    *,
    snapshot: AttributionRunSnapshot,
    visible: ParsedVisibleQuantity,
    derivation: _ResolvedDerivation,
    scope_relation: Literal["same_scope", "comparison"],
) -> tuple[
    EvidenceItem,
    FormulaRecord,
    EvidenceHandle,
    SourceRecord,
    StructuredEvidenceSpan,
]:
    input_ids = tuple(item.evidence_id for item in derivation.inputs)
    identity = json.dumps(
        {
            "run_id": snapshot.run_id,
            "surface": visible.surface,
            "expression": derivation.expression,
            "inputs": input_ids,
        },
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    digest = hashlib.sha256(identity.encode("utf-8")).hexdigest()
    evidence_id = f"{snapshot.run_id}:derived:{digest[:24]}"
    formula_id = f"{snapshot.run_id}:formula:{digest[:24]}"
    source_id = f"src_{snapshot.run_id}_derived_{digest[:20]}"
    span_id = f"{evidence_id}:source-span:1"
    temporal_scopes = {
        item.quantity.temporal_scope
        for item in derivation.inputs
        if item.quantity is not None and item.quantity.temporal_scope is not None
    }
    entity_scopes = {
        item.quantity.entity_scope
        for item in derivation.inputs
        if item.quantity is not None and item.quantity.entity_scope is not None
    }
    semantic_inputs = tuple(
        item.quantity.semantic_key
        for item in derivation.inputs
        if item.quantity is not None and item.quantity.semantic_key is not None
    )
    semantic_metric_ids = {item.metric_id for item in semantic_inputs}
    semantic_entity_ids = {
        item.entity_id for item in semantic_inputs if item.entity_id is not None
    }
    semantic_period_ids = tuple(
        dict.fromkeys(
            item.period_id
            for item in semantic_inputs
            if item.period_id is not None
        )
    )
    semantic_scenario_ids = {
        item.scenario_id
        for item in semantic_inputs
        if item.scenario_id is not None
    }
    semantic_key = QuantitySemanticKey(
        metric_id=(
            f"derived:{next(iter(semantic_metric_ids))}:{derivation.expression}"
            if len(semantic_metric_ids) == 1
            else f"derived:{derivation.expression}"
        ),
        entity_id=(
            next(iter(semantic_entity_ids))
            if len(semantic_entity_ids) == 1
            else None
        ),
        period_id=(
            " -> ".join(semantic_period_ids)
            if scope_relation == "comparison" and semantic_period_ids
            else (
                semantic_period_ids[0]
                if len(semantic_period_ids) == 1
                else None
            )
        ),
        aggregation="derived",
        scenario_id=(
            next(iter(semantic_scenario_ids))
            if len(semantic_scenario_ids) == 1
            else None
        ),
        canonical_unit=derivation.canonical_unit,
    )
    quantity = CanonicalQuantity(
        decimal_value=derivation.value,
        dimension=derivation.dimension,
        canonical_unit=derivation.canonical_unit,
        currency=derivation.currency,
        per_unit=(
            derivation.inputs[0].quantity.per_unit
            if derivation.dimension in {"currency", "duration"}
            and derivation.inputs[0].quantity is not None
            else None
        ),
        measure=(
            derivation.inputs[0].quantity.measure
            if derivation.dimension in {"currency", "duration"}
            and derivation.inputs[0].quantity is not None
            else None
        ),
        temporal_scope=(
            next(iter(temporal_scopes)) if len(temporal_scopes) == 1 else None
        ),
        entity_scope=(next(iter(entity_scopes)) if len(entity_scopes) == 1 else None),
        aggregation=(
            derivation.inputs[0].quantity.aggregation
            if derivation.dimension in {"currency", "duration"}
            and derivation.inputs[0].quantity is not None
            else "derived"
        ),
        scenario_id=(
            derivation.inputs[0].quantity.scenario_id
            if derivation.dimension in {"currency", "duration"}
            and derivation.inputs[0].quantity is not None
            else None
        ),
        semantic_key=semantic_key,
    )
    presentation_operation: Literal["identity", "quantize"] = (
        "identity"
        if derivation.value == visible.decimal_value
        else "quantize"
    )
    presentation_identity = "|".join(
        (
            format(derivation.value, "f"),
            derivation.canonical_unit,
            presentation_operation,
            format(visible.decimal_value, "f"),
            format(visible.granularity, "f"),
            "ROUND_HALF_EVEN",
            format(visible.scale, "f"),
        )
    )
    presentation = QuantityPresentationTransform(
        transform_id=(
            "pt_"
            + hashlib.sha256(
                presentation_identity.encode("utf-8")
            ).hexdigest()[:20]
        ),
        operation=presentation_operation,
        display_decimal=visible.decimal_value,
        canonical_unit=derivation.canonical_unit,
        quantum=visible.granularity,
        rounding_mode="ROUND_HALF_EVEN",
        notation_scale=visible.scale,
    )
    evidence = EvidenceItem(
        evidence_id=evidence_id,
        origin_run_id=snapshot.run_id,
        origin_call_id=f"compiler:{digest[:16]}",
        tool_name=DETERMINISTIC_FORMULA_TOOL_NAME,
        source="calc",
        kind="calculation",
        label="Deterministically derived answer value",
        display_value=visible.surface,
        quantity=quantity,
        source_revision=digest,
        locator=f"answer-derived:{digest[:24]}",
        confidence=min(
            item.confidence if item.confidence is not None else 1.0
            for item in derivation.inputs
        ),
        source_authority="current_run_derivation",
        presentations=(presentation,),
        fingerprint=hashlib.sha256(f"evidence:{identity}".encode()).hexdigest(),
        source_span_ids=(span_id,),
        metadata={
            "generated_by": "deterministic-attributor-v4",
            "scope_relation": scope_relation,
            "presentation_transform_id": presentation.transform_id,
        },
    )
    formula = FormulaRecord(
        formula_id=formula_id,
        output_evidence_id=evidence_id,
        input_evidence_ids=input_ids,
        expression=derivation.expression,
        evaluator_version="decimal-expression-v1",
        rounding_mode="ROUND_HALF_EVEN",
    )
    value_hash = hashlib.sha256(
        json.dumps(
            quantity.model_dump(mode="json"),
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()
    source = SourceRecord(
        source_id=source_id,
        source_kind="calc",
        title="deterministic_formula_resolver",
        source_revision=digest,
        content_hash=digest,
        metadata={"tool_name": "deterministic_formula_resolver"},
    )
    source_span = StructuredEvidenceSpan(
        span_id=span_id,
        source_id=source_id,
        source_revision=digest,
        locator=evidence.locator,
        value_hash=value_hash,
    )
    return (
        evidence,
        formula,
        EvidenceHandle.create(
            evidence_id=evidence_id,
            display_value=visible.surface,
        ),
        source,
        source_span,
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
    text: str,
    evidence: list[EvidenceItem],
) -> tuple[
    Literal["numeric", "qualitative", "comparative", "derived", "recommendation"],
    Literal["verifiable", "interpretive", "normative"],
]:
    visible_quantities = parse_visible_quantities(text)
    if _RECOMMENDATION_RE.search(text):
        return (
            "recommendation",
            "verifiable" if visible_quantities else "normative",
        )
    if evidence and any(item.kind == "calculation" for item in evidence):
        return "derived", "verifiable"
    if _COMPARATIVE_RE.search(text):
        return "comparative", "verifiable"
    if evidence and any(item.quantity is not None for item in evidence):
        return "numeric", "verifiable"
    if evidence:
        return "qualitative", "verifiable"
    if visible_quantities:
        return "numeric", "verifiable"
    return "qualitative", "interpretive"


def _is_exact_literal_cell(
    inlines: list[InlineNode],
    evidence: dict[str, EvidenceItem],
) -> bool:
    """Recognize a producer-realized literal cell without reading its wording."""

    found_literal = False
    for inline in inlines:
        if isinstance(inline, EvidenceValueInline):
            item = evidence.get(inline.evidence_id)
            if item is None or item.literal is None:
                return False
            found_literal = True
            continue
        if isinstance(inline, TextInline | LinkInline):
            if inline.text.strip():
                return False
            continue
        if isinstance(inline, SoftBreakInline | HardBreakInline):
            continue
        return False
    return found_literal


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
        if not isinstance(inline, EvidenceValueInline):
            continue
        if inline.mention_id in mention_ids:
            raise AttributionContractError(f"Duplicate mention id {inline.mention_id}")
        mention_ids.add(inline.mention_id)
        referenced = {inline.evidence_id}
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


def _answer_graph_closure(
    snapshot: AttributionRunSnapshot,
    edges: list[ClaimEvidenceEdge],
) -> tuple[
    tuple[SourceRecord, ...],
    tuple[EvidenceItem, ...],
    tuple[EvidenceSpan, ...],
    tuple[FormulaRecord, ...],
]:
    """Project the run corpus to the evidence closure used by this answer."""

    evidence_ids = {binding.evidence_id for edge in edges for binding in edge.bindings}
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
    source_ids = {span.source_id for span in graph_spans}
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
