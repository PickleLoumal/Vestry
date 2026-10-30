"""Verified, read-only upcasting of persisted attribution snapshots.

The live contract is v4. Historical graph proof is checked before removing
retired field digests; no source values or original storage are edited.
"""

from __future__ import annotations

import hashlib
import json
from copy import deepcopy
from typing import Any

from vestry.attribution.contracts import (
    AttributionGraphSnapshot,
    AttributionRunSnapshot,
    EvidenceItem,
    FormulaRecord,
    SourceRecord,
    _stable_attribution_graph_hash_payload,
    canonical_attribution_graph_hash,
)
from vestry.attribution.identity import rekey_persisted_attribution_payload


def read_persisted_attribution(payload: dict[str, Any]) -> AttributionGraphSnapshot:
    version = payload.get("schema_version")
    if version not in (2, 3):
        return AttributionGraphSnapshot.model_validate_json(json.dumps(payload))

    original = {key: value for key, value in payload.items() if key != "graph_hash"}
    if version == 2:
        # v2 used Python's sorted JSON, before ECMAScript canonicalization.
        hashes = {
            hashlib.sha256(
                json.dumps(
                    candidate,
                    ensure_ascii=False,
                    separators=(",", ":"),
                    sort_keys=True,
                    allow_nan=False,
                ).encode("utf-8")
            ).hexdigest()
            for candidate in (
                original,
                _stable_attribution_graph_hash_payload(original),
            )
        }
    else:
        hashes = {canonical_attribution_graph_hash(original)}
    if payload.get("graph_hash") not in hashes:
        raise ValueError(f"Persisted v{version} attribution graph hash mismatch")

    upgraded = deepcopy(original)
    _remove_retired_field_digests(upgraded)
    if version == 3:
        upgraded["graph_hash"] = canonical_attribution_graph_hash(upgraded)
        return AttributionGraphSnapshot.model_validate_json(json.dumps(upgraded))
    span_sources = {
        span["span_id"]: span["source_id"] for span in upgraded["evidence_spans"]
    }
    source_origins: dict[str, set[str]] = {}
    for item in upgraded["evidence"]:
        for span_id in item["source_span_ids"]:
            source_origins.setdefault(span_sources[span_id], set()).add(
                item["origin_run_id"]
            )

    for source in upgraded["sources"]:
        if source["source_kind"] == "scout":
            source["source_kind"] = "market"
        metadata = source.setdefault("metadata", {})
        if not metadata.get("origin_run_id"):
            origins = source_origins.get(source["source_id"], set())
            if len(origins) != 1:
                raise ValueError("Persisted v2 source has no unambiguous origin run")
            metadata["origin_run_id"] = next(iter(origins))

    for item in upgraded["evidence"]:
        if item["source"] == "scout":
            item["source"] = "market"

    # Reuse current record defaults, derived presentation and the canonical
    # identity owner. Evidence IDs and document references stay unchanged.
    for key, model in (
        ("sources", SourceRecord),
        ("evidence", EvidenceItem),
        ("formulas", FormulaRecord),
    ):
        upgraded[key] = [
            model.model_validate_json(json.dumps(record)).model_dump(mode="json")
            for record in upgraded[key]
        ]
    upgraded = rekey_persisted_attribution_payload(upgraded)
    upgraded["graph_hash"] = canonical_attribution_graph_hash(upgraded)
    return AttributionGraphSnapshot.model_validate_json(json.dumps(upgraded))


def _remove_retired_field_digests(payload: dict[str, Any]) -> None:
    payload["schema_version"] = 4
    for item in payload.get("evidence", []):
        item.pop("fingerprint", None)
    for span in payload.get("evidence_spans", []):
        if span["kind"] == "structured":
            span.pop("value_hash", None)


def upgrade_persisted_run_snapshot(payload: dict[str, Any]) -> dict[str, Any]:
    """Project pre-versioned stored frontiers into the sole live schema.

    These records live inside durable checkpoints/transcripts, not published
    graphs. Source proofs remain their authority; no value hash is synthesized.
    """
    if "schema_version" in payload:
        return payload
    upgraded = deepcopy(payload)
    _remove_retired_field_digests(upgraded)
    return upgraded


def read_persisted_run_snapshot(payload: dict[str, Any]) -> AttributionRunSnapshot:
    return AttributionRunSnapshot.model_validate_json(
        json.dumps(upgrade_persisted_run_snapshot(payload))
    )


def upgrade_persisted_answer_payload(payload: dict[str, Any]) -> dict[str, Any]:
    """Adapt the explicit graph slots of stored answers/automation publications."""
    updated = payload
    for key in ("attribution", "title_attribution", "summary_attribution"):
        graph = payload.get(key)
        if isinstance(graph, dict) and graph.get("schema_version") in (2, 3):
            updated = {
                **updated,
                key: read_persisted_attribution(graph).model_dump(mode="json"),
            }
    publication = payload.get("publication")
    if isinstance(publication, dict):
        upgraded = upgrade_persisted_answer_payload(publication)
        if upgraded is not publication:
            updated = {**updated, "publication": upgraded}
    return updated
