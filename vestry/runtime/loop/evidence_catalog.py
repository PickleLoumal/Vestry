"""Model-facing projection of the canonical attribution frontier."""

from __future__ import annotations

from collections.abc import Collection
from decimal import Decimal

from vestry.attribution.contracts import AttributionRunSnapshot, EvidenceItem
from vestry.attribution.references import (
    EvidenceRecord,
    EvidenceRecordIndex,
    ModelEvidenceReferenceIndex,
)

ATTRIBUTION_CATALOG_DELTA_MAX_ITEMS = 64
ATTRIBUTION_CATALOG_DELTA_MAX_CHARS = 12_000
# A ready-to-copy [cite:…] pointer is only worth its prompt cost for small
# groups; long repeated-amount runs report their size instead.
IDENTICAL_DISPLAY_POINTER_MAX_REFS = 6


def _quantity_identities(
    item: EvidenceItem,
) -> tuple[tuple[Decimal, str, str], ...]:
    quantity = item.quantity
    if quantity is None:
        return ()
    identities = [
        (
            quantity.decimal_value,
            quantity.canonical_unit.casefold(),
            quantity.dimension,
        )
    ]
    identities.extend(
        (
            presentation.display_decimal,
            presentation.canonical_unit.casefold(),
            quantity.dimension,
        )
        for presentation in item.presentations
    )
    return tuple(dict.fromkeys(identities))


def _semantic_identity(item: EvidenceItem) -> tuple[str, ...] | None:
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


def handle_required_evidence_ids(
    snapshot: AttributionRunSnapshot,
) -> frozenset[str]:
    """Return snapshot evidence IDs that require explicit ref selection."""

    available_ids = {handle.evidence_id for handle in snapshot.handles}
    evidence_by_quantity: dict[
        tuple[Decimal, str, str],
        list[tuple[str, tuple[str, ...] | None]],
    ] = {}
    for item in snapshot.evidence:
        if item.evidence_id not in available_ids:
            continue
        for identity in _quantity_identities(item):
            evidence_by_quantity.setdefault(identity, []).append(
                (item.evidence_id, _semantic_identity(item))
            )
    ambiguous_ids = {
        evidence_id
        for candidates in evidence_by_quantity.values()
        if len(
            {
                semantic if semantic is not None else ("evidence", evidence_id)
                for evidence_id, semantic in candidates
            }
        )
        > 1
        for evidence_id, _semantic in candidates
    }
    formula_output_ids = {
        formula.output_evidence_id
        for formula in snapshot.formulas
        if formula.output_evidence_id in available_ids
    }
    literal_ids = {
        item.evidence_id
        for item in snapshot.evidence
        if item.evidence_id in available_ids and item.literal is not None
    }
    return frozenset(ambiguous_ids | formula_output_ids | literal_ids)


def _catalog_line(
    item: EvidenceItem,
    *,
    reference: str,
    handle_required: bool,
    identical_display_refs: tuple[str, ...] = (),
) -> str:
    scope = item.quantity
    marker = (
        f"[value:{reference}]" if item.quantity is not None else f"[cite:{reference}]"
    )
    qualifiers = [f"field={item.locator}"]
    if handle_required:
        qualifiers.insert(0, "binding=handle_required")
    if len(identical_display_refs) > IDENTICAL_DISPLAY_POINTER_MAX_REFS:
        qualifiers.append(f"identical_display_count={len(identical_display_refs)}")
    elif identical_display_refs:
        qualifiers.append(f"source_pointer=[cite:{','.join(identical_display_refs)}]")
    if scope is not None and scope.temporal_scope:
        qualifiers.append(f"time={scope.temporal_scope}")
    if scope is not None and scope.entity_scope:
        qualifiers.append(f"entity={scope.entity_scope}")
    if scope is not None and scope.measure:
        qualifiers.append(f"measure={scope.measure}")
    if scope is not None and scope.aggregation:
        qualifiers.append(f"aggregation={scope.aggregation}")
    if scope is not None and scope.scenario_id:
        qualifiers.append(f"scenario={scope.scenario_id}")
    if item.source_authority is not None:
        qualifiers.append(f"authority={item.source_authority}")
    if scope is not None and scope.semantic_key is not None:
        semantic = scope.semantic_key
        qualifiers.append(f"metric_id={semantic.metric_id}")
        if semantic.period_id:
            qualifiers.append(f"period_id={semantic.period_id}")
    if item.literal is not None:
        literal_key = item.literal.semantic_key
        qualifiers.append(f"datatype={item.literal.datatype}")
        qualifiers.append(f"field_id={literal_key.field_id}")
        qualifiers.append(f"entity={literal_key.entity_id}")
        if literal_key.period_id:
            qualifiers.append(f"period_id={literal_key.period_id}")
    return f"- copy={marker}; {item.label} = {item.display_value}; " + "; ".join(
        qualifiers
    )


def _identical_display_groups(
    items: list[EvidenceItem],
    *,
    references: ModelEvidenceReferenceIndex,
) -> dict[str, tuple[str, ...]]:
    """Map each short ref to the ordered peer group sharing its display value."""

    by_display: dict[str, list[str]] = {}
    for item in items:
        if item.quantity is None:
            continue
        reference = references.reference_for_evidence_id(item.evidence_id)
        if reference is None:
            continue
        by_display.setdefault(item.display_value, []).append(reference)
    groups = {
        display: tuple(dict.fromkeys(refs))
        for display, refs in by_display.items()
        if len(refs) >= 2
    }
    result: dict[str, tuple[str, ...]] = {}
    for refs in groups.values():
        for reference in refs:
            result[reference] = refs
    return result


def _record_catalog_line(
    record: EvidenceRecord,
    *,
    references: ModelEvidenceReferenceIndex,
) -> str:
    qualifiers = [
        f"schema={record.schema_id}",
        f"record_id={record.record_id}",
    ]
    if record.collection_label:
        qualifiers.append(f"collection={record.collection_label}")
    fields = " | ".join(
        (
            ("[value:" if field.evidence.quantity is not None else "[cite:")
            + str(references.reference_for_evidence_id(field.evidence.evidence_id))
            + "] "
            f"{field.field_label}={field.evidence.display_value}"
        )
        for field in record.fields
    )
    return "- producer_record; " + "; ".join(qualifiers) + f"; fields=[{fields}]"


def format_evidence_catalog(
    snapshot: AttributionRunSnapshot,
    *,
    evidence_ids: Collection[str] | None = None,
    max_items: int | None = None,
    max_chars: int | None = None,
) -> str:
    """Render all or a selected delta from one canonical run snapshot."""

    selected_ids = set(evidence_ids) if evidence_ids is not None else None
    references = ModelEvidenceReferenceIndex.from_snapshot(snapshot)
    record_index = EvidenceRecordIndex.from_snapshot(snapshot)
    handle_required_ids = handle_required_evidence_ids(snapshot)
    record_candidates = [
        record
        for record in record_index.records
        if selected_ids is None
        or any(evidence_id in selected_ids for evidence_id in record.evidence_ids)
    ]
    candidates = [
        (index, item)
        for index, item in enumerate(snapshot.evidence)
        if references.reference_for_evidence_id(item.evidence_id) is not None
        and item.evidence_id not in record_index.grouped_evidence_ids
        and (selected_ids is None or item.evidence_id in selected_ids)
    ]
    # Ambiguous or derived quantities must remain selectable even when a large
    # tool frontier requires a compact index. Preserve snapshot order within
    # each priority class.
    candidates.sort(
        key=lambda candidate: (
            candidate[1].evidence_id not in handle_required_ids,
            candidate[0],
        )
    )
    candidate_items = [item for _, item in candidates]
    identical_display_by_ref = _identical_display_groups(
        candidate_items,
        references=references,
    )
    lines: list[str] = []
    partial = False
    rendered_chars = 0
    for record in record_candidates:
        line = _record_catalog_line(record, references=references)
        if max_items is not None and len(lines) >= max_items:
            partial = True
            continue
        additional_chars = len(line) + (1 if lines else 0)
        if max_chars is not None and rendered_chars + additional_chars > max_chars:
            partial = True
            continue
        lines.append(line)
        rendered_chars += additional_chars
    for _, item in candidates:
        reference = references.reference_for_evidence_id(item.evidence_id)
        if reference is None:
            continue
        line = _catalog_line(
            item,
            reference=reference,
            handle_required=item.evidence_id in handle_required_ids,
            identical_display_refs=identical_display_by_ref.get(reference, ()),
        )
        if max_items is not None and len(lines) >= max_items:
            partial = True
            continue
        additional_chars = len(line) + (1 if lines else 0)
        if max_chars is not None and rendered_chars + additional_chars > max_chars:
            partial = True
            continue
        lines.append(line)
        rendered_chars += additional_chars
    if not lines:
        return ""
    heading = "## AVAILABLE ATTRIBUTION EVIDENCE"
    if partial:
        heading += " (COMPACT, PARTIAL INDEX)"
    prelude = [heading]
    prelude.append(
        "For every producer-backed quantitative value in the final draft, use "
        "the complete copy=[value:vN] marker shown on its catalog line. The "
        "brackets and value: prefix are mandatory: [value:v7] is valid; [v7] "
        "is invalid. The server renders the canonical "
        "value during streaming; never copy the number or unit into the draft. "
        "Use prose or a real Markdown table, never a fenced code block. "
        "[value:vN] is only for a visible quantity; source/引用 columns and "
        "other evidence pointers must use [cite:vN,...]."
    )
    if identical_display_by_ref:
        prelude.append(
            "Refs marked source_pointer or identical_display_count share one "
            "rendered amount with other refs. Do not stack those [value:] "
            "markers side by side; keep one [value:vN] where the amount should "
            "appear and point at the group with [cite:vN,...]."
        )
    if record_candidates:
        prelude.append(
            "Producer record fields keep their own vN refs. When presenting a "
            "record, keep its scoped fields together and author every visible "
            "quantity with that field's [value:vN]."
        )
    if partial:
        lines.append(
            "Additional refs remain in the canonical attribution frontier "
            "and originating tool output; do not treat this index as complete."
        )
    footer = (
        "FINAL AUTHORING CHECK: copy complete [value:vN] or [cite:vN] markers "
        "exactly as shown. Never shorten either form to [vN]."
    )
    return "\n".join((*prelude, *lines, footer))


__all__ = [
    "ATTRIBUTION_CATALOG_DELTA_MAX_CHARS",
    "ATTRIBUTION_CATALOG_DELTA_MAX_ITEMS",
    "format_evidence_catalog",
    "handle_required_evidence_ids",
]
