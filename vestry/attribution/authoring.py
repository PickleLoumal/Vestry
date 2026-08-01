"""The model-facing evidence authoring boundary.

The model selects short, run-local ``vN`` references. This module is the only
adapter that resolves those references for streaming and canonical answer
compilation; downstream attribution code continues to use immutable evidence
handles and IDs.
"""

from __future__ import annotations

import re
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
_UNAVAILABLE_VALUE_TEXT = "value unavailable"


@dataclass(frozen=True, slots=True)
class EvidenceAuthoringResult:
    markdown: str
    issues: tuple[AttributionIssue, ...]
    used_value_references: bool


@dataclass(frozen=True, slots=True)
class EvidenceAuthoringResolver:
    """Resolve one snapshot's model references across every answer surface."""

    snapshot: AttributionRunSnapshot
    references: ModelEvidenceReferenceIndex

    @classmethod
    def from_snapshot(
        cls,
        snapshot: AttributionRunSnapshot,
    ) -> EvidenceAuthoringResolver:
        return cls(
            snapshot=snapshot,
            references=ModelEvidenceReferenceIndex.from_snapshot(snapshot),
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
                return ""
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

        return _remove_value_marker_sentinels(
            MARKER_RE.sub(_replace_marker, visible_raw)
        )

    def normalize_draft(self, raw_markdown: str) -> EvidenceAuthoringResult:
        """Translate model refs into canonical aliases with claim-local issues."""

        used_value_references = any(
            match.group("kind").lower() == "value"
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
        issues: list[AttributionIssue] = list(collapse_issues)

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
            used_value_references=used_value_references,
        )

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
