"""Incremental storage for immutable attribution records.

Snapshots are ordered frontiers over records, not copies of the whole graph.
PostgreSQL owns the record identity and COPY writes only the appended suffix.
The enclosing checkpoint transaction owns atomicity.
"""

import json

from pydantic import TypeAdapter

from vestry.attribution.contracts import AttributionRunSnapshot

RECORD_KINDS = ("sources", "evidence", "evidence_spans", "handles", "formulas")


async def create_attribution_records(conn):
    await conn.execute("""
        CREATE TABLE IF NOT EXISTS rag_attribution_records (
            user_id TEXT NOT NULL,
            session_id TEXT NOT NULL,
            run_id TEXT NOT NULL,
            kind TEXT NOT NULL,
            ordinal BIGINT NOT NULL,
            payload JSONB NOT NULL,
            PRIMARY KEY (user_id, session_id, run_id, kind, ordinal)
        )
    """)


async def migrate_attribution_frontiers(conn):
    """Move live embedded checkpoints once; readers use only record frontiers."""
    from vestry.attribution.history import read_persisted_run_snapshot
    from vestry.runtime.durable_intent import stable_payload_sha256

    rows = await conn.fetch("""
        SELECT user_id, session_id, run_id, checkpoint FROM rag_intent_checkpoints
        WHERE status IN ('active', 'claimed')
          AND jsonb_typeof(checkpoint->'attribution_snapshot') = 'object'
          AND checkpoint->'attribution_snapshot'->>'storage_version' IS NULL
        FOR UPDATE
    """)
    for row in rows:
        payload = json.loads(row["checkpoint"])
        snapshot = read_persisted_run_snapshot(payload["attribution_snapshot"])
        await append_snapshot(conn, snapshot, user_id=row["user_id"])
        payload["attribution_snapshot"] = snapshot_frontier(snapshot)
        await conn.execute(
            "UPDATE rag_intent_checkpoints SET checkpoint=$4::jsonb, "
            "checkpoint_hash=$5 WHERE user_id=$1 AND session_id=$2 AND run_id=$3",
            row["user_id"],
            row["session_id"],
            row["run_id"],
            json.dumps(payload),
            stable_payload_sha256(payload),
        )
    rows = await conn.fetch("""
        SELECT global_seq, user_id, event FROM chat_run_events
        WHERE item_kind='attribution_frontier'
          AND event->'snapshot'->>'storage_version' IS NULL
        FOR UPDATE
    """)
    for row in rows:
        payload = json.loads(row["event"])
        snapshot = read_persisted_run_snapshot(payload["snapshot"])
        await append_snapshot(conn, snapshot, user_id=row["user_id"])
        payload["snapshot"] = snapshot_frontier(snapshot)
        await conn.execute(
            "UPDATE chat_run_events SET event=$2::jsonb WHERE global_seq=$1",
            row["global_seq"],
            json.dumps(payload),
        )


def snapshot_frontier(snapshot):
    return {
        "storage_version": 1,
        "schema_version": snapshot.schema_version,
        "run_id": snapshot.run_id,
        "session_id": snapshot.session_id,
        "counts": {kind: len(getattr(snapshot, kind)) for kind in RECORD_KINDS},
    }


async def append_snapshot(conn, snapshot, *, user_id):
    rows = await conn.fetch(
        "SELECT k.kind, last.ordinal + 1 AS count FROM unnest($4::text[]) k(kind) "
        "CROSS JOIN LATERAL (SELECT ordinal FROM rag_attribution_records "
        "WHERE user_id=$1 AND session_id=$2 AND run_id=$3 AND kind=k.kind "
        "ORDER BY ordinal DESC LIMIT 1) last",
        user_id,
        snapshot.session_id,
        snapshot.run_id,
        list(RECORD_KINDS),
    )
    counts = {row["kind"]: row["count"] for row in rows}
    if all(
        len(getattr(snapshot, kind)) <= counts.get(kind, 0) for kind in RECORD_KINDS
    ):
        return
    records = (
        (
            user_id,
            snapshot.session_id,
            snapshot.run_id,
            kind,
            ordinal,
            record.model_dump_json(),
        )
        for kind in RECORD_KINDS
        for ordinal, record in enumerate(getattr(snapshot, kind))
        if ordinal >= counts.get(kind, 0)
    )
    await conn.copy_records_to_table(
        "rag_attribution_records",
        columns=("user_id", "session_id", "run_id", "kind", "ordinal", "payload"),
        records=records,
    )


async def load_snapshot(conn, frontier, *, user_id):
    # Both checkpoint recovery and transcript replay use this storage boundary.
    # Embedded historical snapshots already contain the records; indexed
    # frontiers need their records restored before entering runtime contracts.
    if "storage_version" not in frontier:
        from vestry.attribution.history import read_persisted_run_snapshot

        return read_persisted_run_snapshot(frontier)

    from vestry.attribution.contracts import (
        EvidenceHandle,
        EvidenceItem,
        EvidenceSpan,
        FormulaRecord,
        SourceRecord,
    )

    models = dict(
        zip(
            RECORD_KINDS,
            (
                TypeAdapter(SourceRecord),
                TypeAdapter(EvidenceItem),
                TypeAdapter(EvidenceSpan),
                TypeAdapter(EvidenceHandle),
                TypeAdapter(FormulaRecord),
            ),
            strict=True,
        )
    )
    records = {kind: [] for kind in RECORD_KINDS}
    rows = await conn.fetch(
        "SELECT r.kind, r.ordinal, r.payload FROM rag_attribution_records r "
        "JOIN jsonb_each_text($4::jsonb) c ON c.key=r.kind "
        "WHERE r.user_id=$1 AND r.session_id=$2 AND r.run_id=$3 "
        "AND r.ordinal < c.value::bigint ORDER BY r.kind, r.ordinal",
        user_id,
        frontier["session_id"],
        frontier["run_id"],
        json.dumps(frontier["counts"]),
    )
    for row in rows:
        records[row["kind"]].append(models[row["kind"]].validate_json(row["payload"]))
    if {kind: len(values) for kind, values in records.items()} != frontier["counts"]:
        raise ValueError("Attribution frontier has missing records")
    return AttributionRunSnapshot.from_records(
        run_id=frontier["run_id"],
        session_id=frontier["session_id"],
        **{kind: tuple(values) for kind, values in records.items()},
    )
