"""Model-facing projection of the canonical attribution frontier."""

from __future__ import annotations

import json
from collections.abc import Collection, Iterator, Mapping
from dataclasses import dataclass
from itertools import chain

from vestry.attribution.anchors import value_anchor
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
    return _evidence_dependency_closure(snapshot, selected)


def _evidence_dependency_closure(
    snapshot: AttributionRunSnapshot, selected: set[str]
) -> frozenset[str]:
    # A retained calculation remains meaningful only with its canonical inputs.
    # Keep the transitive proof closure, not every imported historical fact.
    formulas = {item.output_evidence_id: item for item in snapshot.formulas}
    pending = list(selected)
    while pending:
        formula = formulas.get(pending.pop())
        if formula is None:
            continue
        for evidence_id in formula.input_evidence_ids:
            if evidence_id not in selected:
                selected.add(evidence_id)
                pending.append(evidence_id)
    return frozenset(selected)


def evidence_ids_referenced_by_provider_input(
    snapshot: AttributionRunSnapshot,
    provider_input: Collection[object],
    *,
    require_resolved: bool = False,
) -> frozenset[str]:
    """Resolve only evidence refs already exposed by a bounded model projection."""
    return evidence_ids_for_references(
        snapshot, model_references_in(provider_input), require_resolved=require_resolved
    )


def evidence_ids_for_references(
    snapshot, tokens, *, require_resolved=False, references=None
) -> frozenset[str]:
    references = references or ModelEvidenceReferenceIndex.from_snapshot(snapshot)
    selected = set()
    for reference in tokens:
        item = references.evidence_for_reference(reference)
        if item is None:
            if require_resolved:
                raise ValueError(
                    f"Compacted summary has unknown evidence ref: {reference}"
                )
            continue
        selected.add(item.evidence_id)
    return _evidence_dependency_closure(snapshot, selected)


def _catalog_cell_display(cell: dict) -> str:
    return "; ".join(
        f"{key}={json.dumps(cell[key], ensure_ascii=False)}"
        if key != "ref"
        else f"ref={cell[key]}"
        for key in ("ref", "answer_token", "value", "citation_marker", "url")
        if key in cell
    )


def _catalog_line(
    item: EvidenceItem,
    *,
    reference: str,
    replayed: bool = False,
) -> str:
    manifest = item.metadata.get("vql_result")
    if isinstance(manifest, dict):
        from vestry.attribution.anchors import result_anchor
        from vestry.vql.coordinates import result_reference

        token = result_anchor(result_reference(manifest["presentation_id"]))
        columns = manifest.get("default_columns") or list(manifest["columns"])
        return f"- {item.label}: table_token={token}; columns={', '.join(columns)}"
    scope = item.quantity
    cell = model_evidence_cell(reference, item.model_dump(mode="json"))
    qualifiers = [f"field={item.locator}", f"origin_run={item.origin_run_id}"]
    for key in (
        "dimension",
        "unit",
        "per_unit",
        "semantic_role",
        "definition",
        "statement_id",
        "closing_date",
        "cycle_start_date",
        "due_date",
        "payment_date",
        "proposal_revision_id",
        "proposal_status",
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
    display = f"ref={reference}" if replayed else _catalog_cell_display(cell)
    return f"- {item.label}: {display}; " + "; ".join(qualifiers)


def _record_catalog_line(
    record: EvidenceRecord,
    *,
    references: ModelEvidenceReferenceIndex,
) -> str:
    qualifiers = [
        f"schema={record.schema_id}",
        f"record_id={record.record_id}",
        f"origin_run={record.fields[0].evidence.origin_run_id}",
    ]
    if record.collection_label:
        qualifiers.append(f"collection={record.collection_label}")
    fields: list[str] = []
    for field in record.fields:
        reference = references.reference_for_evidence_id(field.evidence.evidence_id)
        if reference is None:
            raise ValueError("Producer record field has no model reference")
        cell = model_evidence_cell(reference, field.evidence.model_dump(mode="json"))
        display = _catalog_cell_display(cell)
        identity = "; ".join(
            f"{key}={cell[key]}"
            for key in (
                "unit",
                "per_unit",
                "measure",
                "temporal_scope",
                "entity_scope",
                "aggregation",
                "scenario_id",
                "definition",
            )
            if key in cell
        )
        if field.evidence.source_authority is not None:
            identity += f"; authority={field.evidence.source_authority}"
        fields.append(f"{field.field_label}: {display} ({identity})")
    return (
        "- producer_record; "
        + "; ".join(qualifiers)
        + f"; fields=[{' | '.join(fields)}]"
    )


def _replayed_vql_cells(
    provider_input: Collection[object],
) -> Iterator[tuple[str, str]]:
    """Select only fields whose values are present in a replayed ledger receipt."""
    calls = {
        item.get("call_id")
        for item in provider_input
        if isinstance(item, Mapping)
        and item.get("type") == "function_call"
        and item.get("name") in {"vql_query", "vql_write"}
    }
    for item in provider_input:
        if not isinstance(item, Mapping) or item.get("type") != "function_call_output":
            continue
        if item.get("call_id") not in calls:
            continue
        output = item.get("output")
        if isinstance(output, str):
            try:
                output = json.loads(output)
            except ValueError:
                continue
        if not isinstance(output, dict) or output.get("protocol") != "vql/1":
            continue
        tables = output.get("items")
        if not isinstance(tables, dict):
            continue
        for table in tables.values():
            if not isinstance(table, dict):
                continue
            rows = table.get("rows")
            if not isinstance(rows, list):
                continue
            for row in chain(({"row_count": table.get("row_count")},), rows):
                if not isinstance(row, dict):
                    continue
                for cell in row.values():
                    if (
                        isinstance(cell, dict)
                        and "value" in cell
                        and isinstance(cell.get("ref"), str)
                        and isinstance(cell.get("answer_token"), str)
                    ):
                        yield cell["ref"], cell["answer_token"]


def project_evidence_catalog(
    snapshot: AttributionRunSnapshot,
    *,
    evidence_ids: Collection[str] | None = None,
    provider_input: Collection[object] = (),
) -> EvidenceCatalogProjection:
    """Supplement the visible receipts while retaining all their evidence IDs."""

    selected_ids = set(evidence_ids) if evidence_ids is not None else None
    references = ModelEvidenceReferenceIndex.from_snapshot(snapshot)
    replayed_ids = {
        item.evidence_id
        for ref, token in _replayed_vql_cells(provider_input)
        if (item := references.evidence_for_reference(ref)) is not None
        and token == value_anchor(ref, item.display_value or None)
    }
    if replayed_ids:
        if selected_ids is None:
            selected_ids = {item.evidence_id for item in snapshot.evidence}
        replayed_ids.intersection_update(selected_ids)
    record_index = EvidenceRecordIndex.from_snapshot(snapshot)
    record_candidates = [
        record
        for record in record_index.records
        if replayed_ids.isdisjoint(record.evidence_ids)
        and (
            selected_ids is None
            or all(evidence_id in selected_ids for evidence_id in record.evidence_ids)
        )
    ]
    grouped_evidence_ids = {
        eid for record in record_candidates for eid in record.evidence_ids
    }
    candidates = [
        (index, item)
        for index, item in enumerate(snapshot.evidence)
        if references.reference_for_evidence_id(item.evidence_id) is not None
        and item.evidence_id not in grouped_evidence_ids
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
            replayed=item.evidence_id in replayed_ids,
        )
        lines.append((line, (item.evidence_id,)))
    if not lines:
        return EvidenceCatalogProjection(text="", evidence_ids=frozenset(replayed_ids))
    return EvidenceCatalogProjection(
        text="\n".join(
            ("## AVAILABLE ATTRIBUTION EVIDENCE", *(line for line, _ids in lines))
        ),
        evidence_ids=frozenset(
            evidence_id
            for _line, line_evidence_ids in lines
            for evidence_id in line_evidence_ids
        )
        | replayed_ids,
    )


def format_evidence_catalog(
    snapshot: AttributionRunSnapshot,
    *,
    evidence_ids: Collection[str] | None = None,
    provider_input: Collection[object] = (),
) -> str:
    """Render the model-facing text from one canonical evidence projection."""

    return project_evidence_catalog(
        snapshot,
        evidence_ids=evidence_ids,
        provider_input=provider_input,
    ).text


__all__ = [
    "EvidenceCatalogProjection",
    "evidence_ids_referenced_by_provider_input",
    "format_evidence_catalog",
    "project_evidence_catalog",
    "select_initial_evidence_ids",
]
