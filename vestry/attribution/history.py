"""Read-only upcasting of persisted attribution snapshots.

The live contract is v4. Historical digests remain publication metadata; reads
validate typed values and reference closure without rehashing stored content.
"""

from __future__ import annotations

import json
from copy import deepcopy
from typing import Any

from vestry.attribution.contracts import (
    AnswerDocument,
    AttributionGraphSnapshot,
    AttributionRunSnapshot,
    contextual_claim_text,
    table_claim_contexts,
)
from vestry.infrastructure.failure_diagnostics import annotate_failure


def read_persisted_attribution(
    payload: dict[str, Any], *, document: AnswerDocument | None = None
) -> AttributionGraphSnapshot:
    try:
        version = payload.get("schema_version")
        if version not in (2, 3):
            return AttributionGraphSnapshot.model_validate_json(json.dumps(payload))

        upgraded = deepcopy(payload)
        _remove_retired_field_digests(upgraded)
        _upgrade_legacy_records(upgraded)
        graph = AttributionGraphSnapshot.model_validate_json(json.dumps(upgraded))
        if document is None:
            return graph
        # Older compilers excluded all bound cells from table row context. Current
        # compilers exclude only numeric cells. Upgrade that known representation;
        # leave document spans, evidence IDs and edge bindings untouched.
        evidence = {item.evidence_id: item for item in graph.evidence}
        legacy_contexts = table_claim_contexts(
            document.blocks, evidence, include_bound_literals=False
        )
        current_contexts = table_claim_contexts(document.blocks, evidence)
        claims = {claim.claim_id: claim for claim in graph.claims}
        for span in graph.answer_spans:
            claim = claims[span.claim_id]
            container = span.start.container_id
            if (
                container in legacy_contexts
                and claim.claim_text
                == contextual_claim_text(span.quote, legacy_contexts[container])
            ):
                claims[span.claim_id] = claim.model_copy(
                    update={
                        "claim_text": contextual_claim_text(
                            span.quote, current_contexts[container]
                        )
                    }
                )
        return graph.model_copy(update={"claims": tuple(claims.values())})
    except Exception as exc:
        identity = payload if isinstance(payload, dict) else {}
        annotate_failure(
            exc,
            operation="attribution.graph.read",
            identity={
                key: identity.get(key)
                for key in ("session_id", "run_id", "schema_version")
            },
            inputs={
                "payload": payload,
                "document": document.model_dump(mode="json") if document else None,
            },
        )
        raise


def _upgrade_legacy_records(payload: dict[str, Any]) -> None:
    """Adapt retired field names while preserving stored identities/references."""
    for source in payload.get("sources", []):
        if source["source_kind"] == "scout":
            source["source_kind"] = "market"
    for item in payload.get("evidence", []):
        if item["source"] == "scout":
            item["source"] = "market"
    for formula in payload.get("formulas", []):
        formula.setdefault("kind", "decimal_expression")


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
    _upgrade_legacy_records(upgraded)
    return upgraded


def read_persisted_run_snapshot(payload: dict[str, Any]) -> AttributionRunSnapshot:
    try:
        return AttributionRunSnapshot.model_validate_json(
            json.dumps(upgrade_persisted_run_snapshot(payload))
        )
    except Exception as exc:
        identity = payload if isinstance(payload, dict) else {}
        annotate_failure(
            exc,
            operation="attribution.snapshot.read",
            identity={
                key: identity.get(key)
                for key in ("session_id", "run_id", "schema_version")
            },
            inputs={"payload": payload},
        )
        raise


def upgrade_persisted_answer_payload(payload: dict[str, Any]) -> dict[str, Any]:
    """Adapt the explicit graph slots of stored answers/automation publications."""
    updated = payload
    for key in ("attribution", "title_attribution", "summary_attribution"):
        graph = payload.get(key)
        if isinstance(graph, dict) and graph.get("schema_version") in (2, 3):
            raw_document = payload.get(key.replace("attribution", "document"))
            document = (
                AnswerDocument.model_validate_json(json.dumps(raw_document))
                if isinstance(raw_document, dict)
                else None
            )
            updated = {
                **updated,
                key: read_persisted_attribution(graph, document=document).model_dump(
                    mode="json"
                ),
            }
    publication = payload.get("publication")
    if isinstance(publication, dict):
        upgraded = upgrade_persisted_answer_payload(publication)
        if upgraded is not publication:
            updated = {**updated, "publication": upgraded}
    return updated


def upgrade_persisted_frontier_event(payload: dict[str, Any]) -> dict[str, Any]:
    """Remove retired delivery digests and normalize legacy source names."""
    if "frontier" in payload:
        return payload
    updated = {key: value for key, value in payload.items() if key != "snapshot_hash"}
    added = []
    for entry in payload["added"]:
        item = entry["item"]
        if "fingerprint" in item or item["source"] == "scout":
            item = {key: value for key, value in item.items() if key != "fingerprint"}
            if item["source"] == "scout":
                item["source"] = "market"
            entry = {**entry, "item": item}
        added.append(entry)
    updated["added"] = added
    return updated
