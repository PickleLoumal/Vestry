import copy
import hashlib
import json
from datetime import UTC, datetime
from decimal import Decimal

import pytest
from pydantic import ValidationError

from vestry.attribution.anchors import value_anchor
from vestry.attribution.compiler import AnswerAttributor
from vestry.attribution.contracts import (
    AttributionGraphSnapshot,
    CanonicalQuantity,
    EvidenceDraft,
    canonical_attribution_graph_hash,
)
from vestry.attribution.history import (
    read_persisted_attribution,
    read_persisted_run_snapshot,
)
from vestry.attribution.run import AttributionRun
from vestry.infrastructure.runtime_store.store import RuntimeStore
from vestry.runtime.chat_protocol import protocol_record_notification
from vestry.runtime.chat_turn_control import ChatProtocolRecord
from vestry.runtime.transcript_items import AttributionFrontierItem


def sign_legacy(graph):
    payload = {key: value for key, value in graph.items() if key != "graph_hash"}
    graph["graph_hash"] = hashlib.sha256(
        json.dumps(
            payload, ensure_ascii=False, separators=(",", ":"), sort_keys=True
        ).encode()
    ).hexdigest()


def legacy_answer():
    run = AttributionRun.open(run_id="old-run", session_id="old-session")
    handle = run.ingest_tool_result(
        call_id="old-call",
        tool_name="ledger",
        drafts=[
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label="Cash",
                display_value="12.50 HKD",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("12.50"),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                ),
                source_revision="old-ledger",
                locator="accounts.cash.balance",
            )
        ],
    )[0]
    answer = AnswerAttributor.compile(
        raw_markdown=f"Cash is {value_anchor(handle.alias, handle.display_value)}.",
        evidence=run.freeze(),
    )
    graph = answer.attribution.model_dump(mode="json")
    graph["schema_version"] = 2
    ids = {}
    for index, source in enumerate(graph["sources"]):
        ids[source["source_id"]] = f"legacy-source-{index}"
        source["source_id"] = ids[source["source_id"]]
        source["metadata"].pop("origin_run_id")
    for span in graph["evidence_spans"]:
        span["source_id"] = ids[span["source_id"]]
    for item in graph["evidence"]:
        item["fingerprint"] = "a" * 64
        item.pop("presentation")
    sign_legacy(graph)
    return answer, graph


def test_verified_history_upcast_keeps_document_values_and_original_storage():
    answer, graph = legacy_answer()
    original = copy.deepcopy(graph)
    restored = RuntimeStore._attributed_answer_from_jsonb(
        document_value=answer.document.model_dump(mode="json"),
        attribution_value=graph,
    )
    assert restored.document == answer.document
    assert restored.attribution.schema_version == 4
    assert restored.attribution.evidence[0].quantity.decimal_value == Decimal("12.50")
    assert (
        restored.attribution.evidence[0].evidence_id
        == graph["evidence"][0]["evidence_id"]
    )
    assert graph == original
    assert (
        read_persisted_attribution(restored.attribution.model_dump(mode="json"))
        == restored.attribution
    )
    with pytest.raises(ValidationError):
        AttributionGraphSnapshot.model_validate_json(json.dumps(graph))


def test_old_proof_is_checked_before_rekeying_and_current_proof_stays_strict():
    answer, graph = legacy_answer()
    graph["evidence"][0]["label"] = "Tampered"
    with pytest.raises(ValueError, match="hash mismatch"):
        read_persisted_attribution(graph)
    current = answer.attribution.model_dump(mode="json")
    current["graph_hash"] = "0" * 64
    with pytest.raises(ValidationError, match="hash mismatch"):
        read_persisted_attribution(current)


def test_authenticated_legacy_graph_still_requires_reference_closure():
    _, graph = legacy_answer()
    graph["evidence"][0]["source_span_ids"] = ["unknown-span"]
    sign_legacy(graph)
    with pytest.raises((ValueError, KeyError)):
        read_persisted_attribution(graph)


def test_v3_graph_keeps_all_evidence_without_per_field_digests():
    answer, _ = legacy_answer()
    graph = answer.attribution.model_dump(mode="json")
    graph["schema_version"] = 3
    for item in graph["evidence"]:
        item["fingerprint"] = "a" * 64
    for span in graph["evidence_spans"]:
        span["value_hash"] = "b" * 64
    graph["graph_hash"] = canonical_attribution_graph_hash(
        {key: value for key, value in graph.items() if key != "graph_hash"}
    )
    original = copy.deepcopy(graph)
    restored = read_persisted_attribution(graph)
    assert restored == answer.attribution
    assert graph == original
    graph["evidence"][0]["quantity"]["decimal_value"] = "1200"
    with pytest.raises(ValueError, match="hash mismatch"):
        read_persisted_attribution(graph)


def test_unversioned_frontier_replays_values_and_references_without_field_hashes():
    run = AttributionRun.open(run_id="paused", session_id="session")
    run.ingest_tool_result(
        call_id="lookup",
        tool_name="vql",
        drafts=[
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label="Account",
                display_value="Cash",
                source_revision="ledger",
                locator="account.name",
            )
        ],
    )
    snapshot = run.freeze()
    stored = snapshot.model_dump(mode="json")
    stored.pop("schema_version")
    stored["evidence"][0]["fingerprint"] = "a" * 64
    stored["evidence_spans"][0]["value_hash"] = "b" * 64
    original = copy.deepcopy(stored)
    assert read_persisted_run_snapshot(stored) == snapshot
    assert (
        AttributionFrontierItem.from_persisted(
            {"type": "attribution_frontier", "run_id": "paused", "snapshot": stored}
        ).snapshot
        == snapshot
    )
    assert stored == original
    resumed = AttributionRun.from_snapshot(read_persisted_run_snapshot(stored))
    assert resumed.freeze() == snapshot


def test_stored_protocol_answer_and_frontier_deliver_the_current_contract():
    answer, graph = legacy_answer()
    original = copy.deepcopy(graph)

    def notification(method, params):
        return protocol_record_notification(
            ChatProtocolRecord(
                user_id="user",
                thread_id="old-session",
                turn_id="old-run",
                sequence=1,
                source_key="event",
                source_sequence=1,
                record_kind="sidecar",
                payload={"method": method, "params": params},
                context_only=False,
                created_at=datetime.now(UTC),
            )
        )

    projected = notification(
        "vestry/answer/document",
        {"document": answer.document.model_dump(mode="json"), "attribution": graph},
    )
    restored = AttributionGraphSnapshot.model_validate_json(
        json.dumps(projected["params"]["attribution"])
    )
    assert restored.evidence == answer.attribution.evidence
    assert graph == original

    item = graph["evidence"][0]
    frontier = {"added": [{"model_ref": "v1", "handle": "unchanged", "item": item}]}
    projected = notification("vestry/evidence/frontierUpdated", frontier)
    assert projected["params"]["added"][0]["model_ref"] == "v1"
    assert projected["params"]["added"][0]["handle"] == "unchanged"
    assert projected["params"]["added"][0]["item"]["quantity"] == item["quantity"]
    assert "fingerprint" not in projected["params"]["added"][0]["item"]
    assert graph == original
