"""Verified, read-only upcasting of persisted attribution snapshots.

The live contract remains v3. Historical v2 proof is checked before adapting
its identities; no database rows or original verification receipts are edited.
"""

from __future__ import annotations

import hashlib
import json
from copy import deepcopy
from typing import Any

from vestry.attribution.contracts import (
    AttributionGraphSnapshot,
    EvidenceItem,
    FormulaRecord,
    SourceRecord,
    _stable_attribution_graph_hash_payload,
    canonical_attribution_graph_hash,
)
from vestry.attribution.identity import rekey_persisted_attribution_payload


def read_persisted_attribution(payload: dict[str, Any]) -> AttributionGraphSnapshot:
    if payload.get("schema_version") != 2:
        return AttributionGraphSnapshot.model_validate_json(json.dumps(payload))

    # v2 used Python's sorted JSON (not the v3 ECMAScript canonicalization).
    original = {key: value for key, value in payload.items() if key != "graph_hash"}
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
        for candidate in (original, _stable_attribution_graph_hash_payload(original))
    }
    if payload.get("graph_hash") not in hashes:
        raise ValueError("Persisted v2 attribution graph hash mismatch")

    upgraded = deepcopy(original)
    upgraded["schema_version"] = 3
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
