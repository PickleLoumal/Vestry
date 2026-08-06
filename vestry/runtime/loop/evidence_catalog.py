"""Model-facing projection of the canonical attribution frontier."""

from __future__ import annotations

import json
import re
from collections.abc import Collection
from dataclasses import dataclass
from decimal import Decimal

from vestry.attribution.contracts import AttributionRunSnapshot, EvidenceItem
from vestry.attribution.references import (
    EvidenceRecord,
    EvidenceRecordIndex,
    ModelEvidenceReferenceIndex,
)
from vestry.runtime.transcript_items import contextual_user_message

RUNTIME_EVIDENCE_UPDATE_HEADER = (
    "Runtime evidence update from completed tools; the original user request "
    "is unchanged."
)
_MODEL_REFERENCE_MARKER_RE = re.compile(
    r"\[(?:value|cite):(?P<refs>v[1-9][0-9]*(?:\s*,\s*v[1-9][0-9]*)*)\]"
)


@dataclass(frozen=True, slots=True)
class EvidenceCatalogProjection:
    text: str
    evidence_ids: frozenset[str]


def _expand_evidence_selection(
    snapshot: AttributionRunSnapshot,
    evidence_ids: Collection[str],
) -> frozenset[str]:
    selected = set(evidence_ids)
    formula_by_output = {
        formula.output_evidence_id: formula for formula in snapshot.formulas
    }
    records = EvidenceRecordIndex.from_snapshot(snapshot).records
    changed = True
    while changed:
        changed = False
        for evidence_id in tuple(selected):
            formula = formula_by_output.get(evidence_id)
            if formula is not None:
                before = len(selected)
                selected.update(formula.input_evidence_ids)
                changed = changed or len(selected) != before
        for record in records:
            if selected.intersection(record.evidence_ids):
                before = len(selected)
                selected.update(record.evidence_ids)
                changed = changed or len(selected) != before
    return frozenset(selected)


def select_initial_evidence_ids(
    snapshot: AttributionRunSnapshot,
) -> frozenset[str]:
    """Select the initial model working set without mutating canonical evidence.

    Retrieval must materialize selected historical facts into the current run.
    Imported historical evidence remains durable but does not silently enter the
    model projection merely because it exists in the attribution snapshot.
    """

    selected = {
        item.evidence_id
        for item in snapshot.evidence
        if item.origin_run_id == snapshot.run_id
    }
    return _expand_evidence_selection(snapshot, selected)


def evidence_ids_referenced_by_provider_input(
    snapshot: AttributionRunSnapshot,
    provider_input: Collection[object],
) -> frozenset[str]:
    """Resolve only evidence refs already exposed by a bounded model projection."""

    rendered = json.dumps(
        list(provider_input),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )
    references = ModelEvidenceReferenceIndex.from_snapshot(snapshot)
    selected: set[str] = set()
    for match in _MODEL_REFERENCE_MARKER_RE.finditer(rendered):
        for reference in match.group("refs").split(","):
            evidence = references.evidence_by_reference.get(reference.strip())
            if evidence is not None:
                selected.add(evidence.evidence_id)
    return _expand_evidence_selection(snapshot, selected)


def runtime_evidence_update_message(catalog: str) -> dict[str, str]:
    """Build the provider-compatible internal evidence continuation message."""

    return contextual_user_message(
        source="runtime_evidence_update",
        content=f"{RUNTIME_EVIDENCE_UPDATE_HEADER}\n\n{catalog}",
    )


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
) -> str:
    scope = item.quantity
    marker = (
        f"[value:{reference}]" if item.quantity is not None else f"[cite:{reference}]"
    )
    qualifiers = [f"field={item.locator}"]
    if handle_required:
        qualifiers.insert(0, "binding=handle_required")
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


def project_evidence_catalog(
    snapshot: AttributionRunSnapshot,
    *,
    evidence_ids: Collection[str] | None = None,
) -> EvidenceCatalogProjection:
    """Project the complete selected canonical evidence frontier."""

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
    # Keep refs requiring explicit binding near the front while preserving
    # canonical snapshot order inside each class.
    candidates.sort(
        key=lambda candidate: (
            candidate[1].evidence_id not in handle_required_ids,
            candidate[0],
        )
    )
    lines: list[tuple[str, tuple[str, ...]]] = []
    for record in record_candidates:
        line = _record_catalog_line(record, references=references)
        lines.append((line, record.evidence_ids))
    for _, item in candidates:
        reference = references.reference_for_evidence_id(item.evidence_id)
        if reference is None:
            continue
        line = _catalog_line(
            item,
            reference=reference,
            handle_required=item.evidence_id in handle_required_ids,
        )
        lines.append((line, (item.evidence_id,)))
    if not lines:
        return EvidenceCatalogProjection(text="", evidence_ids=frozenset())
    prelude = [
        "## AVAILABLE ATTRIBUTION EVIDENCE",
        (
            "For every producer-backed quantitative value in the final draft, "
            "use the complete copy=[value:vN] marker shown on its catalog line. "
            "The brackets and value: prefix are mandatory: [value:v7] is valid; "
            "[v7] is invalid. The server renders the canonical value during "
            "streaming; never copy the number or unit into the draft. Use prose "
            "or a real Markdown table, never a fenced code block. [value:vN] is "
            "only for a visible quantity; source/引用 columns and other evidence "
            "pointers must use [cite:vN,...]."
        ),
    ]
    if record_candidates:
        prelude.append(
            "Producer record fields keep their own vN refs. When presenting a "
            "record, keep its scoped fields together and author every visible "
            "quantity with that field's [value:vN]."
        )
    footer = (
        "FINAL AUTHORING CHECK: copy complete [value:vN] or [cite:vN] markers "
        "exactly as shown. Never shorten either form to [vN]."
    )
    return EvidenceCatalogProjection(
        text="\n".join((*prelude, *(line for line, _ids in lines), footer)),
        evidence_ids=frozenset(
            evidence_id
            for _line, line_evidence_ids in lines
            for evidence_id in line_evidence_ids
        ),
    )


def format_evidence_catalog(
    snapshot: AttributionRunSnapshot,
    *,
    evidence_ids: Collection[str] | None = None,
) -> str:
    """Render the model-facing text from one canonical evidence projection."""

    return project_evidence_catalog(
        snapshot,
        evidence_ids=evidence_ids,
    ).text


__all__ = [
    "EvidenceCatalogProjection",
    "evidence_ids_referenced_by_provider_input",
    "format_evidence_catalog",
    "handle_required_evidence_ids",
    "project_evidence_catalog",
    "runtime_evidence_update_message",
    "select_initial_evidence_ids",
]
