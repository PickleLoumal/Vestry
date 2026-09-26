"""Canonical, persisted-stable identities for attribution records.

Every identity in this module is derived only from fields that survive in the
persisted v3 graph/snapshot.  Producers, validators, and data migrations must
call these helpers instead of maintaining format-compatible hash copies.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from copy import deepcopy
from typing import Any, Protocol

from pydantic_core import to_jsonable_python

from vestry.canonical_json import canonical_json_hash

SOURCE_IDENTITY_VERSION = "attribution-source-v3"
DERIVED_SOURCE_CONTENT_VERSION = "attribution-source-content-v3"
EVIDENCE_CONTENT_IDENTITY_VERSION = "attribution-evidence-v3"
FORMULA_IDENTITY_VERSION = "attribution-formula-v3"

_ID_SAFE_RE = re.compile(r"[^A-Za-z0-9_-]+")
_EVIDENCE_CONTENT_FIELDS = (
    "tool_name",
    "source",
    "kind",
    "label",
    "display_value",
    "quantity",
    "literal",
    "source_revision",
    "locator",
    "captured_at",
    "confidence",
    "source_authority",
    "presentations",
    "metadata",
)


class _JsonModel(Protocol):
    def model_dump(self, *, mode: str) -> dict[str, Any]: ...


def _record_payload(record: Mapping[str, Any] | _JsonModel) -> dict[str, Any]:
    payload = (
        dict(record) if isinstance(record, Mapping) else record.model_dump(mode="json")
    )
    serialized = to_jsonable_python(payload)
    if not isinstance(serialized, dict):
        raise TypeError("attribution identity record must serialize to an object")
    return serialized


def _safe_identity_component(value: str, *, field_name: str) -> str:
    normalized = _ID_SAFE_RE.sub("-", value.strip()).strip("-")
    if not normalized:
        raise ValueError(f"{field_name} must contain an identifier character")
    return normalized


def derived_source_content_hash(
    *,
    run_id: str,
    origin_call_id: str,
    source_kind: str,
    source_revision: str,
    tool_name: str,
) -> str:
    """Derive source content identity when the producer has no upstream hash."""

    return canonical_json_hash(
        {
            "identity_version": DERIVED_SOURCE_CONTENT_VERSION,
            "run_id": run_id,
            "origin_call_id": origin_call_id,
            "source_kind": source_kind,
            "source_revision": source_revision,
            "tool_name": tool_name,
        }
    )


def source_identity_payload(
    *,
    source: Mapping[str, Any] | _JsonModel,
) -> dict[str, Any]:
    """Return the complete v3 source identity projection.

    The full persisted record, apart from its self-referential ``source_id``,
    is authenticated. The source origin run is stored in record metadata so an
    imported source retains the same identity in later run snapshots.
    """

    record = _record_payload(source)
    record.pop("source_id", None)
    metadata = record.get("metadata")
    origin_run_id = (
        metadata.get("origin_run_id") if isinstance(metadata, dict) else None
    )
    if not isinstance(origin_run_id, str) or not origin_run_id:
        raise ValueError("source identity requires metadata.origin_run_id")
    return {
        "identity_version": SOURCE_IDENTITY_VERSION,
        "source": record,
    }


def source_record_id(
    *,
    source: Mapping[str, Any] | _JsonModel,
) -> str:
    payload = source_identity_payload(source=source)
    digest = canonical_json_hash(payload)
    metadata = payload["source"]["metadata"]
    safe_run_id = _safe_identity_component(
        str(metadata["origin_run_id"]),
        field_name="metadata.origin_run_id",
    )
    return f"src_{safe_run_id}_{digest[:20]}"


def evidence_content_identity_payload(
    evidence: Mapping[str, Any] | _JsonModel,
) -> dict[str, Any]:
    """Return evidence content independent of occurrence and formula identity."""

    record = _record_payload(evidence)
    missing = [field for field in _EVIDENCE_CONTENT_FIELDS if field not in record]
    if missing:
        raise ValueError(
            "evidence identity is missing persisted fields: " + ", ".join(missing)
        )
    return {
        "identity_version": EVIDENCE_CONTENT_IDENTITY_VERSION,
        "evidence": {field: record[field] for field in _EVIDENCE_CONTENT_FIELDS},
    }


def evidence_content_fingerprint(
    evidence: Mapping[str, Any] | _JsonModel,
) -> str:
    return canonical_json_hash(evidence_content_identity_payload(evidence))


def formula_identity_payload(
    formula: Mapping[str, Any] | _JsonModel,
) -> dict[str, Any]:
    """Return the complete persisted formula record without its own identity."""

    record = _record_payload(formula)
    record.pop("formula_id", None)
    output_evidence_id = record.get("output_evidence_id")
    if not isinstance(output_evidence_id, str) or not output_evidence_id:
        raise ValueError("formula identity requires output_evidence_id")
    return {
        "identity_version": FORMULA_IDENTITY_VERSION,
        "formula": record,
    }


def formula_record_id(formula: Mapping[str, Any] | _JsonModel) -> str:
    payload = formula_identity_payload(formula)
    digest = canonical_json_hash(payload)
    output_evidence_id = str(payload["formula"]["output_evidence_id"])
    return f"{output_evidence_id}:formula:{digest[:20]}"


def rekey_persisted_attribution_payload(
    payload: Mapping[str, Any],
) -> dict[str, Any]:
    """Rekey one already-normalized v3 graph or run snapshot.

    Schema/source/scope normalization deliberately happens before this helper.
    It rewrites only identity-bearing attribution fields and their typed
    references; unrelated user or tool JSON is never traversed.
    """

    upgraded = deepcopy(dict(payload))
    sources = upgraded.get("sources", [])
    evidence = upgraded.get("evidence", [])
    spans = upgraded.get("evidence_spans", [])
    formulas = upgraded.get("formulas", [])
    edges = upgraded.get("edges", [])
    identity_collections = (sources, evidence, spans, formulas)
    if not all(isinstance(value, list) for value in identity_collections):
        raise ValueError("attribution identity collections must be arrays")
    if "edges" in upgraded and not isinstance(edges, list):
        raise ValueError("attribution edges must be an array")

    source_ids: dict[str, str] = {}
    for source in sources:
        if not isinstance(source, dict):
            raise ValueError("attribution source must be an object")
        old_source_id = source.get("source_id")
        if not isinstance(old_source_id, str) or not old_source_id:
            raise ValueError("attribution source is missing source_id")
        new_source_id = source_record_id(source=source)
        previous = source_ids.setdefault(old_source_id, new_source_id)
        if previous != new_source_id:
            raise ValueError("one persisted source ID maps to multiple v3 identities")
        source["source_id"] = new_source_id

    for span in spans:
        if not isinstance(span, dict):
            raise ValueError("attribution evidence span must be an object")
        old_source_id = span.get("source_id")
        if old_source_id not in source_ids:
            raise ValueError("evidence span references an unknown source identity")
        span["source_id"] = source_ids[str(old_source_id)]

    for item in evidence:
        if not isinstance(item, dict):
            raise ValueError("attribution evidence must be an object")
        item["fingerprint"] = evidence_content_fingerprint(item)

    formula_ids: dict[str, str] = {}
    for formula in formulas:
        if not isinstance(formula, dict):
            raise ValueError("attribution formula must be an object")
        old_formula_id = formula.get("formula_id")
        if not isinstance(old_formula_id, str) or not old_formula_id:
            raise ValueError("attribution formula is missing formula_id")
        new_formula_id = formula_record_id(formula)
        previous = formula_ids.setdefault(old_formula_id, new_formula_id)
        if previous != new_formula_id:
            raise ValueError("one persisted formula ID maps to multiple v3 identities")
        formula["formula_id"] = new_formula_id

    for edge in edges:
        if not isinstance(edge, dict):
            raise ValueError("attribution edge must be an object")
        formula_id = edge.get("formula_id")
        if formula_id is None:
            continue
        if formula_id not in formula_ids:
            raise ValueError("attribution edge references an unknown formula identity")
        edge["formula_id"] = formula_ids[str(formula_id)]

    return upgraded


__all__ = [
    "DERIVED_SOURCE_CONTENT_VERSION",
    "EVIDENCE_CONTENT_IDENTITY_VERSION",
    "FORMULA_IDENTITY_VERSION",
    "SOURCE_IDENTITY_VERSION",
    "derived_source_content_hash",
    "evidence_content_fingerprint",
    "evidence_content_identity_payload",
    "formula_identity_payload",
    "formula_record_id",
    "rekey_persisted_attribution_payload",
    "source_identity_payload",
    "source_record_id",
]
