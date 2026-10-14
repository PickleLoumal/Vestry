import copy
import hashlib
import json
from decimal import Decimal

import pytest
from pydantic import ValidationError

from vestry.attribution.anchors import value_anchor
from vestry.attribution.compiler import AnswerAttributor
from vestry.attribution.contracts import (
    AttributionGraphSnapshot,
    CanonicalQuantity,
    EvidenceDraft,
)
from vestry.attribution.history import read_persisted_attribution
from vestry.attribution.run import AttributionRun
from vestry.infrastructure.runtime_store.store import RuntimeStore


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
    assert restored.attribution.schema_version == 3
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
