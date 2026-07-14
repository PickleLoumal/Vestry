"""Canonical parsing and normalization for ordered assistant answer parts."""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable
from typing import Any

from pydantic import TypeAdapter, ValidationError

from .contracts import (
    AnalysisArtifactRefPart,
    AnalysisPart,
    AnalysisProposalRefPart,
    AnalysisRefPart,
    AnalysisTextPart,
)

_INLINE_TOKEN_RE = re.compile(
    r"[\{\uff5b]{2}\s*(FACT|ARTIFACT|PROPOSAL)\s*[:\uff1a]\s*"
    r"([^}\uff5d]+?)\s*[\}\uff5d]{2}",
    re.IGNORECASE,
)
_PART_ADAPTER = TypeAdapter(AnalysisPart)


class ProposalAnchorInvariantError(ValueError):
    """Raised when a v2 answer does not match its proposal-group surfaces."""


def _append_part(parts: list[AnalysisPart], part: AnalysisPart) -> None:
    if (
        isinstance(part, AnalysisTextPart)
        and parts
        and isinstance(parts[-1], AnalysisTextPart)
    ):
        parts[-1] = AnalysisTextPart(text=parts[-1].text + part.text)
        return
    parts.append(part)


def analysis_parts_from_markdown(markdown: str) -> tuple[AnalysisPart, ...]:
    """Parse inline reference tokens without moving or synthesizing anchors."""

    if markdown == "":
        return ()

    parts: list[AnalysisPart] = []
    last_index = 0
    for match in _INLINE_TOKEN_RE.finditer(markdown):
        token_index = match.start()
        token_kind = (match.group(1) or "").upper()
        reference_id = (match.group(2) or "").strip()
        if token_index > last_index:
            _append_part(parts, AnalysisTextPart(text=markdown[last_index:token_index]))

        if not reference_id:
            _append_part(parts, AnalysisTextPart(text=match.group(0)))
        elif token_kind == "FACT":
            _append_part(parts, AnalysisRefPart(fact_id=reference_id))
        elif token_kind == "ARTIFACT":
            _append_part(parts, AnalysisArtifactRefPart(artifact_id=reference_id))
        else:
            _append_part(parts, AnalysisProposalRefPart(group_id=reference_id))
        last_index = match.end()

    if last_index < len(markdown):
        _append_part(parts, AnalysisTextPart(text=markdown[last_index:]))
    return tuple(parts) if parts else (AnalysisTextPart(text=markdown),)


def dump_analysis_parts(
    parts: tuple[AnalysisPart, ...] | list[AnalysisPart],
) -> list[dict[str, Any]]:
    return [part.model_dump(mode="json") for part in parts]


def normalize_analysis_parts_json(value: Any) -> list[dict[str, Any]] | None:
    """Normalize stored parts and recover anchors embedded in legacy text parts."""

    if not isinstance(value, list):
        return None

    normalized: list[AnalysisPart] = []
    for raw in value:
        if not isinstance(raw, dict):
            continue
        if raw.get("type") == "text" and isinstance(raw.get("text"), str):
            for part in analysis_parts_from_markdown(raw["text"]):
                _append_part(normalized, part)
            continue
        try:
            part = _PART_ADAPTER.validate_python(raw)
        except ValidationError:
            continue
        _append_part(normalized, part)
    return dump_analysis_parts(normalized)


def validate_proposal_anchor_invariants(
    parts: Iterable[AnalysisPart],
    *,
    expected_group_ids: Iterable[str],
) -> None:
    """Require one exact inline anchor for every successful proposal group.

    This is the strict v2 write-time contract. Legacy history without an anchor is
    adapted only at read/render time and must not pass through this validator.
    """

    expected = {group_id.strip() for group_id in expected_group_ids if group_id.strip()}
    anchor_counts = Counter(
        part.group_id for part in parts if isinstance(part, AnalysisProposalRefPart)
    )
    anchored = set(anchor_counts)
    missing = sorted(expected - anchored)
    unknown = sorted(anchored - expected)
    duplicates = sorted(
        group_id for group_id, count in anchor_counts.items() if count != 1
    )
    if not missing and not unknown and not duplicates:
        return

    details: list[str] = []
    if missing:
        details.append(f"missing={missing!r}")
    if unknown:
        details.append(f"unknown={unknown!r}")
    if duplicates:
        details.append(f"duplicate={duplicates!r}")
    raise ProposalAnchorInvariantError(
        "Proposal anchor invariant violated: " + "; ".join(details)
    )


__all__ = [
    "ProposalAnchorInvariantError",
    "analysis_parts_from_markdown",
    "dump_analysis_parts",
    "normalize_analysis_parts_json",
    "validate_proposal_anchor_invariants",
]
