"""Model-facing projection of the canonical attribution frontier."""

from __future__ import annotations

import json
from collections.abc import Collection
from dataclasses import dataclass

from vestry.attribution.contracts import AttributionRunSnapshot, EvidenceItem
from vestry.attribution.references import (
    EvidenceRecord,
    EvidenceRecordIndex,
    ModelEvidenceReferenceIndex,
    model_evidence_cell,
    model_references_in,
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
    *,
    historical_evidence_ids: Collection[str] = (),
) -> frozenset[str]:
    """Select the initial model working set without mutating canonical evidence.

    Include current evidence and the explicit selection from reprojected history
    or the compaction capsule. Other imported evidence remains durable without
    entering the model projection merely because it exists in the snapshot.
    """

    selected = {
        item.evidence_id
        for item in snapshot.evidence
        if item.origin_run_id == snapshot.run_id
        or item.evidence_id in historical_evidence_ids
    }
    return _expand_evidence_selection(snapshot, selected)


def evidence_ids_referenced_by_provider_input(
    snapshot: AttributionRunSnapshot,
    provider_input: Collection[object],
) -> frozenset[str]:
    """Resolve only evidence refs already exposed by a bounded model projection."""

    references = ModelEvidenceReferenceIndex.from_snapshot(snapshot)
    selected = {
        item.evidence_id
        for reference in model_references_in(provider_input)
        if (item := references.evidence_by_reference.get(reference)) is not None
    }
    return _expand_evidence_selection(snapshot, selected)


def _catalog_line(
    item: EvidenceItem,
    *,
    reference: str,
) -> str:
    scope = item.quantity
    cell = model_evidence_cell(reference, item.model_dump(mode="json"))
    if item.kind == "quote" and item.quantity is None:
        return json.dumps(
            {
                "source_authority": item.source_authority,
                "title": item.label,
                "citation_marker": cell["citation_marker"],
                "text": item.metadata.get("source_quote") or item.display_value,
            },
            ensure_ascii=False,
        )
    marker = cell.get("value_marker") or cell["citation_marker"]
    qualifiers = [f"field={item.locator}"]
    for key in (
        "dimension",
        "unit",
        "per_unit",
        "analysis_value_kind",
        "semantic_role",
    ):
        if key in cell:
            if key == "semantic_role" and cell[key] == "observation":
                continue
            qualifiers.append(f"{key}={cell[key]}")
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
    description = (
        item.label if scope is not None else f"{item.label} = {item.display_value}"
    )
    return f"- copy={marker}; {description}; " + "; ".join(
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
    fields: list[str] = []
    for field in record.fields:
        reference = references.reference_for_evidence_id(field.evidence.evidence_id)
        if reference is None:
            raise ValueError("Producer record field has no model reference")
        cell = model_evidence_cell(reference, field.evidence.model_dump(mode="json"))
        marker = cell.get("value_marker") or cell["citation_marker"]
        identity = "; ".join(
            f"{key}={cell[key]}"
            for key in ("unit", "per_unit", "measure")
            if key in cell
        )
        fields.append(f"{field.field_label}: {marker} ({identity})")
    return (
        "- producer_record; "
        + "; ".join(qualifiers)
        + f"; fields=[{' | '.join(fields)}]"
    )


def project_evidence_catalog(
    snapshot: AttributionRunSnapshot,
    *,
    evidence_ids: Collection[str] | None = None,
) -> EvidenceCatalogProjection:
    """Project the complete selected canonical evidence frontier."""

    selected_ids = set(evidence_ids) if evidence_ids is not None else None
    references = ModelEvidenceReferenceIndex.from_snapshot(snapshot)
    record_index = EvidenceRecordIndex.from_snapshot(snapshot)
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
        )
        lines.append((line, (item.evidence_id,)))
    if not lines:
        return EvidenceCatalogProjection(text="", evidence_ids=frozenset())
    prelude = [
        "## AVAILABLE ATTRIBUTION EVIDENCE",
        (
            "For every producer-backed quantitative value in the final draft, "
            "copy the value_marker shown on its catalog line, such as "
            "[29,513.65 HKD/month](value:v7). Copy the visible value and its source "
            "together; their agreement is checked. "
            "Repeat the marker at each use, without also typing its number or unit. "
            "Use prose or a real "
            "Markdown table. Attach [cite:vN,...] to visible factual text in the "
            "same paragraph or table cell. A value annotation already exposes "
            "its source; do not add a citation-only column. "
            "Select one reference per value marker."
        ),
    ]
    if record_candidates:
        prelude.append(
            "Producer record fields keep their own vN refs. When presenting a "
            "record, keep its scoped fields together and author every visible "
            "quantity with that field's complete value_marker."
        )
    footer = (
        "FINAL AUTHORING CHECK: copy the complete [visible value](value:vN) "
        "or [cite:vN] markers "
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
    "project_evidence_catalog",
    "select_initial_evidence_ids",
]
