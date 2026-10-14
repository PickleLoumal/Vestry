"""The model-facing evidence authoring boundary.

The model selects short, run-local ``vN`` references. This module is the only
adapter that resolves those references for canonical answer compilation.
Streaming and final compilation resolve selected values from the same evidence;
downstream attribution code uses immutable evidence handles and IDs.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass

from vestry.attribution.anchors import (
    AUTHORING_TOKEN_RE,
    CITATION_LINK_RE,
    CITATION_MARKER_RE,
    MARKER_RE,
    VALUE_LINK_RE,
)
from vestry.attribution.contracts import (
    AttributionIssue,
    AttributionRunSnapshot,
    EvidenceHandle,
    EvidenceItem,
)
from vestry.attribution.quantity_parser import parse_visible_quantities
from vestry.attribution.references import ModelEvidenceReferenceIndex

_UNCLOSED_ATTRIBUTION_MARKER_RE = re.compile(
    r"\[(?P<kind>value|cite):[^\]\n]*(?=\n|$)",
    re.IGNORECASE,
)
_UNCLOSED_VALUE_LINK_RE = re.compile(
    r"\[(?P<label>(?:\\.|[^\[\]\\\n])*)\]\(value:[^)\n]*(?=\n|$)",
    re.IGNORECASE,
)
_EVIDENCE_FENCE_RE = re.compile(
    r"(?ms)^ {0,3}(?P<open_fence>`{3,}|~{3,})(?P<info>[^\n]*)\n"
    r"(?P<body>.*?)"
    r"^ {0,3}(?P<close_fence>`{3,}|~{3,})[ \t]*$"
)
_INLINE_EVIDENCE_CODE_RE = re.compile(
    r"(?P<fence>`+)(?P<body>[^\n]*?\[(?:value|cite):[^\]\n]+\][^\n]*?)"
    r"(?P=fence)",
    re.IGNORECASE,
)
_PARENTHETICAL_RE = re.compile(
    r"(?<!\])(?P<leading>[ \t]?)(?P<open>[\(\uFF08])"
    rf"(?P<body>(?:{VALUE_LINK_RE.pattern}|[^()\uFF08\uFF09\n])*)"
    r"(?P<close>[\)\uFF09])"
)
_BARE_MODEL_REFERENCE_RE = re.compile(
    r"(?<![A-Za-z0-9_])(?P<reference>v[1-9][0-9]*)(?![A-Za-z0-9_])"
)
_BARE_REFERENCE_EXPRESSION_RE = re.compile(
    r"(?<![A-Za-z0-9_])(?P<leading>[ \t]*)(?P<expression>"
    r"v[1-9][0-9]*(?:[ \t]*[+*/-][ \t]*v[1-9][0-9]*)+"
    r")(?![A-Za-z0-9_])"
)
_PRIVATE_ALIAS_RE = re.compile(r"(?<![A-Za-z0-9_])e_[a-f0-9]{20}(?![A-Za-z0-9_])")
_METHOD_CONTEXT_RE = re.compile(
    r"(?:通过|使用|利用|借助|基于|由|证据|引用|输入|公式|"
    r"via\b|using\b|computed\b|calculated\b|evidence\b|"
    r"references?\b|inputs?\b|formula\b|tool\b|call[_ -]?id\b)",
    re.IGNORECASE,
)
_PRODUCT_VERSION_CONTEXT_RE = re.compile(
    r"(?:[A-Za-z][A-Za-z0-9.+-]*|模型|版本|协议)[ \t]+$"
)
_AUTHORING_PLUMBING_RE = re.compile(
    r"(?:通过|使用|利用|借助|基于|由|引用|证据|输入|公式|"
    r"计算|叠加|汇总|读取|调用|得出|支持)"
    r"|\b(?:via|using|use|used|computed|calculated|by|from|with|"
    r"evidence|reference|references|ref|refs|input|inputs|formula|"
    r"calculation|calculator|evaluator|tool|call|id|sum|added|combined|"
    r"the|a|an|and|or)\b",
    re.IGNORECASE,
)
_CLAUSE_SEPARATOR_CHARACTERS = ",\uff0c;\uff1b\u3002!?\uff01\uff1f\n"
_SENTENCE_BOUNDARY_CHARACTERS = "\u3002.!?\uff01\uff1f\n"


@dataclass(frozen=True, slots=True)
class EvidenceAuthoringResult:
    markdown: str
    issues: tuple[AttributionIssue, ...]


@dataclass(frozen=True, slots=True)
class InternalAuthoringMetadata:
    """Exact private identities owned by one attributed run.

    Registry labels are not private by default. Only machine-shaped tool names
    and exact run/call identities enter this boundary, which keeps ordinary
    product prose such as ``Skill`` and ``GPT v2`` outside the sanitizer.
    """

    tool_names: frozenset[str] = frozenset()
    call_ids: frozenset[str] = frozenset()
    aliases: frozenset[str] = frozenset()
    scope_assignments: frozenset[str] = frozenset()


@dataclass(frozen=True, slots=True)
class EvidenceAuthoringResolver:
    """Resolve one snapshot's model references across every answer surface."""

    snapshot: AttributionRunSnapshot
    references: ModelEvidenceReferenceIndex
    internal_metadata: InternalAuthoringMetadata = InternalAuthoringMetadata()

    @classmethod
    def from_snapshot(
        cls,
        snapshot: AttributionRunSnapshot,
        *,
        internal_tool_names: Iterable[str] = (),
        internal_call_ids: Iterable[str] = (),
    ) -> EvidenceAuthoringResolver:
        tool_names = {
            name.strip()
            for name in (
                *internal_tool_names,
                *(item.tool_name for item in snapshot.evidence),
            )
            if _is_private_tool_name(name)
        }
        call_ids = {
            call_id.strip()
            for call_id in (
                *internal_call_ids,
                *(item.origin_call_id for item in snapshot.evidence),
            )
            if call_id.strip()
        }
        return cls(
            snapshot=snapshot,
            references=ModelEvidenceReferenceIndex.from_snapshot(snapshot),
            internal_metadata=InternalAuthoringMetadata(
                tool_names=frozenset(tool_names),
                call_ids=frozenset(call_ids),
                aliases=frozenset(handle.alias for handle in snapshot.handles),
                scope_assignments=frozenset(
                    f"entity_scope={item.quantity.entity_scope}"
                    for item in snapshot.evidence
                    if item.quantity is not None and item.quantity.entity_scope
                ),
            ),
        )

    def reference_for_evidence_id(self, evidence_id: str) -> str | None:
        return self.references.reference_for_evidence_id(evidence_id)

    def evidence_for_reference(self, reference: str) -> EvidenceItem | None:
        return self.references.evidence_for_authoring_reference(reference)

    def handle_for_reference(self, reference: str) -> EvidenceHandle | None:
        return self.references.handle_for_authoring_reference(reference)

    def canonical_alias_for_reference(self, reference: str) -> str | None:
        return self.references.canonical_alias_for_authoring_reference(reference)

    def display_for_reference(self, reference: str) -> str | None:
        return self.references.display_for_authoring_reference(reference)

    def normalize_draft(self, raw_markdown: str) -> EvidenceAuthoringResult:
        """Resolve identities only. Never infer, add, move, or delete a quantity."""

        # Reuse the canonical citation path while retaining the authored label.
        # A model reference cannot escape into a normal Markdown URL.
        raw_markdown = CITATION_LINK_RE.sub(
            lambda match: f"{match.group('label')} [cite:{match.group('reference')}]",
            raw_markdown,
        )
        raw_markdown = CITATION_MARKER_RE.sub(
            lambda match: f"[cite:{match.group('ids')}]", raw_markdown
        )
        raw_markdown, sanitization_issues = self._sanitize_internal_authoring_metadata(
            raw_markdown
        )
        raw_markdown = self._normalize_authoring_surface(raw_markdown)
        issues = list(sanitization_issues)

        def replace_link(match: re.Match[str]) -> str:
            reference = match.group("reference")
            alias = self.canonical_alias_for_reference(reference) or reference
            return f"[{match.group('label')}](value:{alias})"

        def replace_marker(match: re.Match[str]) -> str:
            kind = match.group("kind").lower()
            if kind not in {"value", "cite"}:
                return match.group(0)
            references = tuple(ref.strip() for ref in match.group("ids").split(","))
            aliases = tuple(
                self.canonical_alias_for_reference(ref) for ref in references
            )
            # Preserve unresolved references at their authored position. The
            # compiler owns the enclosing claim and can flag that exact claim.
            resolved = ",".join(
                alias or ref for alias, ref in zip(aliases, references, strict=True)
            )
            return f"[{kind}:{resolved}]"

        normalized = VALUE_LINK_RE.sub(replace_link, raw_markdown)
        normalized = _transform_outside_value_links(
            normalized, lambda text: MARKER_RE.sub(replace_marker, text)
        )

        def remove_unclosed(_match: re.Match[str]) -> str:
            issues.append(
                AttributionIssue(
                    code="MALFORMED_ATTRIBUTION_MARKER",
                    severity="warning",
                    message="An incomplete attribution reference could not be bound.",
                )
            )
            return ""

        normalized = _transform_outside_value_links(
            normalized,
            lambda text: _UNCLOSED_ATTRIBUTION_MARKER_RE.sub(remove_unclosed, text),
        )

        def remove_unclosed_link(match: re.Match[str]) -> str:
            remove_unclosed(match)
            return match.group("label")

        normalized = _UNCLOSED_VALUE_LINK_RE.sub(remove_unclosed_link, normalized)
        return EvidenceAuthoringResult(markdown=normalized, issues=tuple(issues))

    def _sanitize_internal_authoring_metadata(
        self,
        raw_markdown: str,
    ) -> tuple[str, tuple[AttributionIssue, ...]]:
        """Remove private plumbing without deleting adjacent answer semantics."""

        current_references = frozenset(self.references.evidence_by_reference)
        metadata = self.internal_metadata
        if not current_references and not any(
            (
                metadata.tool_names,
                metadata.call_ids,
                metadata.aliases,
                metadata.scope_assignments,
            )
        ):
            return raw_markdown, ()

        removed_reference = False
        removed_tool_name = False

        tool_patterns = tuple(
            re.compile(
                rf"`?(?<![A-Za-z0-9_]){re.escape(tool_name)}"
                r"(?:@[0-9]+(?:\.[0-9]+)*)?(?![A-Za-z0-9_])`?",
                re.IGNORECASE,
            )
            for tool_name in sorted(metadata.tool_names, key=len, reverse=True)
        )
        call_patterns = tuple(
            re.compile(
                rf"`?(?<![A-Za-z0-9_]){re.escape(call_id)}"
                r"(?![A-Za-z0-9_])`?",
                re.IGNORECASE,
            )
            for call_id in sorted(metadata.call_ids, key=len, reverse=True)
        )
        scope_patterns = tuple(
            re.compile(rf"(?<![A-Za-z0-9_]){re.escape(value)}(?![A-Za-z0-9_.:-])")
            for value in sorted(metadata.scope_assignments, key=len, reverse=True)
        )

        def _sanitize_clause(clause: str) -> str | None:
            nonlocal removed_reference, removed_tool_name
            method_context = bool(_METHOD_CONTEXT_RE.search(clause))
            replacement = "公式计算" if _contains_cjk(clause) else "the calculation"
            has_private_identifier = False

            def _sanitize_visible_segment(segment: str) -> str:
                nonlocal has_private_identifier
                nonlocal removed_reference, removed_tool_name
                sanitized_segment = segment

                for pattern in scope_patterns:
                    sanitized_segment, count = pattern.subn("", sanitized_segment)
                    if count:
                        has_private_identifier = True
                        removed_reference = True

                for pattern in tool_patterns:
                    sanitized_segment, count = pattern.subn(
                        replacement,
                        sanitized_segment,
                    )
                    if count:
                        has_private_identifier = True
                        removed_tool_name = True

                for pattern in call_patterns:
                    sanitized_segment, count = pattern.subn(
                        replacement,
                        sanitized_segment,
                    )
                    if count:
                        has_private_identifier = True
                        removed_reference = True

                def _replace_alias(match: re.Match[str]) -> str:
                    nonlocal has_private_identifier, removed_reference
                    alias = match.group(0)
                    if alias not in metadata.aliases:
                        return alias
                    has_private_identifier = True
                    removed_reference = True
                    return f"[cite:{alias}]"

                sanitized_segment = _PRIVATE_ALIAS_RE.sub(
                    _replace_alias,
                    sanitized_segment,
                )

                def _replace_expression(match: re.Match[str]) -> str:
                    nonlocal has_private_identifier, removed_reference
                    references = tuple(
                        item.group("reference")
                        for item in _BARE_MODEL_REFERENCE_RE.finditer(
                            match.group("expression")
                        )
                    )
                    known = tuple(
                        reference
                        for reference in references
                        if reference in current_references
                    )
                    if len(known) != len(references):
                        return match.group(0)
                    has_private_identifier = True
                    removed_reference = True
                    return f"[cite:{','.join(known)}]" if known else ""

                sanitized_segment = _BARE_REFERENCE_EXPRESSION_RE.sub(
                    _replace_expression,
                    sanitized_segment,
                )

                def _replace_reference(match: re.Match[str]) -> str:
                    nonlocal has_private_identifier, removed_reference
                    reference = match.group("reference")
                    if _looks_like_product_version(
                        sanitized_segment,
                        reference_start=match.start(),
                    ):
                        return match.group(0)
                    if reference not in current_references or not method_context:
                        return match.group(0)
                    has_private_identifier = True
                    removed_reference = True
                    return f"[cite:{reference}]"

                sanitized_segment = _transform_outside_markers(
                    sanitized_segment,
                    lambda visible: _BARE_MODEL_REFERENCE_RE.sub(
                        _replace_reference,
                        visible,
                    ),
                )

                return sanitized_segment

            sanitized_clause = _transform_outside_markers(
                clause,
                _sanitize_visible_segment,
            )
            if not has_private_identifier:
                return clause
            if not sanitized_clause.strip(" `()\uff08\uff09"):
                return None
            if _is_internal_only_clause(
                clause,
                tool_patterns=tool_patterns,
                call_patterns=call_patterns,
                method_context=method_context,
                aliases=metadata.aliases,
                references=current_references,
            ):
                return None
            return _normalize_sanitized_spacing(sanitized_clause)

        def _sanitize_parenthetical(match: re.Match[str]) -> str:
            body = _sanitize_clause_sequence(match.group("body"), _sanitize_clause)
            if not body.strip():
                return ""
            return "".join(
                (
                    match.group("leading"),
                    match.group("open"),
                    body,
                    match.group("close"),
                )
            )

        sanitized = _PARENTHETICAL_RE.sub(_sanitize_parenthetical, raw_markdown)
        sanitized = _sanitize_clause_sequence(sanitized, _sanitize_clause)

        issues: list[AttributionIssue] = []
        if removed_reference:
            issues.append(
                AttributionIssue(
                    code="INTERNAL_EVIDENCE_REFERENCE_REMOVED",
                    severity="info",
                    message=(
                        "Run-local evidence authoring references were removed "
                        "from user-visible text."
                    ),
                )
            )
        if removed_tool_name:
            issues.append(
                AttributionIssue(
                    code="INTERNAL_TOOL_NAME_REMOVED",
                    severity="info",
                    message=(
                        "An internal tool identifier was removed from "
                        "user-visible text."
                    ),
                )
            )
        return sanitized, tuple(issues)

    def _normalize_authoring_surface(
        self,
        raw_markdown: str,
    ) -> str:
        """Move evidence markers out of code fences into attributable Markdown."""

        def _unwrap(match: re.Match[str]) -> str:
            body = match.group("body")
            open_fence = match.groupdict().get("open_fence")
            close_fence = match.groupdict().get("close_fence")
            if (
                open_fence is not None
                and close_fence is not None
                and open_fence[0] != close_fence[0]
            ):
                return match.group(0)
            if AUTHORING_TOKEN_RE.search(
                body
            ) is None and not self._looks_like_factual_table(
                body, info=match.group("info")
            ):
                return match.group(0)
            return body.rstrip() + "\n"

        normalized = _EVIDENCE_FENCE_RE.sub(_unwrap, raw_markdown)
        return _INLINE_EVIDENCE_CODE_RE.sub(
            lambda match: match.group("body"),
            normalized,
        )

    def _looks_like_factual_table(self, body: str, *, info: str) -> bool:
        """Recognize legacy display-only tables without touching real code."""

        language = info.strip().split(maxsplit=1)[0].lower() if info.strip() else ""
        if language not in {"", "md", "markdown", "text", "txt"}:
            return False
        if not any(item.quantity is not None for item in self.snapshot.evidence):
            return False
        rows = tuple(line for line in body.splitlines() if line.strip())
        table_like_rows = sum(
            1
            for row in rows
            if row.count("|") >= 2 or re.search(r"\S(?:[ \t]{2,})\S", row)
        )
        return table_like_rows >= 2 and bool(parse_visible_quantities(body))


def _is_private_tool_name(name: str) -> bool:
    """Return whether a registry name is safe to classify as machine plumbing."""

    normalized = name.strip()
    return bool(
        normalized
        and (
            "_" in normalized
            or re.search(r"@[0-9]+(?:\.[0-9]+)*$", normalized) is not None
        )
    )


def _contains_cjk(text: str) -> bool:
    return re.search(r"[\u3400-\u9fff]", text) is not None


def _transform_outside_markers(
    text: str,
    transform: Callable[[str], str],
) -> str:
    parts: list[str] = []
    cursor = 0
    for marker in AUTHORING_TOKEN_RE.finditer(text):
        parts.append(transform(text[cursor : marker.start()]))
        parts.append(marker.group(0))
        cursor = marker.end()
    parts.append(transform(text[cursor:]))
    return "".join(parts)


def _looks_like_product_version(text: str, *, reference_start: int) -> bool:
    prefix = text[:reference_start]
    local_prefix = prefix[-48:]
    if _METHOD_CONTEXT_RE.search(local_prefix):
        return False
    return _PRODUCT_VERSION_CONTEXT_RE.search(prefix) is not None


def _is_internal_only_clause(
    clause: str,
    *,
    tool_patterns: tuple[re.Pattern[str], ...],
    call_patterns: tuple[re.Pattern[str], ...],
    method_context: bool,
    aliases: frozenset[str],
    references: frozenset[str],
) -> bool:
    """Classify only clauses whose remaining content is authoring plumbing."""

    if AUTHORING_TOKEN_RE.search(clause) is not None:
        return False
    residue = clause
    for pattern in (*tool_patterns, *call_patterns):
        residue = pattern.sub("", residue)
    residue = _PRIVATE_ALIAS_RE.sub(
        lambda match: "" if match.group(0) in aliases else match.group(0), residue
    )
    residue = _BARE_REFERENCE_EXPRESSION_RE.sub(
        lambda match: ""
        if all(
            ref.group("reference") in references
            for ref in _BARE_MODEL_REFERENCE_RE.finditer(match.group("expression"))
        )
        else match.group(0),
        residue,
    )
    if method_context:
        residue = _BARE_MODEL_REFERENCE_RE.sub(
            lambda match: ""
            if match.group("reference") in references
            else match.group(0),
            residue,
        )
    residue = _AUTHORING_PLUMBING_RE.sub("", residue)
    residue = re.sub(
        r"[\s`*_~+\-/\\|=,:;.!?\u3001\u3002\uFF0C\uFF1B\uFF1A\uFF01\uFF1F"
        r"\(\)\[\]{}\uFF08\uFF09\u2014]+",
        "",
        residue,
    )
    return not residue


def _normalize_sanitized_spacing(text: str) -> str:
    normalized = re.sub(r"[ \t]{2,}", " ", text)
    normalized = re.sub(
        r"[ \t]+(?=\[cite:[^\]\n]+\][ \t])",
        "",
        normalized,
        flags=re.IGNORECASE,
    )
    normalized = re.sub(
        r"[ \t]+([,.;:!?\u3002\uFF0C\uFF1B\uFF1A\uFF01\uFF1F])",
        r"\1",
        normalized,
    )
    return normalized


def _is_clause_separator(text: str, position: int) -> bool:
    character = text[position]
    if character in _CLAUSE_SEPARATOR_CHARACTERS:
        return True
    if character != ".":
        return False
    previous_is_digit = position > 0 and text[position - 1].isdigit()
    next_is_digit = position + 1 < len(text) and text[position + 1].isdigit()
    return not (previous_is_digit and next_is_digit)


def _split_authoring_clauses(text: str) -> list[tuple[str, str]]:
    marker_spans = tuple(
        (match.start(), match.end()) for match in AUTHORING_TOKEN_RE.finditer(text)
    )
    parts: list[tuple[str, str]] = []
    start = 0
    marker_index = 0
    for position in range(len(text)):
        while (
            marker_index < len(marker_spans)
            and position >= marker_spans[marker_index][1]
        ):
            marker_index += 1
        if (
            marker_index < len(marker_spans)
            and marker_spans[marker_index][0]
            <= position
            < marker_spans[marker_index][1]
        ):
            continue
        if not _is_clause_separator(text, position):
            continue
        parts.append((text[start:position], text[position]))
        start = position + 1
    parts.append((text[start:], ""))
    return parts


def _sanitize_clause_sequence(
    text: str,
    sanitize_clause: Callable[[str], str | None],
) -> str:
    # Removing a private clause must not merge previously separate Markdown
    # containers. Paragraph separators are structural, including when an entire
    # private paragraph disappears between two legitimate answer paragraphs.
    paragraphs = re.split(r"(\n[ \t]*\n+)", text)
    if len(paragraphs) > 1:
        return "".join(
            part if index % 2 else _sanitize_clause_sequence(part, sanitize_clause)
            for index, part in enumerate(paragraphs)
        )
    parts = _split_authoring_clauses(text)
    cleaned = tuple(sanitize_clause(clause) for clause, _ in parts)
    if all(clause is not None for clause in cleaned):
        return "".join(
            f"{clause}{separator}"
            for clause, (_, separator) in zip(cleaned, parts, strict=True)
            if clause is not None
        )

    kept_indices = tuple(
        index
        for index, clause in enumerate(cleaned)
        if clause is not None and clause.strip()
    )
    if not kept_indices:
        return ""

    output: list[str] = []
    previous_index: int | None = None
    for index in kept_indices:
        clause = cleaned[index]
        if clause is None:  # pragma: no cover - narrowed by kept_indices
            continue
        if previous_index is not None:
            separators = tuple(
                separator for _, separator in parts[previous_index:index] if separator
            )
            sentence_boundary = next(
                (
                    separator
                    for separator in separators
                    if separator in _SENTENCE_BOUNDARY_CHARACTERS
                ),
                None,
            )
            output.append(sentence_boundary or (separators[0] if separators else ""))
        output.append(clause)
        previous_index = index

    if previous_index is not None:
        trailing_separators = tuple(
            separator
            for _, separator in parts[previous_index:]
            if separator and separator in _SENTENCE_BOUNDARY_CHARACTERS
        )
        if trailing_separators:
            output.append(trailing_separators[-1])
    return "".join(output)


def _transform_outside_value_links(text: str, transform: Callable[[str], str]) -> str:
    parts: list[str] = []
    cursor = 0
    for link in VALUE_LINK_RE.finditer(text):
        parts.extend((transform(text[cursor : link.start()]), link.group(0)))
        cursor = link.end()
    parts.append(transform(text[cursor:]))
    return "".join(parts)
