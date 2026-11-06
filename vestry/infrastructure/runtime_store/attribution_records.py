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
    return (await load_snapshots(conn, (frontier,), user_id=user_id))[0]


async def load_snapshots(conn, frontiers, *, user_id):
    """Decode a read's immutable frontiers once, sharing identical records.

    The caller retains these typed snapshots for the lifetime of its transcript.
    Protocol/UI reads keep storage references and never expand this graph.
    """
    from vestry.attribution.contracts import (
        EvidenceHandle,
        EvidenceItem,
        EvidenceSpan,
        FormulaRecord,
        SourceRecord,
    )
    from vestry.attribution.history import read_persisted_run_snapshot

    snapshots = [None] * len(frontiers)
    indexed = []
    positions = []
    for position, frontier in enumerate(frontiers):
        if "storage_version" in frontier:
            indexed.append(frontier)
            positions.append(position)
        else:
            snapshots[position] = read_persisted_run_snapshot(frontier)
    if not indexed:
        return tuple(snapshots)
    models = dict(
        zip(
            RECORD_KINDS,
            map(
                TypeAdapter,
                (
                    SourceRecord,
                    EvidenceItem,
                    EvidenceSpan,
                    EvidenceHandle,
                    FormulaRecord,
                ),
            ),
            strict=True,
        )
    )
    records = [{kind: [] for kind in RECORD_KINDS} for _ in indexed]
    rows = await conn.fetch(
        "SELECT f.ordinality - 1 AS snapshot_index, r.kind, r.ordinal, r.payload "
        "FROM jsonb_array_elements($2::jsonb) WITH ORDINALITY "
        "AS f(frontier, ordinality) "
        "CROSS JOIN LATERAL jsonb_each_text(f.frontier->'counts') c "
        "JOIN rag_attribution_records r ON r.user_id=$1 "
        "AND r.session_id=f.frontier->>'session_id' "
        "AND r.run_id=f.frontier->>'run_id' AND r.kind=c.key "
        "AND r.ordinal < c.value::bigint "
        "ORDER BY f.ordinality, r.kind, r.ordinal",
        user_id,
        json.dumps(indexed),
    )
    decoded = {}
    for row in rows:
        key = (row["kind"], row["payload"])
        if key not in decoded:
            decoded[key] = models[row["kind"]].validate_json(row["payload"])
        records[row["snapshot_index"]][row["kind"]].append(decoded[key])
    for position, frontier, values in zip(positions, indexed, records, strict=True):
        if {kind: len(items) for kind, items in values.items()} != frontier["counts"]:
            raise ValueError("Attribution frontier has missing records")
        snapshots[position] = AttributionRunSnapshot.from_records(
            run_id=frontier["run_id"],
            session_id=frontier["session_id"],
            **{kind: tuple(items) for kind, items in values.items()},
        )
    return tuple(snapshots)
