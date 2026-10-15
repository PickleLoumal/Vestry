import json

import pytest

from vestry.attribution.contracts import (
    EvidenceDerivationDraft,
    EvidenceDerivationInput,
    EvidenceDraft,
)
from vestry.attribution.run import AttributionRun, DerivationResolutionError
from vestry.orchestrator.tool_runtime_handlers import _materialize_attributed_output
from vestry.runtime.loop.execution import _attribution_frontier_hash


def draft(label="row", locator="row"):
    return EvidenceDraft(
        source="ledger",
        kind="observation",
        label=label,
        display_value=label,
        source_revision="rev",
        locator=locator,
    )


def test_empty_results_and_replays_reuse_the_owned_frontier(monkeypatch):
    run = AttributionRun.open(run_id="r", session_id="s")
    (handle,) = run.ingest_tool_result(
        call_id="one", tool_name="read", drafts=[draft()]
    )
    frozen = run.freeze()
    digest = run.frontier_hash()
    assert digest == _attribution_frontier_hash(frozen)
    run.ingest_tool_result(call_id="one", tool_name="read", drafts=[draft()])
    assert run.freeze() is frozen
    assert run.reference_for_evidence_id(handle.evidence_id) == "v1"
    assert run.frontier_hash() == digest
    monkeypatch.setattr(
        run, "freeze", lambda **_: pytest.fail("empty result froze graph")
    )
    assert _materialize_attributed_output(
        attribution_run=run,
        call_id="empty",
        tool_name="analysis_exec",
        output={},
        drafts=(),
    ) == {"evidence": []}


def test_failed_append_restores_cached_snapshot_and_reference_numbers():
    run = AttributionRun.open(run_id="r", session_id="s")
    run.ingest_tool_result(call_id="one", tool_name="read", drafts=[draft()])
    frozen, digest = run.freeze(), run.frontier_hash()
    broken = draft("broken").model_copy(
        update={
            "kind": "calculation",
            "derivation": EvidenceDerivationDraft(
                expression="e_00000000000000000000",
                inputs=(EvidenceDerivationInput(alias="e_00000000000000000000"),),
            ),
        }
    )
    with pytest.raises(DerivationResolutionError):
        run.ingest_tool_result(call_id="two", tool_name="read", drafts=[broken])
    assert run.evidence_count == 1
    assert run.freeze() is frozen
    assert run.frontier_hash() == digest
    (second,) = run.ingest_tool_result(
        call_id="three", tool_name="read", drafts=[draft("next")]
    )
    assert run.reference_for_evidence_id(second.evidence_id) == "v2"
    assert run.freeze() is not frozen
    assert run.frontier_hash() != digest
    assert run.freeze(validate=True) == run.freeze()


def test_checkpoint_accepts_owned_snapshot_and_revalidates_persisted_json(monkeypatch):
    from pydantic import ValidationError

    from vestry.attribution.contracts import AttributionRunSnapshot
    from vestry.runtime.durable_intent import IntentFrontierCheckpoint

    run = AttributionRun.open(run_id="r", session_id="s")
    run.ingest_tool_result(call_id="one", tool_name="read", drafts=[draft()])
    frozen = run.freeze()
    arguments = {
        "phase": "admitted",
        "run_id": "r",
        "session_id": "s",
        "user_id": "u",
        "actor": "u",
        "query": "request",
        "provider": "deepseek",
        "provider_model": "m",
        "runtime_metadata": {},
        "frontier_index": 0,
    }
    checkpoint = IntentFrontierCheckpoint(**arguments, attribution_snapshot=frozen)
    assert checkpoint.attribution_snapshot is frozen
    stored = checkpoint.storage_payload()
    restored = IntentFrontierCheckpoint.model_validate_json(json.dumps(stored))
    assert restored.attribution_snapshot == frozen
    stored["attribution_snapshot"]["evidence"][0]["fingerprint"] = "0" * 64
    with pytest.raises(ValidationError):
        IntentFrontierCheckpoint.model_validate_json(json.dumps(stored))

    def reject(_):
        pytest.fail("live checkpoint revalidated the graph")

    monkeypatch.setattr(AttributionRunSnapshot, "model_validate_json", reject)
    live = IntentFrontierCheckpoint(**arguments, attribution_snapshot=frozen)
    assert live.attribution_snapshot is frozen


def test_checkpoint_encoding_reuses_graph_bytes_with_identical_storage_hash():
    from vestry.runtime.durable_intent import (
        DurableIntentCheckpointStore,
        IntentFrontierCheckpoint,
        stable_payload_sha256,
    )

    run = AttributionRun.open(run_id="r", session_id="s")
    run.ingest_tool_result(call_id="one", tool_name="read", drafts=[draft()])
    checkpoint = IntentFrontierCheckpoint(
        phase="admitted",
        run_id="r",
        session_id="s",
        user_id="u",
        actor="u",
        query="request",
        provider="deepseek",
        provider_model="m",
        runtime_metadata={},
        frontier_index=0,
        attribution_snapshot=run.freeze(),
    )
    store = DurableIntentCheckpointStore(memory=None)
    for query in ["request", "request two"]:
        current = checkpoint.model_copy(update={"query": query})
        payload, digest = store._serialize_checkpoint(current)
        assert json.loads(payload) == current.storage_payload()
        assert digest == stable_payload_sha256(current.storage_payload())
    cached = store._attribution_prefix
    store._serialize_checkpoint(checkpoint)
    assert store._attribution_prefix is cached
    run.ingest_tool_result(call_id="two", tool_name="read", drafts=[draft("new")])
    current = checkpoint.model_copy(update={"attribution_snapshot": run.freeze()})
    payload, digest = store._serialize_checkpoint(current)
    assert store._attribution_prefix is not cached
    assert digest == stable_payload_sha256(current.storage_payload())
    assert json.loads(payload) == current.storage_payload()


def test_new_formula_cycle_rolls_back_without_revalidating_the_old_graph():
    from decimal import Decimal

    from vestry.attribution.contracts import (
        CanonicalQuantity,
        EvidenceHandle,
        EvidenceIdentity,
    )

    run = AttributionRun.open(run_id="r", session_id="s")
    original = run.freeze()
    aliases = [
        EvidenceHandle.create(
            evidence_id=EvidenceIdentity.from_parts(
                run_id="r", call_id="cycle", ordinal=i
            ).evidence_id,
            display_value="1",
        ).alias
        for i in range(2)
    ]
    rows = [
        EvidenceDraft(
            source="calc",
            kind="calculation",
            label=str(i),
            display_value="1",
            source_revision="rev",
            locator=str(i),
            quantity=CanonicalQuantity(
                decimal_value=Decimal("1"), dimension="scalar", canonical_unit="scalar"
            ),
            derivation=EvidenceDerivationDraft(
                expression=aliases[1 - i],
                inputs=(EvidenceDerivationInput(alias=aliases[1 - i]),),
            ),
        )
        for i in range(2)
    ]
    with pytest.raises(ValueError, match="cycle"):
        run.ingest_tool_result(call_id="cycle", tool_name="calc", drafts=rows)
    assert run.evidence_count == 0
    assert run.freeze() is original
