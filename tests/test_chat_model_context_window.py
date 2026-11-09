from __future__ import annotations

import json
import os
import uuid
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
import pytest_asyncio

from tests.test_chat_turn_control import _control
from vestry.runtime.chat_turn_control import ChatProtocolRecord, PostgresChatTurnControl
from vestry.runtime.loop.context_assembly import (
    CanonicalChatTranscriptStore,
    _rollout_records_from_protocol,
)
from vestry.runtime.transcript_items import (
    ContextCheckpointItem,
    response_item_from_message,
)


def _record(sequence, turn_id, kind, item, *, user_id="owner"):
    return ChatProtocolRecord(
        user_id=user_id,
        thread_id="thread",
        turn_id=turn_id,
        sequence=sequence,
        source_key=f"fixture:{sequence}",
        source_sequence=sequence,
        record_kind="context_marker",
        context_only=True,
        payload={"markerKind": kind, "item": item},
        created_at=datetime.now(UTC),
    )


def _checkpoint(turn_id, text="A compact handoff."):
    return ContextCheckpointItem(
        message=text,
        replacement_history=[
            response_item_from_message(role="user", content=text, run_id=turn_id)
        ],
        original_item_count=20,
        reason="token_budget",
        trigger="auto",
        created_for_run_id=turn_id,
    ).model_dump(mode="json")


@pytest_asyncio.fixture(params=["memory", "postgres"])
async def model_window_store(request):
    if request.param == "memory":
        control = _control()

        async def insert(records):
            for record in records:
                control._protocol_records.setdefault(
                    (record.user_id, record.thread_id), {}
                )[record.sequence] = record

        yield control, insert
        return

    dsn = os.getenv("VESTRY_TEST_RAG_POSTGRES_DSN")
    if not dsn:
        pytest.skip("Set VESTRY_TEST_RAG_POSTGRES_DSN for the actual SQL window test")
    import asyncpg

    conn = await asyncpg.connect(dsn)
    schema = "model_window_" + uuid.uuid4().hex
    try:
        await conn.execute(f'CREATE SCHEMA "{schema}"')
        await conn.execute(f'SET search_path TO "{schema}"')
        await conn.execute("""
            CREATE TABLE chat_turns (
                user_id text, session_id text, turn_id text,
                PRIMARY KEY(user_id,session_id,turn_id)
            );
            CREATE TABLE chat_protocol_records (
                user_id text, thread_id text, turn_id text, sequence bigint,
                source_key text, source_sequence bigint, record_kind text,
                payload jsonb, context_only boolean, created_at timestamptz
            );
        """)

        @asynccontextmanager
        async def connection():
            yield conn

        control = PostgresChatTurnControl(
            memory=SimpleNamespace(_connection=connection),
            event_store=None,
        )

        async def insert(records):
            for record in records:
                await conn.execute(
                    "INSERT INTO chat_turns VALUES($1,$2,$3) ON CONFLICT DO NOTHING",
                    record.user_id,
                    record.thread_id,
                    record.turn_id,
                )
                await conn.execute(
                    "INSERT INTO chat_protocol_records "
                    "VALUES($1,$2,$3,$4,$5,$6,$7,$8::jsonb,$9,$10)",
                    record.user_id,
                    record.thread_id,
                    record.turn_id,
                    record.sequence,
                    record.source_key,
                    record.source_sequence,
                    record.record_kind,
                    json.dumps(record.payload),
                    record.context_only,
                    record.created_at,
                )

        yield control, insert
    finally:
        await conn.execute("SET search_path TO public")
        await conn.execute(f'DROP SCHEMA "{schema}" CASCADE')
        await conn.close()


@pytest.mark.asyncio
async def test_model_window_skips_invalid_new_checkpoint_without_loading_archive(
    model_window_store,
):
    control, insert = model_window_store
    await insert(
        [
            _record(
                1,
                "old",
                "emitted_event",
                {"event": "run_completed", "output": "invalid archived output"},
            ),
            _record(2, "valid", "context_checkpoint", _checkpoint("valid")),
            _record(
                3, "invalid", "context_checkpoint", {"replacement_history": "invalid"}
            ),
            _record(
                4, "tail", "response_item", {"role": "user", "content": "continue"}
            ),
            _record(5, "active", "context_checkpoint", _checkpoint("active")),
            _record(
                6,
                "other",
                "context_checkpoint",
                _checkpoint("other"),
                user_id="other-user",
            ),
        ]
    )
    records = await control.model_context_records(
        user_id="owner", thread_id="thread", exclude_turn_id="active"
    )
    assert [record.sequence for record in records] == [2, 3, 4]
    # The invalid old completion never crosses the decode/validation boundary.
    store = CanonicalChatTranscriptStore(
        records=_rollout_records_from_protocol(records)
    )
    assert store.latest_context_checkpoint().created_for_run_id == "valid"
    assert "old" not in store._completed_outputs


@pytest.mark.asyncio
async def test_model_window_keeps_required_proof_and_rejects_uncommitted_summary(
    model_window_store,
):
    control, insert = model_window_store
    # The structured value ref requires the checkpoint's proof owner.
    text = "Retain [value:v1]."
    from vestry.attribution.references import model_references_in

    assert model_references_in(text)
    await insert(
        [
            _record(
                1, "proof", "attribution_frontier", {"run_id": "proof", "snapshot": {}}
            ),
            _record(
                2,
                "old",
                "emitted_event",
                {"event": "run_completed", "output": "must not read"},
            ),
            _record(3, "proof", "context_checkpoint", _checkpoint("proof", text)),
            _record(
                4, "uncommitted", "context_checkpoint", _checkpoint("uncommitted", text)
            ),
        ]
    )
    records = await control.model_context_records(user_id="owner", thread_id="thread")
    assert [record.sequence for record in records] == [1, 3, 4]
    assert records[0].payload["markerKind"] == "attribution_frontier"
    store = CanonicalChatTranscriptStore(
        records=_rollout_records_from_protocol(records)
    )
    assert store.latest_context_checkpoint().created_for_run_id == "proof"


@pytest.mark.asyncio
async def test_overflow_signal_is_provider_scoped_and_cleared_by_new_checkpoint(
    model_window_store,
):
    control, insert = model_window_store
    overflow = _record(
        1,
        "failed",
        "context_window_exceeded",
        {"provider": "deepseek", "model": "deepseek-v4"},
    )
    await insert([overflow])
    records = await control.model_context_records(user_id="owner", thread_id="thread")
    store = CanonicalChatTranscriptStore(
        records=_rollout_records_from_protocol(records)
    )
    assert store.context_window_exceeded(provider="deepseek", model="deepseek-v4")
    assert not store.context_window_exceeded(provider="openai", model="gpt-5")
    await insert([_record(2, "compact", "context_checkpoint", _checkpoint("compact"))])
    records = await control.model_context_records(user_id="owner", thread_id="thread")
    store = CanonicalChatTranscriptStore(
        records=_rollout_records_from_protocol(records)
    )
    assert not store.context_window_exceeded(provider="deepseek", model="deepseek-v4")


def test_summary_evidence_selection_closes_formula_inputs_without_unrelated_facts():
    from decimal import Decimal

    from vestry.attribution.contracts import (
        CanonicalQuantity,
        DecimalExpressionDerivationDraft,
        EvidenceDerivationInput,
        EvidenceDraft,
    )
    from vestry.attribution.run import AttributionRun
    from vestry.runtime.loop.evidence_catalog import (
        evidence_ids_referenced_by_provider_input,
    )

    run = AttributionRun.open(run_id="calculation", session_id="thread")
    drafts = []
    for locator, value, inputs in (
        ("a", 1, ()),
        ("b", 2, ()),
        ("sum", 3, ("a", "b")),
        ("double", 6, ("sum",)),
        ("unrelated", 99, ()),
    ):
        drafts.append(
            EvidenceDraft(
                source="calc" if inputs else "ledger",
                kind="calculation" if inputs else "fact",
                label=locator,
                locator=locator,
                display_value=f"HKD {value}.00",
                source_revision="rev1",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal(value),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                ),
                derivation=DecimalExpressionDerivationDraft(
                    expression="x0 + x1" if len(inputs) == 2 else "x0 * 2",
                    inputs=tuple(
                        EvidenceDerivationInput(locator=item) for item in inputs
                    ),
                )
                if inputs
                else None,
            )
        )
    run.ingest_tool_result(call_id="call", tool_name="ledger", drafts=tuple(drafts))
    snapshot = run.freeze()
    selected = evidence_ids_referenced_by_provider_input(
        snapshot,
        ["Retain [value:v4]."],
        require_resolved=True,
    )
    assert selected == {item.evidence_id for item in snapshot.evidence[:4]}
    assert len(snapshot.evidence) == 5
    with pytest.raises(ValueError, match="unknown evidence ref"):
        evidence_ids_referenced_by_provider_input(
            snapshot, ["[value:v999]"], require_resolved=True
        )


@pytest.mark.asyncio
async def test_no_evidence_checkpoint_does_not_load_old_proof_snapshot(
    model_window_store,
    monkeypatch,
):
    control, insert = model_window_store
    await insert(
        [
            _record(
                1,
                "summary",
                "attribution_frontier",
                {"run_id": "summary", "snapshot": {"expensive": "unused"}},
            ),
            _record(2, "summary", "context_checkpoint", _checkpoint("summary")),
        ]
    )
    selected = []

    async def snapshots(_self, *, user_id, frontiers, select_evidence=None):
        assert user_id == "owner"
        assert callable(select_evidence)
        selected.extend(frontiers)
        return ()

    monkeypatch.setattr(type(control), "attribution_snapshots", snapshots)
    store = await CanonicalChatTranscriptStore.from_turn_control(
        control, "thread", user_id="owner"
    )
    assert store.history_messages()
    assert selected == []
    assert [record.global_seq for record in store.records] == [2]


def test_next_run_imports_only_checkpoint_facts_and_explicit_recovery_ids():
    from tests.test_evidence_followup_contract import _record as rollout_record
    from tests.test_evidence_followup_contract import _store
    from vestry.attribution.run import AttributionRun

    original, snapshot = _store()
    checkpoint = ContextCheckpointItem.model_validate(
        _checkpoint(snapshot.run_id, "Balance [value:v1].")
    )
    store = CanonicalChatTranscriptStore(
        records=(
            *original.records,
            rollout_record(
                "context_checkpoint", checkpoint.model_dump(mode="json"), 1000
            ),
        )
    )
    selected = store.evidence_ids_for_replay(snapshot)
    assert selected == (snapshot.evidence[0].evidence_id,)
    next_run = AttributionRun.open(run_id="new", session_id=snapshot.session_id)
    next_run.import_snapshot(snapshot, evidence_ids=selected)
    assert len(next_run.freeze().evidence) == 1
    assert len(snapshot.evidence) == 2
    assert store.evidence_ids_for_replay(
        snapshot, current_query=snapshot.evidence[1].evidence_id
    ) == tuple(item.evidence_id for item in snapshot.evidence)
    assert "[value:v1]" in str(
        store.history_messages_for_attribution(next_run.freeze())
    )
