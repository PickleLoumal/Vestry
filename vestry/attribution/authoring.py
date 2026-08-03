"""The model-facing evidence authoring boundary.

The model selects short, run-local ``vN`` references. This module is the only
adapter that resolves those references for streaming and canonical answer
compilation; downstream attribution code continues to use immutable evidence
handles and IDs.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass

from vestry.attribution.anchors import MARKER_RE
from vestry.attribution.contracts import (
    AttributionIssue,
    AttributionRunSnapshot,
    EvidenceHandle,
    EvidenceItem,
)
from vestry.attribution.quantity_parser import (
    ParsedVisibleQuantity,
    normalize_visible_unit,
    parse_visible_quantities,
)
from vestry.attribution.references import ModelEvidenceReferenceIndex

_PREVIEW_MARKER_PREFIXES = ("[value:", "[cite:", "[artifact:", "[proposal:")
_UNCLOSED_ATTRIBUTION_MARKER_RE = re.compile(
    r"\[(?P<kind>value|cite):[^\]\n]*(?=\n|$)",
    re.IGNORECASE,
)
_VALUE_MARKER_CLAUSE_BOUNDARY_RE = re.compile(
    r"\.(?!\d)|[!?\u3002\uFF01\uFF1F;\uFF1B\n]"
)
_REMOVED_VALUE_MARKER_SENTINEL = "\u2063"
_REMOVED_CITATION_MARKER_SENTINEL = "\u2064"
_MARKDOWN_VALUE_WRAPPER = r"(?:\*\*|__|~~|\*|_)"
_BETWEEN_QUANTITY_AND_MARKER_RE = re.compile(
    rf"(?:[ \t]|{_MARKDOWN_VALUE_WRAPPER})*\Z"
)
_PREFIXED_VALUE_MARKER_RE = re.compile(
    r"\b(?P<unit>[A-Z]{3})[ \t]+"
    rf"(?P<open>{_MARKDOWN_VALUE_WRAPPER})?"
    r"(?P<marker>\[value:(?P<reference>[^\]\n,]+)\])"
    rf"(?P<close>{_MARKDOWN_VALUE_WRAPPER})?",
    re.IGNORECASE,
)
_SUFFIXED_VALUE_MARKER_RE = re.compile(
    rf"(?P<open>{_MARKDOWN_VALUE_WRAPPER})?"
    r"(?P<marker>\[value:(?P<reference>[^\]\n,]+)\])"
    rf"(?P<close>{_MARKDOWN_VALUE_WRAPPER})?"
    r"[ \t]+(?P<unit>[A-Z]{3})\b",
    re.IGNORECASE,
)
_VALUE_MARKER_TOKEN_RE = re.compile(
    rf"(?P<open>{_MARKDOWN_VALUE_WRAPPER})?"
    r"(?P<marker>\[value:(?P<reference>[^\]\n,]+)\])"
    rf"(?P<close>{_MARKDOWN_VALUE_WRAPPER})?",
    re.IGNORECASE,
)
_ADJACENT_VALUE_RUN_RE = re.compile(
    r"\[value:(?P<first>[^\]\n,]+)\]"
    r"(?P<rest>(?:[ \t,，、]*\[value:[^\]\n,]+\])+)",  # noqa: RUF001
    re.IGNORECASE,
)
_ADJACENT_VALUE_REF_RE = re.compile(
    r"\[value:([^\]\n,]+)\]",
    re.IGNORECASE,
)
_EVIDENCE_FENCE_RE = re.compile(
    r"(?ms)^ {0,3}(?P<open_fence>`{3,}|~{3,})(?P<info>[^\n]*)\n"
    r"(?P<body>.*?)"
    r"^ {0,3}(?P<close_fence>`{3,}|~{3,})[ \t]*$"
)
_UNCLOSED_EVIDENCE_FENCE_RE = re.compile(
    r"(?ms)^ {0,3}(?P<fence>`{3,}|~{3,})(?P<info>[^\n]*)\n"
    r"(?P<body>.*)\Z"
)
_INLINE_EVIDENCE_CODE_RE = re.compile(
    r"(?P<fence>`+)(?P<body>[^\n]*?\[(?:value|cite):[^\]\n]+\][^\n]*?)"
    r"(?P=fence)",
    re.IGNORECASE,
)
_PARENTHETICAL_RE = re.compile(
    r"(?P<leading>[ \t]?)(?P<open>[\(\uFF08])"
    r"(?P<body>[^()\uFF08\uFF09\n]*)(?P<close>[\)\uFF09])"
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
_PRIVATE_CALL_ID_RE = re.compile(
    r"(?<![A-Za-z0-9_])(?:call|tool_call)_[A-Za-z0-9_-]+(?![A-Za-z0-9_])",
    re.IGNORECASE,
)
_BACKTICKED_MACHINE_IDENTIFIER_RE = re.compile(
    r"`(?P<identifier>[a-z][a-z0-9_]*_[a-z0-9_]+(?:@[0-9]+(?:\.[0-9]+)*)?)`",
    re.IGNORECASE,
)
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
_CLAUSE_SEPARATOR_CHARACTERS = ",\uFF0C;\uFF1B\u3002!?\uFF01\uFF1F\n"
_SENTENCE_BOUNDARY_CHARACTERS = "\u3002.!?\uFF01\uFF1F\n"
_UNAVAILABLE_VALUE_TEXT = "value unavailable"


@dataclass(frozen=True, slots=True)
class EvidenceAuthoringResult:
    markdown: str
    issues: tuple[AttributionIssue, ...]
    used_model_references: bool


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

    def render_preview(self, raw_markdown: str) -> str:
        """Render canonical values incrementally without exposing references."""

        raw_markdown = _withhold_trailing_private_identifier_prefix(
            raw_markdown,
            tool_names=self.internal_metadata.tool_names,
        )
        raw_markdown, _ = self._sanitize_internal_authoring_metadata(raw_markdown)
        visible_raw = self._normalize_authoring_surface(
            raw_markdown,
            include_unclosed_fence=True,
        )
        visible_raw = self._dedupe_redundant_value_units(visible_raw)
        visible_raw, _ = self._collapse_adjacent_value_markers(visible_raw)
        last_open = visible_raw.rfind("[")
        if last_open > visible_raw.rfind("]"):
            trailing = visible_raw[last_open:].lower()
            if any(
                prefix.startswith(trailing) or trailing.startswith(prefix)
                for prefix in _PREVIEW_MARKER_PREFIXES
            ):
                visible_raw = visible_raw[:last_open]

        def _replace_marker(match: re.Match[str]) -> str:
            if match.group("kind").lower() != "value":
                return _REMOVED_CITATION_MARKER_SENTINEL
            reference = match.group("ids").strip()
            display = self.display_for_reference(reference)
            if display is None:
                if _marker_clause_has_explicit_quantity(
                    visible_raw,
                    marker_start=match.start(),
                    marker_end=match.end(),
                ):
                    return _REMOVED_VALUE_MARKER_SENTINEL
                return _UNAVAILABLE_VALUE_TEXT
            return _display_without_repeated_prefix(
                display,
                raw_markdown=visible_raw,
                marker_start=match.start(),
            )

        return _remove_hidden_citation_sentinels(
            _remove_value_marker_sentinels(
                MARKER_RE.sub(_replace_marker, visible_raw)
            )
        )

    def normalize_draft(self, raw_markdown: str) -> EvidenceAuthoringResult:
        """Translate model refs into canonical aliases with claim-local issues."""

        raw_markdown, sanitization_issues = (
            self._sanitize_internal_authoring_metadata(raw_markdown)
        )
        used_model_references = any(
            match.group("kind").lower() in {"value", "cite"}
            and any(
                reference.strip() in self.references.evidence_by_reference
                for reference in match.group("ids").split(",")
            )
            for match in MARKER_RE.finditer(raw_markdown)
        )
        raw_markdown = self._normalize_authoring_surface(
            raw_markdown,
            include_unclosed_fence=False,
        )
        raw_markdown = self._dedupe_redundant_value_units(raw_markdown)
        raw_markdown, collapse_issues = self._collapse_adjacent_value_markers(
            raw_markdown
        )
        issues: list[AttributionIssue] = [
            *sanitization_issues,
            *collapse_issues,
        ]

        def _replace_marker(match: re.Match[str]) -> str:
            kind = match.group("kind").lower()
            if kind not in {"value", "cite"}:
                return match.group(0)
            references = tuple(
                reference.strip()
                for reference in match.group("ids").split(",")
                if reference.strip()
            )
            canonical_aliases = tuple(
                self.canonical_alias_for_reference(reference)
                for reference in references
            )
            unknown = tuple(
                reference
                for reference, canonical in zip(
                    references,
                    canonical_aliases,
                    strict=True,
                )
                if canonical is None
            )
            if kind == "value":
                if len(references) == 1 and not unknown:
                    canonical_alias = canonical_aliases[0]
                    if canonical_alias is None:  # pragma: no cover - narrowed above
                        raise AssertionError("resolved value reference lacks an alias")
                    return f"[value:{canonical_alias}]"
                issues.append(
                    AttributionIssue(
                        code=(
                            "UNKNOWN_EVIDENCE_ALIAS"
                            if unknown
                            else "INVALID_VALUE_MARKER"
                        ),
                        severity="warning",
                        message=(
                            "An exact value could not be bound to current-run "
                            "evidence; the unsupported value was withheld."
                        ),
                    )
                )
                if _marker_clause_has_explicit_quantity(
                    raw_markdown,
                    marker_start=match.start(),
                    marker_end=match.end(),
                ):
                    return _REMOVED_VALUE_MARKER_SENTINEL
                return _UNAVAILABLE_VALUE_TEXT

            known = tuple(
                canonical
                for canonical in canonical_aliases
                if canonical is not None
            )
            if unknown or not known:
                issues.append(
                    AttributionIssue(
                        code=(
                            "UNKNOWN_EVIDENCE_ALIAS"
                            if unknown
                            else "INVALID_CITATION_MARKER"
                        ),
                        severity="warning",
                        message=(
                            "A claim citation could not be fully bound to current-run "
                            "evidence; unsupported bindings were withheld."
                        ),
                    )
                )
            return f"[cite:{','.join(known)}]" if known else ""

        normalized = MARKER_RE.sub(_replace_marker, raw_markdown)

        def _replace_unclosed_marker(match: re.Match[str]) -> str:
            kind = match.group("kind").lower()
            issues.append(
                AttributionIssue(
                    code="MALFORMED_ATTRIBUTION_MARKER",
                    severity="warning",
                    message=(
                        f"An incomplete {kind} attribution marker was withheld "
                        "from the answer."
                    ),
                )
            )
            if kind != "value":
                return ""
            if _marker_clause_has_explicit_quantity(
                normalized,
                marker_start=match.start(),
                marker_end=match.end(),
            ):
                return _REMOVED_VALUE_MARKER_SENTINEL
            return _UNAVAILABLE_VALUE_TEXT

        normalized = _UNCLOSED_ATTRIBUTION_MARKER_RE.sub(
            _replace_unclosed_marker,
            normalized,
        )
        return EvidenceAuthoringResult(
            markdown=_remove_value_marker_sentinels(normalized),
            issues=tuple(issues),
            used_model_references=used_model_references,
        )

    def _sanitize_internal_authoring_metadata(
        self,
        raw_markdown: str,
    ) -> tuple[str, tuple[AttributionIssue, ...]]:
        """Remove private plumbing without deleting adjacent answer semantics."""

        current_references = frozenset(self.references.evidence_by_reference)
        metadata = self.internal_metadata
        if not current_references and not any(
            (metadata.tool_names, metadata.call_ids, metadata.aliases)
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

        def _sanitize_clause(clause: str) -> str | None:
            nonlocal removed_reference, removed_tool_name
            method_context = bool(_METHOD_CONTEXT_RE.search(clause))
            replacement = "公式计算" if _contains_cjk(clause) else "the calculation"
            has_private_identifier = False

            def _sanitize_visible_segment(segment: str) -> str:
                nonlocal has_private_identifier
                nonlocal removed_reference, removed_tool_name
                sanitized_segment = segment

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
                    has_private_identifier = True
                    removed_reference = True
                    return f"[cite:{alias}]" if alias in metadata.aliases else ""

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
                    if len(known) != len(references) and not method_context:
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
                    if reference not in current_references and not method_context:
                        return match.group(0)
                    if reference in current_references and not method_context:
                        return match.group(0)
                    has_private_identifier = True
                    removed_reference = True
                    return (
                        f"[cite:{reference}]"
                        if reference in current_references
                        else ""
                    )

                sanitized_segment = _transform_outside_markers(
                    sanitized_segment,
                    lambda visible: _BARE_MODEL_REFERENCE_RE.sub(
                        _replace_reference,
                        visible,
                    ),
                )

                if method_context:
                    sanitized_segment, count = _PRIVATE_CALL_ID_RE.subn(
                        replacement,
                        sanitized_segment,
                    )
                    if count:
                        has_private_identifier = True
                        removed_reference = True

                    def _replace_machine_identifier(_match: re.Match[str]) -> str:
                        nonlocal has_private_identifier, removed_tool_name
                        has_private_identifier = True
                        removed_tool_name = True
                        return replacement

                    sanitized_segment = _BACKTICKED_MACHINE_IDENTIFIER_RE.sub(
                        _replace_machine_identifier,
                        sanitized_segment,
                    )
                return sanitized_segment

            sanitized_clause = _transform_outside_markers(
                clause,
                _sanitize_visible_segment,
            )
            if not has_private_identifier:
                return clause
            if _is_internal_only_clause(
                clause,
                tool_patterns=tool_patterns,
                call_patterns=call_patterns,
                method_context=method_context,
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

    def _dedupe_redundant_value_units(self, raw_markdown: str) -> str:
        def _replace(match: re.Match[str]) -> str:
            reference = match.group("reference").strip()
            display = self.display_for_reference(reference)
            if display is None:
                return match.group(0)
            display_unit = re.match(
                r"^(?P<unit>[A-Z]{3})\b",
                display,
                re.IGNORECASE,
            )
            if (
                display_unit is None
                or display_unit.group("unit").upper()
                != match.group("unit").upper()
            ):
                return match.group(0)
            return "".join(
                (
                    match.group("open") or "",
                    match.group("marker"),
                    match.group("close") or "",
                )
            )

        without_prefixes = _PREFIXED_VALUE_MARKER_RE.sub(
            _replace,
            raw_markdown,
        )
        without_units = _SUFFIXED_VALUE_MARKER_RE.sub(_replace, without_prefixes)
        return self._strip_adjacent_display_copies(without_units)

    def _strip_adjacent_display_copies(self, raw_markdown: str) -> str:
        """Remove prose that duplicates a marker's canonical display value."""

        parts: list[str] = []
        cursor = 0
        for match in _VALUE_MARKER_TOKEN_RE.finditer(raw_markdown):
            reference = match.group("reference").strip()
            display = self.display_for_reference(reference)
            preceding = raw_markdown[cursor : match.start()]
            if display is not None:
                strip_before = _redundant_display_prefix_len(preceding, display)
                if strip_before:
                    preceding = preceding[:-strip_before]
            parts.append(preceding)
            parts.append(match.group(0))
            cursor = match.end()
            if display is None:
                continue
            following = raw_markdown[cursor:]
            strip_after = _redundant_display_suffix_len(following, display)
            if strip_after:
                cursor += strip_after
        parts.append(raw_markdown[cursor:])
        return "".join(parts)

    def _collapse_adjacent_value_markers(
        self,
        raw_markdown: str,
    ) -> tuple[str, tuple[AttributionIssue, ...]]:
        """Fold adjacent same-amount ``[value:]`` stacks into evidence pointers.

        Source/引用 columns often stack several value markers that share one
        display amount. Value markers render amounts; citation markers point at
        evidence. A run is only collapsible when every ref resolves to the same
        display value, so ``[value:v1]、[value:v2]`` enumerating two different
        amounts stays untouched. The amount itself is only dropped when another
        value marker still renders it; otherwise the first ref keeps rendering
        it and the remaining refs become one citation group.
        """

        issues: list[AttributionIssue] = []
        marker_spans = tuple(
            (
                match.start(),
                match.end(),
                self.display_for_reference(match.group(1).strip()),
            )
            for match in _ADJACENT_VALUE_REF_RE.finditer(raw_markdown)
        )

        def _rendered_outside(display: str, start: int, end: int) -> bool:
            return any(
                marker_display == display
                and (marker_end <= start or marker_start >= end)
                for marker_start, marker_end, marker_display in marker_spans
            )

        def _flag() -> None:
            issues.append(
                AttributionIssue(
                    code="ADJACENT_VALUE_MARKERS_COLLAPSED",
                    severity="info",
                    message=(
                        "Adjacent markers rendering one amount were folded into a "
                        "single quantity and citation group. Use [value:vN] only "
                        "where the amount should be visible, and [cite:vN,...] "
                        "when pointing at evidence."
                    ),
                )
            )

        def _replace(match: re.Match[str]) -> str:
            references = [
                item.group(1).strip()
                for item in _ADJACENT_VALUE_REF_RE.finditer(match.group(0))
            ]
            displays = {self.display_for_reference(item) for item in references}
            if len(displays) != 1 or None in displays:
                return match.group(0)
            display = displays.pop()
            if display is None:  # pragma: no cover - narrowed above
                raise AssertionError("collapsible run must resolve one display")
            ordered = tuple(dict.fromkeys(references))
            _flag()
            if len(ordered) == 1:
                return f"[value:{ordered[0]}]"
            if _rendered_outside(display, match.start(), match.end()):
                return f"[cite:{','.join(ordered)}]"
            return f"[value:{ordered[0]}][cite:{','.join(ordered[1:])}]"

        return _ADJACENT_VALUE_RUN_RE.sub(_replace, raw_markdown), tuple(issues)

    def _normalize_authoring_surface(
        self,
        raw_markdown: str,
        *,
        include_unclosed_fence: bool,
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
            if (
                MARKER_RE.search(body) is None
                and not self._looks_like_factual_table(body, info=match.group("info"))
            ):
                return match.group(0)
            return body.rstrip() + "\n"

        normalized = _EVIDENCE_FENCE_RE.sub(_unwrap, raw_markdown)
        if include_unclosed_fence:
            normalized = _UNCLOSED_EVIDENCE_FENCE_RE.sub(_unwrap, normalized)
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


def _withhold_trailing_private_identifier_prefix(
    text: str,
    *,
    tool_names: frozenset[str],
) -> str:
    """Buffer a streamed tool-name prefix until it can be classified safely."""

    if not tool_names:
        return text
    match = re.search(
        r"(?P<tick>`?)(?P<prefix>[a-z][a-z0-9_@.]*)$",
        text,
        re.IGNORECASE,
    )
    if match is None:
        return text
    prefix = match.group("prefix").casefold()
    if not any(
        tool_name.casefold().startswith(prefix)
        and tool_name.casefold() != prefix
        for tool_name in tool_names
    ):
        return text
    local_context = text[max(0, match.start() - 48) : match.start()]
    inside_inline_code = text[: match.start("prefix")].count("`") % 2 == 1
    if not inside_inline_code and _METHOD_CONTEXT_RE.search(local_context) is None:
        return text
    return text[: match.start()]


def _transform_outside_markers(
    text: str,
    transform: Callable[[str], str],
) -> str:
    parts: list[str] = []
    cursor = 0
    for marker in MARKER_RE.finditer(text):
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
) -> bool:
    """Classify only clauses whose remaining content is authoring plumbing."""

    if MARKER_RE.search(clause) is not None:
        return False
    residue = clause
    for pattern in (*tool_patterns, *call_patterns):
        residue = pattern.sub("", residue)
    residue = _PRIVATE_ALIAS_RE.sub("", residue)
    residue = _BARE_REFERENCE_EXPRESSION_RE.sub("", residue)
    if method_context:
        residue = _BARE_MODEL_REFERENCE_RE.sub("", residue)
        residue = _PRIVATE_CALL_ID_RE.sub("", residue)
        residue = _BACKTICKED_MACHINE_IDENTIFIER_RE.sub("", residue)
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
        (match.start(), match.end()) for match in MARKER_RE.finditer(text)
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
                separator
                for _, separator in parts[previous_index:index]
                if separator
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


def _display_without_repeated_prefix(
    display: str,
    *,
    raw_markdown: str,
    marker_start: int,
) -> str:
    match = re.match(r"^(?P<unit>[A-Z]{3})\s+", display, re.IGNORECASE)
    if match is None:
        return display
    preceding = raw_markdown[:marker_start].rstrip()
    unit = match.group("unit")
    if not re.search(rf"\b{re.escape(unit)}$", preceding, re.IGNORECASE):
        return display
    return display[match.end() :]


def _marker_clause_has_explicit_quantity(
    raw_markdown: str,
    *,
    marker_start: int,
    marker_end: int,
) -> bool:
    previous_boundaries = tuple(
        _VALUE_MARKER_CLAUSE_BOUNDARY_RE.finditer(
            raw_markdown,
            0,
            marker_start,
        )
    )
    clause_start = previous_boundaries[-1].end() if previous_boundaries else 0
    next_boundary = _VALUE_MARKER_CLAUSE_BOUNDARY_RE.search(
        raw_markdown,
        marker_end,
    )
    clause_end = (
        next_boundary.start() if next_boundary is not None else len(raw_markdown)
    )
    clause_without_marker = (
        raw_markdown[clause_start:marker_start]
        + raw_markdown[marker_end:clause_end]
    )
    return bool(parse_visible_quantities(clause_without_marker))


def _remove_hidden_citation_sentinels(text: str) -> str:
    sentinel = re.escape(_REMOVED_CITATION_MARKER_SENTINEL)
    without_punctuation_gap = re.sub(
        rf"[ \t]*{sentinel}(?=[,.;:!?\u3002\uFF0C\uFF1B\uFF1A\uFF01\uFF1F])",
        "",
        text,
    )
    with_joined_words = re.sub(
        rf"[ \t]+{sentinel}[ \t]+",
        " ",
        without_punctuation_gap,
    )
    return with_joined_words.replace(_REMOVED_CITATION_MARKER_SENTINEL, "")


def _remove_value_marker_sentinels(text: str) -> str:
    sentinel = re.escape(_REMOVED_VALUE_MARKER_SENTINEL)
    without_punctuation_gap = re.sub(
        rf"[ \t]*{sentinel}[ \t]*(?=[.,;:!?\u3002\uFF01\uFF1F])",
        "",
        text,
    )
    return re.sub(
        rf"[ \t]*{sentinel}[ \t]*",
        " ",
        without_punctuation_gap,
    )


def _quantity_matches_display(
    quantity: ParsedVisibleQuantity,
    display: str,
) -> bool:
    expected = parse_visible_quantities(display)
    if len(expected) != 1:
        return _normalize_display_surface(
            quantity.surface
        ) == _normalize_display_surface(display)
    target = expected[0]
    if quantity.decimal_value != target.decimal_value:
        return False
    quantity_unit = normalize_visible_unit(quantity.unit)
    target_unit = normalize_visible_unit(target.unit)
    if target_unit is None:
        return quantity_unit is None
    return quantity_unit in {None, target_unit}


def _normalize_display_surface(text: str) -> str:
    return re.sub(r"[\s,]", "", text).casefold()


def _redundant_display_prefix_len(preceding: str, display: str) -> int:
    if not preceding or not display:
        return 0
    quantities = parse_visible_quantities(preceding)
    if not quantities:
        return 0
    candidate = quantities[-1]
    between = preceding[candidate.end :]
    if between and _BETWEEN_QUANTITY_AND_MARKER_RE.fullmatch(between) is None:
        return 0
    if not _quantity_matches_display(candidate, display):
        return 0
    return len(preceding) - candidate.start


def _redundant_display_suffix_len(following: str, display: str) -> int:
    if not following or not display:
        return 0
    bridge = re.match(rf"(?:[ \t]|{_MARKDOWN_VALUE_WRAPPER})*", following)
    bridge_end = bridge.end() if bridge is not None else 0
    remainder = following[bridge_end:]
    quantities = parse_visible_quantities(remainder)
    if not quantities:
        return 0
    candidate = quantities[0]
    if candidate.start != 0:
        return 0
    if not _quantity_matches_display(candidate, display):
        return 0
    trailing = remainder[candidate.end :]
    trailing_wrappers = re.match(
        rf"(?:{_MARKDOWN_VALUE_WRAPPER})*",
        trailing,
    )
    wrapper_len = trailing_wrappers.end() if trailing_wrappers is not None else 0
    return bridge_end + candidate.end + wrapper_len


__all__ = [
    "EvidenceAuthoringResolver",
    "EvidenceAuthoringResult",
]
