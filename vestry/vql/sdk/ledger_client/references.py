"""Immutable source coordinates used by VQL expressions and mutations."""

from dataclasses import dataclass

from .data import RuntimeTable, RuntimeValueCell


@dataclass(frozen=True, slots=True)
class SourceReference:
    ref: str


def reference(
    source: str | RuntimeTable | RuntimeValueCell | SourceReference,
) -> SourceReference:
    """Retain the source identity for a VQL input; no answer is constructed."""
    if isinstance(source, SourceReference):
        return source
    if isinstance(source, RuntimeValueCell):
        return SourceReference(source.ref)
    return SourceReference(source if isinstance(source, str) else source["ref"])
