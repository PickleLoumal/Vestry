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
    DecimalExpressionDerivationDraft,
    EvidenceDerivationInput,
    EvidenceDraft,
    EvidenceHandle,
    canonical_attribution_graph_hash,
    contextual_claim_text,
    table_claim_contexts,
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


def legacy_answer(*, calculation=False):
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
    if calculation:
        handle = run.ingest_tool_result(
            call_id="old-calculation",
            tool_name="analysis_exec",
            drafts=[
                EvidenceDraft(
                    source="calc",
                    kind="calculation",
                    label="Double cash",
                    display_value="25.00 HKD",
                    quantity=CanonicalQuantity(
                        decimal_value=Decimal("25.00"),
                        dimension="currency",
                        canonical_unit="HKD",
                        currency="HKD",
                    ),
                    source_revision="old-calculation",
                    locator="double_cash",
                    derivation=DecimalExpressionDerivationDraft(
                        expression="x0 * 2",
                        inputs=(
                            EvidenceDerivationInput(evidence_id=handle.evidence_id),
                        ),
                    ),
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
    for formula in graph["formulas"]:
        formula.pop("kind")
    sign_legacy(graph)
    return answer, graph


def test_old_formula_graph_preserves_values_and_references():
    answer, graph = legacy_answer(calculation=True)
    original = copy.deepcopy(graph)
    restored = read_persisted_attribution(graph)
    assert restored.graph_hash == graph["graph_hash"]
    assert restored.evidence == answer.attribution.evidence
    assert [s.source_id for s in restored.sources] == [
        s["source_id"] for s in graph["sources"]
    ]
    assert graph == original
    assert all(
        edge.formula_id in {f.formula_id for f in restored.formulas}
        for edge in restored.edges
        if edge.formula_id
    )


def test_pre_versioned_formula_frontier_uses_complete_record_upgrade():
    answer, graph = legacy_answer(calculation=True)
    stored = {
        key: graph[key]
        for key in (
            "run_id",
            "session_id",
            "sources",
            "evidence",
            "evidence_spans",
            "formulas",
        )
    }
    stored["handles"] = [
        EvidenceHandle.create(
            ordinal=index,
            evidence_id=item["evidence_id"],
            display_value=item["display_value"],
        ).model_dump(mode="json")
        for index, item in enumerate(stored["evidence"], 1)
    ]
    original = copy.deepcopy(stored)
    restored = read_persisted_run_snapshot(stored)
    assert restored.evidence == answer.attribution.evidence
    assert restored.formulas == answer.attribution.formulas
    assert [s.source_id for s in restored.sources] == [
        s["source_id"] for s in stored["sources"]
    ]
    assert stored == original
    assert read_persisted_run_snapshot(restored.model_dump(mode="json")) == restored


def test_history_upcast_keeps_document_values_and_original_storage():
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


def test_history_preserves_publication_digest_without_rehashing_defaults():
    answer, graph = legacy_answer()
    graph["graph_hash"] = "0" * 64
    restored = read_persisted_attribution(graph)
    assert restored.graph_hash == graph["graph_hash"]
    current = answer.attribution.model_dump(mode="json", exclude_none=True)
    current["graph_hash"] = "1" * 64
    assert read_persisted_attribution(current).graph_hash == current["graph_hash"]


def test_legacy_graph_still_requires_reference_closure():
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
    assert restored.graph_hash == graph["graph_hash"]
    assert restored.evidence == answer.attribution.evidence
    assert [s.source_id for s in restored.sources] == [
        s["source_id"] for s in graph["sources"]
    ]
    assert graph == original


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
    frontier = {
        "snapshot_hash": "a" * 64,
        "added": [{"model_ref": "v1", "handle": "unchanged", "item": item}],
    }
    projected = notification("vestry/evidence/frontierUpdated", frontier)
    assert "snapshot_hash" not in projected["params"]
    assert projected["params"]["added"][0]["model_ref"] == "v1"
    assert projected["params"]["added"][0]["handle"] == "unchanged"
    assert projected["params"]["added"][0]["item"]["quantity"] == item["quantity"]
    assert "fingerprint" not in projected["params"]["added"][0]["item"]
    assert graph == original


def test_legacy_table_context_upgrades_without_rewriting_answer_or_bindings():
    run = AttributionRun.open(run_id="table-run", session_id="table-session")
    handles = run.ingest_tool_result(
        call_id="table-call",
        tool_name="ledger",
        drafts=[
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label="Account",
                display_value="Cash",
                source_revision="ledger",
                locator="account.name",
            ),
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label="Balance",
                display_value="12.50 HKD",
                source_revision="ledger",
                locator="account.balance",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("12.50"),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                ),
            ),
        ],
    )
    answer = AnswerAttributor.compile(
        raw_markdown="| Account | Balance |\n|---|---|\n| "
        + " | ".join(value_anchor(h.alias, h.display_value) for h in handles)
        + " |",
        evidence=run.freeze(),
    )
    graph = answer.attribution.model_dump(mode="json")
    graph["schema_version"] = 3
    contexts = table_claim_contexts(
        answer.document.blocks,
        {e.evidence_id: e for e in answer.attribution.evidence},
        include_bound_literals=False,
    )
    claims = {c["claim_id"]: c for c in graph["claims"]}
    for span in answer.attribution.answer_spans:
        claims[span.claim_id]["claim_text"] = contextual_claim_text(
            span.quote, contexts[span.start.container_id]
        )
    original = copy.deepcopy(graph)
    restored = RuntimeStore._attributed_answer_from_jsonb(
        document_value=answer.document.model_dump(mode="json"), attribution_value=graph
    )
    assert restored.document == answer.document
    assert restored.attribution.claims == answer.attribution.claims
    assert restored.attribution.edges == answer.attribution.edges
    assert restored.attribution.evidence == answer.attribution.evidence
    assert graph == original


@pytest.mark.asyncio
async def test_canonical_context_resolves_stored_frontier_before_runtime_parse():
    from contextlib import asynccontextmanager
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from vestry.infrastructure.runtime_store.attribution_records import (
        RECORD_KINDS,
        snapshot_frontier,
    )
    from vestry.runtime.chat_turn_control import PostgresChatTurnControl

    run = AttributionRun.open(run_id="stored-run", session_id="original-session")
    run.ingest_tool_result(
        call_id="read",
        tool_name="ledger",
        drafts=[
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label="Cash",
                display_value="12.50 HKD",
                source_revision="ledger",
                locator="balance",
            )
        ],
    )
    snapshot = run.freeze()
    stored = snapshot_frontier(snapshot)
    row = {
        "user_id": "user",
        "thread_id": "forked-thread",
        "turn_id": "stored-run",
        "sequence": 1,
        "source_key": "rollout:1",
        "source_sequence": 1,
        "record_kind": "context_marker",
        "context_only": True,
        "created_at": datetime.now(UTC),
        "payload": {
            "markerKind": "attribution_frontier",
            "item": {
                "type": "attribution_frontier",
                "run_id": "stored-run",
                "snapshot": stored,
            },
        },
    }

    from tests.test_context_assembly import _committed_tool_run

    rollout = _committed_tool_run(
        snapshot.run_id,
        user="Read cash",
        answer="Done",
        call_id="read",
        output=json.dumps({"ref": snapshot.handles[0].alias}),
    )
    protocol_rows = [
        row,
        *[
            {
                **row,
                "sequence": index + 2,
                "payload": {"markerKind": record.item_kind, "item": record.event},
            }
            for index, record in enumerate(rollout)
        ],
    ]

    async def fetch(sql, *args):
        if "chat_protocol_records" in sql:
            if "record.payload->>'markerKind'" in sql:
                after, before, kinds = args[3:6]
                return [
                    record
                    for record in protocol_rows
                    if (after is None or record["sequence"] > after)
                    and (before is None or record["sequence"] < before)
                    and (kinds is None or record["payload"]["markerKind"] in kinds)
                ]
            return protocol_rows
        assert args[0] == "user"
        if "rag_attribution_index_frontiers" in sql:
            return [
                {
                    "session_id": snapshot.session_id,
                    "run_id": snapshot.run_id,
                    "counts": json.dumps(stored["counts"]),
                }
            ]
        if "rag_attribution_record_index" in sql:
            return [
                {
                    "snapshot_index": 0,
                    "kind": kind,
                    "start": 0,
                    "finish": len(getattr(snapshot, kind)),
                }
                for kind in RECORD_KINDS
            ]
        assert "rag_attribution_records" in sql
        rows = [
            {
                "snapshot_index": 0,
                "kind": kind,
                "ordinal": index,
                "payload": record.model_dump_json(),
            }
            for kind in RECORD_KINDS
            for index, record in enumerate(getattr(snapshot, kind))
        ]
        return rows

    connection = SimpleNamespace(fetch=AsyncMock(side_effect=fetch))

    @asynccontextmanager
    async def connect():
        yield connection

    control = PostgresChatTurnControl(
        memory=SimpleNamespace(_connection=connect), event_store=None
    )
    records = await control.protocol_records(
        user_id="user", thread_id="forked-thread", record_kinds=("context_marker",)
    )
    assert records[0].payload["item"]["snapshot"] == stored
    from vestry.runtime.loop.context_assembly import CanonicalChatTranscriptStore

    transcript = await CanonicalChatTranscriptStore.from_turn_control(
        control, "forked-thread", user_id="user"
    )
    assert transcript.attribution_frontiers == (snapshot,)
    assert transcript.attribution_frontiers[0].session_id == "original-session"
    assert row["payload"]["item"]["snapshot"] == stored
