"""Deterministic run-local references for model-facing evidence selection."""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any
from urllib.parse import unquote

from vestry.attribution.anchors import (
    REFERENCE_LINK_RE,
    citation_anchor,
    result_anchor,
    value_anchor,
)
from vestry.attribution.contracts import (
    AUTHORING_RECORD_METADATA_KEY,
    MAX_EVIDENCE_ORDINAL,
    AttributionRunSnapshot,
    EvidenceHandle,
    EvidenceItem,
    EvidenceSpan,
    FormulaRecord,
    SourceRecord,
)
from vestry.vql.coordinates import (
    RESULT_REFERENCE_PATTERN,
    result_reference,
)

MODEL_EVIDENCE_REFERENCE_PATTERN = (
    rf"(?:v[1-9][0-9]{{0,{len(str(MAX_EVIDENCE_ORDINAL)) - 1}}}"
    rf"|{RESULT_REFERENCE_PATTERN})"
)
MODEL_EVIDENCE_REFERENCE_RE = re.compile(rf"^{MODEL_EVIDENCE_REFERENCE_PATTERN}$")
MODEL_EVIDENCE_MARKER_RE = re.compile(
    rf"\[(?P<kind>fact|value|cite):(?P<refs>{MODEL_EVIDENCE_REFERENCE_PATTERN}"
    rf"(?:\s*,\s*{MODEL_EVIDENCE_REFERENCE_PATTERN})*)\]"
)
UNBOUND_REFERENCE_RE = re.compile(
    rf"[\[\u3010\uff3b](?:cite|fact|value)[:\uff1a]{MODEL_EVIDENCE_REFERENCE_PATTERN}"
    rf"(?:\s*,\s*{MODEL_EVIDENCE_REFERENCE_PATTERN})*[\]\u3011\uff3d]"
    rf"|[\]\u3011\uff3d][(\uff08](?:value|result|citation)[:\uff1a]{MODEL_EVIDENCE_REFERENCE_PATTERN}[)\uff09]"
    r"|【v[1-9][0-9]*(?:†L[1-9][0-9]*(?:-L?[1-9][0-9]*)?)?】"
    rf"|[\[\u3010\uff3b](?P<label>[^\[\]\u3010\u3011\uff3b\uff3d\n]*)[\]\u3011\uff3d][(\uff08](?:value|result|citation)[:\uff1a]{MODEL_EVIDENCE_REFERENCE_PATTERN}[)\uff09]",
    re.IGNORECASE,
)

_REFERENCE_FIELDS = frozenset(
    {"ref", "refs", "model_ref", "formula_ref", "evidence_ref"}
)
_REFERENCE_MARKER_FIELDS = frozenset(
    {
        "answer_token",
        "table_token",
        "authored_output",
        "value_marker",
        "citation_marker",
    }
)


def model_reference_ordinal(reference: str) -> int | None:
    """Parse only ordinals representable by the canonical 80-bit handle."""
    if (
        reference.startswith("vql://")
        or MODEL_EVIDENCE_REFERENCE_RE.fullmatch(reference) is None
    ):
        return None
    ordinal = int(reference[1:])
    return ordinal if ordinal <= MAX_EVIDENCE_ORDINAL else None


def is_model_evidence_reference(reference: str) -> bool:
    return (
        re.fullmatch(RESULT_REFERENCE_PATTERN, reference) is not None
        or model_reference_ordinal(reference) is not None
    )


def model_references_in(value: Any, *, field: str = "") -> frozenset[str]:
    """Selection and replay traverse the same reference-bearing syntax."""
    found: set[str] = set()

    def collect(reference: str) -> str:
        found.add(reference)
        return reference

    map_model_references(value, collect, field=field)
    return frozenset(found)


def rebind_model_references(
    value: Any, references: Mapping[str, str], *, field: str = ""
) -> Any:
    """Reproject run-local refs using an explicit canonical identity mapping.

    Native result coordinates retain their immutable identity. Unknown vN refs
    cannot silently select a different run's ordinal. Prose and numbers stay intact.
    """

    def rebound(reference):
        if reference.startswith("vql://results/"):
            return reference
        return references[reference]

    return map_model_references(value, rebound, field=field)


def map_model_references(
    value: Any,
    replace: Callable[[str], str],
    *,
    field: str = "",
    structured_only: bool = False,
) -> Any:
    """Transform only references owned by the structured authoring protocol."""
    if field == "tool_output":
        # Tool envelopes own typed evidence cells. Retrieved text inside them
        # belongs to the source document, which can contain another run's vN.
        if isinstance(value, str):
            try:
                decoded = json.loads(value)
            except ValueError:
                return value
            return json.dumps(
                map_model_references(decoded, replace, structured_only=True),
                ensure_ascii=False,
            )
        return map_model_references(value, replace, structured_only=True)
    if isinstance(value, Mapping):
        return {
            key: map_model_references(
                item,
                replace,
                field=(
                    "tool_output"
                    if key == "output" and value.get("type") == "function_call_output"
                    # The execution stream is code-authored output: native cells
                    # become reference tokens when printed. It is not retrieved
                    # source text, which retains its original reference scope.
                    else "authored_output"
                    if field == "stdout" and key == "text"
                    else key
                ),
                structured_only=structured_only,
            )
            for key, item in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [
            map_model_references(
                item,
                replace,
                field=field,
                structured_only=structured_only,
            )
            for item in value
        ]
    if not isinstance(value, str):
        return value
    if structured_only and field not in _REFERENCE_FIELDS | _REFERENCE_MARKER_FIELDS:
        return value
    if field == "cmd":
        return value
    if field in _REFERENCE_FIELDS and is_model_evidence_reference(value):
        return replace(value)
    if field in {"arguments", "authored_output"}:
        try:
            decoded = json.loads(value)
        except ValueError:
            pass
        else:
            return json.dumps(
                map_model_references(decoded, replace),
                ensure_ascii=False,
            )
    value = REFERENCE_LINK_RE.sub(
        lambda match: (
            (
                f"[{match.group('label')}]"
                f"({match.group('link_kind')}:{replace(match.group('reference'))})"
            )
            if is_model_evidence_reference(match.group("reference"))
            else match.group(0)
        ),
        value,
    )
    return MODEL_EVIDENCE_MARKER_RE.sub(
        lambda match: (
            "["
            + match.group("kind")
            + ":"
            + ",".join(replace(ref.strip()) for ref in match.group("refs").split(","))
            + "]"
            if all(
                is_model_evidence_reference(ref.strip())
                for ref in match.group("refs").split(",")
            )
            else match.group(0)
        ),
        value,
    )


def model_evidence_cell(reference: str, item: Mapping[str, Any]) -> dict[str, Any]:
    """One authoring interface for a canonical value or source observation.

    A ref selects the producer-owned value or supports an interpretation.
    The model sees each display once; the answer compiler owns rendering.
    """

    if not is_model_evidence_reference(reference):
        raise ValueError("Evidence projection requires a current model reference")
    display = str(item.get("display_value") or "")
    quantity = item.get("quantity")
    literal = item.get("literal")
    raw_metadata = item.get("metadata")
    metadata = raw_metadata if isinstance(raw_metadata, Mapping) else {}
    if isinstance(metadata.get("vql_result"), Mapping):
        return {"ref": reference, "table_token": result_anchor(reference)}
    # Earlier snapshots captured memory passages as typed string facts.
    # Keep their immutable proof, but present the same citation as a fresh read.
    memory_passage = (
        metadata.get("source_kind") == "memory"
        and isinstance(literal, Mapping)
        and (literal.get("semantic_key") or {}).get("field_id") == "memory_excerpt"
    )
    quote = item.get("kind") == "quote" or memory_passage
    typed_value = not quote and (
        isinstance(quantity, Mapping) or isinstance(literal, Mapping)
    )
    cell = {"ref": reference}
    if typed_value:
        # A complete link gives the model one copyable value occurrence. Literal
        # line breaks keep the reference-only form and its source-owned value.
        if display and "\n" not in display and "\r" not in display:
            cell["answer_token"] = value_anchor(reference, display)
        else:
            cell["answer_token"] = value_anchor(reference)
            cell["value"] = display
    else:
        if quote:
            display = metadata.get("source_quote") or display
        if memory_passage:
            from vestry.memories.wiki import passage_text

            display = passage_text(literal["semantic_key"]["entity_id"], display)
        cell.update(value=display, citation_marker=citation_anchor((reference,)))
    if item.get("label"):
        cell["label"] = str(item["label"])
    if metadata:
        from vestry.attribution.semantic_context import quantity_context

        cell.update(quantity_context(metadata))
        if metadata.get("url"):
            cell["url"] = metadata["url"]
        for name in (
            "account_id",
            "position_id",
            "installment_id",
            "account_currency",
            "selection_kind",
            "member_count",
            "contributing_count",
            "operand_count",
        ):
            if metadata.get(name) is not None:
                cell[name] = metadata[name]
        if metadata.get("calculation_method"):
            cell["definition"] = str(metadata["calculation_method"])
        for field in (
            "statement_id",
            "closing_date",
            "cycle_start_date",
            "due_date",
            "payment_date",
            "proposal_revision_id",
            "proposal_status",
            "cycle_state",
            "obligation_state",
            "reminder_state",
            "payment_kind",
            "cycle_state_before",
            "obligation_state_before",
            "action",
        ):
            if metadata.get(field) is not None:
                cell[field] = str(metadata[field])
    if isinstance(literal, Mapping):
        cell["datatype"] = str(literal["datatype"])
        key = literal.get("semantic_key") or {}
        for field in ("field_id", "entity_id", "period_id"):
            if key.get(field):
                cell[field] = key[field]
        if literal["datatype"] == "null" and "value" in cell:
            cell["value"] = None
    if isinstance(quantity, Mapping):
        # Formulas select this identity; the host resolves its exact Decimal.
        # The model only needs the display and scope, not a second numeric copy.
        for source, target in (
            ("dimension", "dimension"),
            ("canonical_unit", "unit"),
            ("per_unit", "per_unit"),
            ("measure", "measure"),
            ("aggregation", "aggregation"),
            ("temporal_scope", "temporal_scope"),
            ("entity_scope", "entity_scope"),
            ("semantic_role", "semantic_role"),
            ("scenario_id", "scenario_id"),
        ):
            value = quantity.get(source)
            if value is not None:
                cell[target] = str(value)
        if metadata.get("source_text_locator") or item.get("source_text_locator"):
            # Literal text retains its original quantity; unknown units are
            # exposed only in the model view, never as measured dimensionless data.
            if quantity.get("dimension") == "scalar":
                cell["dimension"] = "unspecified"
                cell["unit"] = "unspecified"
            if quantity.get("per_unit") is None:
                cell["per_unit"] = "unspecified_in_literal_text"
        if metadata.get("ledger_id"):
            cell["ledger_id"] = str(metadata["ledger_id"])
    return cell


@dataclass(frozen=True, slots=True)
class EvidenceRecordField:
    """One canonical child value in a producer-declared authoring record."""

    field_id: str
    field_label: str
    field_order: int
    evidence: EvidenceItem
    handle: EvidenceHandle


@dataclass(frozen=True, slots=True)
class EvidenceRecord:
    """A run-local selection unit whose children remain canonical evidence."""

    schema_id: str
    record_id: str
    origin_call_id: str
    collection_id: str | None
    collection_label: str | None
    fields: tuple[EvidenceRecordField, ...]

    @property
    def evidence_ids(self) -> tuple[str, ...]:
        return tuple(field.evidence.evidence_id for field in self.fields)


def _nonempty_string(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    stripped = value.strip()
    return stripped or None


def _required_field_ids(value: Any) -> tuple[str, ...] | None:
    if not isinstance(value, (list, tuple)):
        return None
    field_ids = tuple(
        field_id for item in value if (field_id := _nonempty_string(item)) is not None
    )
    if not field_ids or len(field_ids) != len(value):
        return None
    if len(set(field_ids)) != len(field_ids):
        return None
    return field_ids


@dataclass(frozen=True, slots=True)
class EvidenceRecordIndex:
    """Validated producer records derived entirely from canonical metadata."""

    records: tuple[EvidenceRecord, ...]

    @classmethod
    def from_snapshot(
        cls,
        snapshot: AttributionRunSnapshot,
    ) -> EvidenceRecordIndex:
        evidence_by_id = {item.evidence_id: item for item in snapshot.evidence}
        grouped: dict[
            tuple[str, str, str],
            list[tuple[EvidenceItem, EvidenceHandle, Mapping[str, Any]]],
        ] = {}
        group_order: list[tuple[str, str, str]] = []
        invalid_groups: set[tuple[str, str, str]] = set()
        required_by_group: dict[tuple[str, str, str], tuple[str, ...]] = {}

        for handle in snapshot.handles:
            evidence = evidence_by_id.get(handle.evidence_id)
            if evidence is None:
                continue
            raw_record = evidence.metadata.get(AUTHORING_RECORD_METADATA_KEY)
            if not isinstance(raw_record, Mapping):
                continue
            schema_id = _nonempty_string(raw_record.get("schema_id"))
            record_id = _nonempty_string(raw_record.get("record_id"))
            field_id = _nonempty_string(raw_record.get("field_id"))
            field_label = _nonempty_string(raw_record.get("field_label"))
            field_order = raw_record.get("field_order")
            required_field_ids = _required_field_ids(
                raw_record.get("required_field_ids")
            )
            if (
                schema_id is None
                or record_id is None
                or field_id is None
                or field_label is None
                or not isinstance(field_order, int)
                or isinstance(field_order, bool)
                or field_order < 0
                or required_field_ids is None
                or (evidence.quantity is None and evidence.literal is None)
            ):
                continue
            group_key = (evidence.origin_call_id, schema_id, record_id)
            if group_key not in grouped:
                grouped[group_key] = []
                group_order.append(group_key)
                required_by_group[group_key] = required_field_ids
            elif required_by_group[group_key] != required_field_ids:
                invalid_groups.add(group_key)
            grouped[group_key].append((evidence, handle, raw_record))

        records: list[EvidenceRecord] = []
        for group_key in group_order:
            if group_key in invalid_groups:
                continue
            required_field_ids = required_by_group[group_key]
            candidates = grouped[group_key]
            fields_by_id: dict[str, EvidenceRecordField] = {}
            collection_ids: set[str | None] = set()
            collection_labels: set[str | None] = set()
            malformed = False
            for evidence, handle, raw_record in candidates:
                field_id = str(raw_record["field_id"]).strip()
                field_label = str(raw_record["field_label"]).strip()
                field_order = int(raw_record["field_order"])
                if (
                    field_id in fields_by_id
                    or field_id not in required_field_ids
                    or field_order != required_field_ids.index(field_id)
                ):
                    malformed = True
                    break
                fields_by_id[field_id] = EvidenceRecordField(
                    field_id=field_id,
                    field_label=field_label,
                    field_order=field_order,
                    evidence=evidence,
                    handle=handle,
                )
                collection_ids.add(_nonempty_string(raw_record.get("collection_id")))
                collection_labels.add(
                    _nonempty_string(raw_record.get("collection_label"))
                )
            if malformed or set(fields_by_id) != set(required_field_ids):
                continue
            if len(collection_ids) > 1 or len(collection_labels) > 1:
                continue
            fields = tuple(fields_by_id[field_id] for field_id in required_field_ids)
            record = EvidenceRecord(
                schema_id=group_key[1],
                record_id=group_key[2],
                origin_call_id=group_key[0],
                collection_id=next(iter(collection_ids), None),
                collection_label=next(iter(collection_labels), None),
                fields=fields,
            )
            records.append(record)
        return cls(records=tuple(records))

    @property
    def grouped_evidence_ids(self) -> frozenset[str]:
        return frozenset(
            field.evidence.evidence_id
            for record in self.records
            for field in record.fields
        )


@dataclass(frozen=True, slots=True)
class AttributionReplayView:
    """Individually decoded records, before selecting a closed replay graph."""

    run_id: str
    session_id: str
    sources: tuple[SourceRecord, ...]
    evidence: tuple[EvidenceItem, ...]
    evidence_spans: tuple[EvidenceSpan, ...]
    handles: tuple[EvidenceHandle, ...]
    formulas: tuple[FormulaRecord, ...]


@dataclass(frozen=True, slots=True)
class ReplayEvidenceRequest:
    references: frozenset[str]
    aliases: frozenset[str]
    evidence_ids: frozenset[str]
    current_query: str = ""

    @property
    def query_references(self) -> frozenset[str]:
        return frozenset(
            reference
            for reference in model_references_in(self.current_query)
            if reference.startswith("vql://results/")
        )


@dataclass(frozen=True, slots=True)
class ReplayEvidenceSelection:
    requests: dict[str, ReplayEvidenceRequest]
    select: Callable[[AttributionReplayView | AttributionRunSnapshot], tuple[str, ...]]

    def __call__(self, snapshot):
        return self.select(snapshot)


@dataclass(frozen=True, slots=True)
class ModelEvidenceReferenceIndex:
    """A derived view over one immutable attribution snapshot.

    ``vN`` is never persisted as evidence identity. The canonical evidence ID
    and full handle remain server-owned; this index only makes the snapshot's
    stable handle order cheap for a model to select.
    """

    evidence_by_reference: dict[str, EvidenceItem]
    handle_by_evidence_id: dict[str, EvidenceHandle]
    reference_by_evidence_id: dict[str, str]
    evidence_by_id: dict[str, EvidenceItem]
    evidence_by_locator: dict[tuple[str, str, str], EvidenceItem]

    @classmethod
    def from_snapshot(
        cls,
        snapshot: AttributionRunSnapshot | AttributionReplayView,
    ) -> ModelEvidenceReferenceIndex:
        return cls.from_records(snapshot.evidence, snapshot.handles)

    @classmethod
    def from_records(cls, evidence, handles) -> ModelEvidenceReferenceIndex:
        """Index published records without serializing their proof graph."""
        evidence_by_id = {item.evidence_id: item for item in evidence}
        evidence_by_reference: dict[str, EvidenceItem] = {}
        reference_by_evidence_id: dict[str, str] = {}
        for handle in handles:
            evidence = evidence_by_id.get(handle.evidence_id)
            if evidence is None:
                continue
            reference = handle.model_reference
            evidence_by_reference[reference] = evidence
            reference_by_evidence_id[handle.evidence_id] = reference
        handles_by_id = {handle.evidence_id: handle for handle in handles}
        for root in evidence_by_id.values():
            manifest = root.metadata.get("vql_result")
            if not manifest:
                continue
            result_id = manifest["presentation_id"]
            evidence_by_reference[result_reference(result_id)] = root
        return cls(
            evidence_by_reference=evidence_by_reference,
            handle_by_evidence_id=handles_by_id,
            reference_by_evidence_id=reference_by_evidence_id,
            evidence_by_id=evidence_by_id,
            evidence_by_locator={
                (e.origin_run_id, e.origin_call_id, e.locator): e
                for e in evidence_by_id.values()
            },
        )

    def reference_for_evidence_id(self, evidence_id: str) -> str | None:
        return self.reference_by_evidence_id.get(evidence_id)

    def evidence_for_reference(self, reference: str) -> EvidenceItem | None:
        if item := self.evidence_by_reference.get(reference):
            return item
        target = self.target_for_reference(reference)
        if target is None:
            return None
        evidence_id, locator = target
        return (
            self.evidence_by_id.get(evidence_id)
            if evidence_id is not None
            else self.evidence_by_locator.get(locator)
        )

    def target_for_reference(self, reference: str):
        """Resolve a native coordinate using the published manifest, not row guesses."""
        if not re.fullmatch(RESULT_REFERENCE_PATTERN, reference):
            return None
        root_ref, separator, pointer = reference.partition("#")
        root = self.evidence_by_reference.get(root_ref)
        manifest = root.metadata.get("vql_result") if root else None
        if not manifest or not separator:
            return None
        if pointer == "/row_count":
            return None, (
                root.origin_run_id,
                root.origin_call_id,
                root.locator.rsplit(".", 1)[0] + ".row_count",
            )
        ordinal, _, encoded = pointer.removeprefix("/rows/").partition("/")
        field = unquote(encoded).replace("~1", "/").replace("~0", "~")
        # Row coordinates are untrusted authoring text. Bound against the actual
        # manifest before integer conversion, including Python's digit limit.
        maximum = str(len(manifest["rows"]) - 1)
        if (
            not manifest["rows"]
            or len(ordinal) > len(maximum)
            or (len(ordinal) == len(maximum) and ordinal > maximum)
        ):
            return None
        try:
            locator = manifest["rows"][int(ordinal)]["cells"][field]
        except (IndexError, KeyError):
            return None
        return manifest.get("evidence_bindings", {}).get(locator), (
            root.origin_run_id,
            root.origin_call_id,
            locator,
        )

    def handle_for_reference(self, reference: str) -> EvidenceHandle | None:
        evidence = self.evidence_for_reference(reference)
        return (
            self.handle_by_evidence_id.get(evidence.evidence_id)
            if evidence is not None
            else None
        )

    def handle_for_authoring_reference(
        self,
        reference: str,
    ) -> EvidenceHandle | None:
        """Resolve exact native coordinates or run-local references."""

        return self.handle_for_reference(reference.strip())

    def evidence_for_authoring_reference(
        self,
        reference: str,
    ) -> EvidenceItem | None:
        handle = self.handle_for_authoring_reference(reference)
        if handle is None:
            return None
        return self.evidence_by_id.get(handle.evidence_id)

    def canonical_alias_for_authoring_reference(
        self,
        reference: str,
    ) -> str | None:
        handle = self.handle_for_authoring_reference(reference)
        return handle.alias if handle is not None else None

    def display_for_authoring_reference(self, reference: str) -> str | None:
        handle = self.handle_for_authoring_reference(reference)
        return handle.display_value if handle is not None else None


__all__ = [
    "AUTHORING_RECORD_METADATA_KEY",
    "MODEL_EVIDENCE_MARKER_RE",
    "MODEL_EVIDENCE_REFERENCE_RE",
    "EvidenceRecord",
    "EvidenceRecordField",
    "EvidenceRecordIndex",
    "ModelEvidenceReferenceIndex",
    "is_model_evidence_reference",
    "model_evidence_cell",
    "model_reference_ordinal",
    "model_references_in",
    "rebind_model_references",
]
