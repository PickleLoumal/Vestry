"""Canonical answer-anchor grammar for the attribution pipeline.

Single source of truth for the authoring syntax the attribution compiler
parses out of model/tool answer text:

- inline anchors: ``[fact:<alias>]`` renders the source-owned label and value;
  ``[value:<alias>]`` renders a value and ``[cite:<alias>[,<alias>...]]`` a citation.
- result anchors: ``[Result](result:<reference>)`` embed a table as a standalone block
  or cite that result when used inline.
- block anchors:  ``[artifact:<artifact_id>]`` and ``[proposal:<group_id>]``,
  which must be the only content of their Markdown block and compile into
  ``ArtifactRefBlock`` / ``ProposalRefBlock``.

Every producer of an anchor (proposal tools, artifact tools, server-owned
answer construction) must author it through these helpers. No other module
may spell the grammar by hand; the compiler imports ``MARKER_RE`` from here
so parsing and authoring can never diverge again.
"""

from __future__ import annotations

import re

from vestry.vql.coordinates import RESULT_REFERENCE_PATTERN, RESULT_ROOT_PATTERN
from vestry.vql.sdk.ledger_client.presentation import value_link

RESULT_ANCHOR_REFERENCE_PATTERN = rf"(?:v[1-9][0-9]*|{RESULT_ROOT_PATTERN})"

MARKER_RE = re.compile(
    r"\[(?P<kind>fact|value|cite|artifact|proposal):(?P<ids>[^\[\]\n]+)\]",
    re.IGNORECASE,
)

# Native Markdown links carry the authored text and its evidence identity in
# one occurrence. The compiler validates the parsed label, never nearby prose.
REFERENCE_LINK_RE = re.compile(
    r"\[(?P<label>(?:\\.|[^\[\]\\\n])*)\]"
    r"\((?P<link_kind>value|result):(?P<reference>[^()\s]+)\)",
    re.IGNORECASE,
)

# Block anchors are standalone Markdown paragraphs. Producers that emit more
# than one anchor must separate them with a blank line so each parses as its
# own block.
BLOCK_ANCHOR_SEPARATOR = "\n\n"

BLOCK_ANCHOR_RENDER_CONTRACT = (
    "Place answer_token exactly once in the final answer, on its own line "
    "with a blank line before and after it, at the semantic position where "
    "the card belongs. Text before the token renders above the card and text "
    "after it renders below; keep any relative wording consistent with that "
    "position."
)


def _validated_reference_id(reference_id: str, *, kind: str) -> str:
    normalized = reference_id.strip()
    if not normalized or re.search(r"[\[\]\n,]", normalized):
        raise ValueError(f"Invalid {kind} anchor reference id: {reference_id!r}")
    return normalized


def proposal_anchor(group_id: str) -> str:
    """Author the canonical block anchor for a proposal group."""
    return f"[proposal:{_validated_reference_id(group_id, kind='proposal')}]"


def artifact_anchor(artifact_id: str) -> str:
    """Author the canonical block anchor for an inline artifact."""
    return f"[artifact:{_validated_reference_id(artifact_id, kind='artifact')}]"


def result_anchor(reference: str) -> str:
    if re.fullmatch(RESULT_ANCHOR_REFERENCE_PATTERN, reference) is None:
        raise ValueError("A result anchor requires a result evidence reference")
    return f"[Result](result:{reference})"


def value_anchor(alias: str, display: str | None = None) -> str:
    """Select the canonical display, or bind an explicitly authored label."""
    if re.fullmatch(rf"(?:[A-Za-z0-9_.-]+|{RESULT_REFERENCE_PATTERN})", alias) is None:
        raise ValueError("Invalid value annotation reference")
    if display is None:
        return f"[value:{alias}]"
    if not display:
        raise ValueError("Value annotations require a nonempty inline display")
    return value_link(alias, display)


def fact_anchor(reference: str) -> str:
    """Select a source-owned fact, including its producer label."""
    return value_anchor(reference).replace("[value:", "[fact:", 1)


__all__ = [
    "BLOCK_ANCHOR_RENDER_CONTRACT",
    "BLOCK_ANCHOR_SEPARATOR",
    "MARKER_RE",
    "REFERENCE_LINK_RE",
    "artifact_anchor",
    "fact_anchor",
    "proposal_anchor",
    "result_anchor",
    "value_anchor",
]
