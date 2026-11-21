"""Incremental storage for immutable attribution records.

Snapshots are ordered frontiers over records, not copies of the whole graph.
PostgreSQL owns the record identity; writes contain only the appended suffix.
The enclosing checkpoint transaction owns atomicity.
"""

import json
from bisect import bisect_left
from itertools import batched
from types import SimpleNamespace

from pydantic import TypeAdapter

from vestry.attribution.contracts import AttributionRunSnapshot
from vestry.infrastructure.failure_diagnostics import annotate_failure

RECORD_KINDS = ("sources", "evidence", "evidence_spans", "handles", "formulas")
RECORD_BATCH_SIZE = 256


async def create_attribution_records(conn):
    async with conn.transaction():
        await _create_attribution_records(conn)


async def _create_attribution_records(conn):
    await conn.execute("""
        CREATE TABLE IF NOT EXISTS rag_attribution_records (
            user_id TEXT NOT NULL, session_id TEXT NOT NULL, run_id TEXT NOT NULL,
            kind TEXT NOT NULL, ordinal BIGINT NOT NULL, payload JSONB NOT NULL,
            PRIMARY KEY (user_id, session_id, run_id, kind, ordinal)
        )
    """)
    if await conn.fetchval(
        "SELECT to_regclass(format('%I.rag_attribution_record_index',"
        " current_schema()))"
    ):
        return
    # This is a rebuildable access index, not a second attribution/proof owner.
    await conn.execute("""
        CREATE TABLE rag_attribution_record_index (
            user_id TEXT NOT NULL, session_id TEXT NOT NULL, run_id TEXT NOT NULL,
            kind TEXT NOT NULL, ordinal BIGINT NOT NULL, record_key TEXT NOT NULL,
            dependencies TEXT[] NOT NULL,
            PRIMARY KEY(user_id,session_id,run_id,kind,ordinal),
            FOREIGN KEY(user_id,session_id,run_id,kind,ordinal)
              REFERENCES rag_attribution_records(user_id,session_id,run_id,kind,ordinal)
              ON DELETE CASCADE
        )
    """)
    await conn.execute("""
        CREATE INDEX idx_attribution_record_key ON rag_attribution_record_index
        (user_id,session_id,run_id,record_key)
    """)
    await conn.execute("""
        CREATE INDEX IF NOT EXISTS idx_attribution_native_result
        ON rag_attribution_records
        (user_id,session_id,run_id,
         (payload#>>'{metadata,vql_result,presentation_id}'))
        WHERE kind='evidence'
          AND payload#>>'{metadata,vql_result,presentation_id}' IS NOT NULL
    """)
    await conn.execute("""
        CREATE STATISTICS attribution_record_scope_stats (dependencies,mcv)
        ON user_id,session_id,run_id FROM rag_attribution_record_index
    """)


async def _insert_batches(conn, query, records):
    # INSERT ... unnest is a bounded, RLS-aware PostgreSQL bulk write. The
    # enclosing transaction still commits the entire frontier atomically.
    for batch in batched(records, RECORD_BATCH_SIZE):
        await conn.execute(
            query, *[list(column) for column in zip(*batch, strict=True)]
        )


async def _record_counts(conn, table, scopes, *, user_id):
    rows = await conn.fetch(
        "SELECT s.session_id,s.run_id,k.kind,last.ordinal + 1 AS count "
        "FROM unnest($2::text[],$3::text[]) s(session_id,run_id) "
        "CROSS JOIN unnest($4::text[]) k(kind) "
        f"CROSS JOIN LATERAL (SELECT ordinal FROM {table} "
        "WHERE user_id=$1 AND session_id=s.session_id AND run_id=s.run_id "
        "AND kind=k.kind "
        "ORDER BY ordinal DESC LIMIT 1) last",
        user_id,
        [session for session, _run in scopes],
        [run for _session, run in scopes],
        list(RECORD_KINDS),
    )
    counts = {scope: {} for scope in scopes}
    for row in rows:
        counts[row["session_id"], row["run_id"]][row["kind"]] = row["count"]
    return counts


async def _append_record_index(conn, snapshot, *, user_id, counts, positions=None):
    await _insert_batches(
        conn,
        """INSERT INTO rag_attribution_record_index
        (user_id,session_id,run_id,kind,ordinal,record_key,dependencies)
        SELECT user_id,session_id,run_id,kind,ordinal,record_key,
            ARRAY(SELECT jsonb_array_elements_text(dependencies))
        FROM unnest($1::text[],$2::text[],$3::text[],$4::text[],
                    $5::bigint[],$6::text[],$7::jsonb[])
             AS r(user_id,session_id,run_id,kind,ordinal,record_key,dependencies)
        ON CONFLICT (user_id,session_id,run_id,kind,ordinal) DO NOTHING""",
        (
            (
                user_id,
                snapshot.session_id,
                snapshot.run_id,
                kind,
                ordinal,
                key,
                json.dumps(dependencies),
            )
            for kind, ordinal, _record, key, dependencies in _indexed_records(
                snapshot, counts, positions
            )
        ),
    )


async def _ensure_record_index(conn, frontiers, *, user_id):
    """Materialize only requested immutable prefixes, never the whole database.

    Existing index ordinals are the projection cursor. Concurrent readers may
    compute the same immutable rows; their primary key arbitrates publication.
    No second directory, lease or process-local readiness cache is needed.
    """
    requested = {}
    for frontier in frontiers:
        key = frontier["session_id"], frontier["run_id"]
        counts = requested.setdefault(key, dict.fromkeys(RECORD_KINDS, 0))
        for kind, end in frontier["counts"].items():
            counts[kind] = max(counts[kind], end)
    indexed = await _record_counts(
        conn, "rag_attribution_record_index", requested, user_id=user_id
    )
    for (session_id, run_id), limits in requested.items():
        frontier = {"session_id": session_id, "run_id": run_id, "counts": limits}
        counts = indexed[session_id, run_id]
        if all(counts.get(kind, 0) >= end for kind, end in limits.items()):
            continue
        async with conn.transaction():
            records = {kind: [] for kind in RECORD_KINDS}
            positions = {kind: [] for kind in RECORD_KINDS}
            for kind, end in frontier["counts"].items():
                for start in range(0, end, RECORD_BATCH_SIZE):
                    rows = await conn.fetch(
                        "SELECT ordinal,payload FROM rag_attribution_records "
                        "WHERE user_id=$1 AND session_id=$2 AND run_id=$3 "
                        "AND kind=$4 AND ordinal >= $5 AND ordinal < $6 "
                        "ORDER BY ordinal",
                        user_id,
                        frontier["session_id"],
                        frontier["run_id"],
                        kind,
                        start,
                        min(start + RECORD_BATCH_SIZE, end),
                    )
                    positions[kind].extend(row["ordinal"] for row in rows)
                    records[kind].extend(
                        SimpleNamespace(**json.loads(row["payload"])) for row in rows
                    )
            await _append_record_index(
                conn,
                SimpleNamespace(
                    session_id=frontier["session_id"],
                    run_id=frontier["run_id"],
                    **records,
                ),
                user_id=user_id,
                counts=counts,
                positions=positions,
            )


def _record_key(kind, identity):
    return kind + ":" + identity


def _indexed_records(snapshot, counts=None, positions=None):
    """Index the canonical dependency relation alongside the immutable record."""
    from vestry.attribution.dependencies import EvidenceDependencies

    id_fields = {
        "sources": "source_id",
        "evidence_spans": "span_id",
        "formulas": "output_evidence_id",
    }
    positions = positions or {
        kind: range(len(getattr(snapshot, kind))) for kind in RECORD_KINDS
    }
    counts = counts or {}
    starts = {
        kind: bisect_left(positions[kind], counts.get(kind, 0)) for kind in RECORD_KINDS
    }
    pending = []
    locators = set()
    for kind in RECORD_KINDS:
        start = starts[kind]
        for ordinal, record in zip(
            positions[kind][start:], getattr(snapshot, kind)[start:], strict=True
        ):
            identity = getattr(record, id_fields.get(kind, "evidence_id"))
            dependencies = []
            if kind == "evidence":
                dependencies = [
                    _record_key("handles", identity),
                    *(
                        _record_key("evidence_spans", value)
                        for value in record.source_span_ids
                    ),
                ]
                for source_id, locator in EvidenceDependencies.references(record):
                    if source_id:
                        dependencies.append(_record_key("evidence", source_id))
                    else:
                        dependencies.append(locator)
                        locators.add(locator)
                if record.kind == "calculation":
                    dependencies.append(_record_key("formulas", identity))
            elif kind == "formulas":
                dependencies = [
                    _record_key("evidence", value)
                    for value in record.input_evidence_ids
                ]
            elif kind == "evidence_spans":
                dependencies = [_record_key("sources", record.source_id)]
            pending.append(
                (kind, ordinal, record, _record_key(kind, identity), dependencies)
            )

    # Only producer-coordinate dependencies need an evidence scan. Ordinary
    # appended facts do not rebuild a graph over every previous checkpoint.
    by_locator = {}
    if locators:
        for record in snapshot.evidence:
            locator = (record.origin_run_id, record.origin_call_id, record.locator)
            if locator in locators:
                by_locator[locator] = _record_key("evidence", record.evidence_id)
    needed = set()
    for *_, dependencies in pending:
        dependencies[:] = [
            value
            for dependency in dependencies
            if (
                value := dependency
                if isinstance(dependency, str)
                else by_locator.get(dependency)
            )
            is not None
        ]
        needed.update(dependencies)
    addresses = {
        key: f"{kind}:{ordinal}"
        for kind, ordinal, _, key, _ in pending
        if key in needed
    }
    missing = needed - addresses.keys()
    for kind in RECORD_KINDS:
        if not any(key.startswith(kind + ":") for key in missing):
            continue
        for ordinal, record in zip(
            positions[kind][: starts[kind]],
            getattr(snapshot, kind)[: starts[kind]],
            strict=True,
        ):
            key = _record_key(kind, getattr(record, id_fields.get(kind, "evidence_id")))
            if key in missing:
                addresses[key] = f"{kind}:{ordinal}"
    for kind, ordinal, record, key, dependencies in pending:
        yield (
            kind,
            ordinal,
            record,
            key,
            [addresses[d] for d in dependencies if d in addresses],
        )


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
    # Events, checkpoints and terminal commits share the existing run lock.
    from vestry.runtime.chat_run_events import ChatRunEventStore

    await ChatRunEventStore._lock_run_lifecycle(conn, run_id=snapshot.run_id)
    scope = snapshot.session_id, snapshot.run_id
    persisted = await _record_counts(
        conn,
        "rag_attribution_records",
        (scope,),
        user_id=user_id,
    )
    counts = persisted[scope]
    await _insert_batches(
        conn,
        """INSERT INTO rag_attribution_records
        (user_id,session_id,run_id,kind,ordinal,payload)
        SELECT * FROM unnest($1::text[],$2::text[],$3::text[],$4::text[],
                            $5::bigint[],$6::jsonb[])""",
        (
            (
                user_id,
                snapshot.session_id,
                snapshot.run_id,
                kind,
                ordinal,
                getattr(snapshot, kind)[ordinal].model_dump_json(
                    exclude={"presentation"} if kind == "evidence" else None
                ),
            )
            for kind in RECORD_KINDS
            for ordinal in range(counts.get(kind, 0), len(getattr(snapshot, kind)))
        ),
    )
    indexed = await _record_counts(
        conn,
        "rag_attribution_record_index",
        (scope,),
        user_id=user_id,
    )
    await _append_record_index(conn, snapshot, user_id=user_id, counts=indexed[scope])


async def load_snapshot(conn, frontier, *, user_id):
    return (await load_snapshots(conn, (frontier,), user_id=user_id))[0]


def _frontier_records_query(frontiers, *, user_id):
    return _record_ranges_query(
        frontiers,
        user_id=user_id,
        ranges=[
            (index, kind, 0, count)
            for index, frontier in enumerate(frontiers)
            for kind, count in frontier["counts"].items()
        ],
    )


def _record_ranges_query(frontiers, *, user_id, ranges):
    """Batch contiguous ranges and disjoint ordinal sets against the same PK."""
    grouped = {}
    for index, kind, start, finish in ranges:
        grouped.setdefault((index, kind), []).append((start, finish))
    sessions, runs, kinds, starts, ends, ordinals = [], [], [], [], [], []
    values = {"range": [], "ordinals": []}
    for (index, kind), spans in grouped.items():
        frontier = frontiers[index]
        sessions.append(frontier["session_id"])
        runs.append(frontier["run_id"])
        kinds.append(kind)
        i = len(sessions)
        if len(spans) == 1:
            shape = "range"
            start, finish = spans[0]
        else:
            shape = "ordinals"
            start = len(ordinals) + 1
            ordinals.extend(
                value for lower, upper in spans for value in range(lower, upper)
            )
            finish = len(ordinals)
        starts.append(start)
        ends.append(finish)
        values[shape].append(
            f"({index},($2::text[])[{i}],($3::text[])[{i}],"
            f"($4::text[])[{i}],($5::bigint[])[{i}],($6::bigint[])[{i}])"
        )
    predicates = {
        "range": "r.ordinal>=f.start AND r.ordinal<f.finish",
        "ordinals": "r.ordinal=ANY(($7::bigint[])[f.start:f.finish])",
    }
    queries = [
        "SELECT f.snapshot_index,r.kind,r.ordinal,r.payload FROM (VALUES "
        + ",".join(rows)
        + ") AS f(snapshot_index,session_id,run_id,kind,start,finish) "
        "JOIN rag_attribution_records r ON r.user_id=$1 "
        "AND r.session_id=f.session_id AND r.run_id=f.run_id AND r.kind=f.kind AND "
        + predicates[shape]
        for shape, rows in values.items()
        if rows
    ]
    args = (user_id, sessions, runs, kinds, starts, ends)
    if values["ordinals"]:
        args += (ordinals,)
    return " UNION ALL ".join(queries), args


def _replay_records_query(frontiers, *, user_id, lookups):
    """Use batched semi-joins: each requested record is returned at most once."""
    args = [user_id]
    branches = []
    expressions = {
        "aliases": "r.payload->>'alias'",
        "results": "r.payload#>>'{metadata,vql_result,presentation_id}'",
    }
    for index, (frontier, lookup) in enumerate(zip(frontiers, lookups, strict=True)):
        args.extend((frontier["session_id"], frontier["run_id"]))
        session_arg, run_arg = len(args) - 1, len(args)
        for kind, fields in lookup.items():
            predicates = []
            for field, expression in expressions.items():
                if keys := fields.get(field):
                    args.append(list(keys))
                    predicates.append(
                        f"{expression} IN (SELECT unnest(${len(args)}::text[]))"
                    )
            if coordinates := [
                (path, run, call)
                for run, calls in fields.get("locators", {}).items()
                for call, paths in calls.items()
                for path in paths
            ]:
                args.extend(list(column) for column in zip(*coordinates, strict=True))
                predicates.append(
                    "(r.payload->>'locator', r.payload->>'origin_run_id', "
                    "r.payload->>'origin_call_id') IN (SELECT * FROM "
                    f"unnest(${len(args) - 2}::text[], ${len(args) - 1}::text[], "
                    f"${len(args)}::text[]))"
                )
            if predicates:
                branches.append(
                    f"SELECT {index} AS snapshot_index, r.kind, r.ordinal, r.payload "
                    "FROM rag_attribution_records r "
                    f"WHERE r.user_id=$1 AND r.session_id=${session_arg} "
                    f"AND r.run_id=${run_arg} AND r.kind='{kind}' "
                    f"AND r.ordinal < {int(frontier['counts'][kind])} "
                    "AND (" + " OR ".join(predicates) + ")"
                )
    if not branches:
        return None, ()
    return " UNION ALL ".join(branches), tuple(args)


def _replay_closure_query(frontiers, seeds, *, user_id, queries=None):
    args = [user_id]
    requests = []
    # Keep each membership subquery independent so PostgreSQL can hash it once.
    # Carry only frontier coordinates through recursive work, not seed arrays.
    seed_queries = []
    for index, (frontier, identities) in enumerate(zip(frontiers, seeds, strict=True)):
        args.extend(
            (
                frontier["session_id"],
                frontier["run_id"],
                json.dumps(frontier["counts"]),
                [_record_key("evidence", identity) for identity in identities],
            )
        )
        n = len(args)
        requests.append(f"({index},${n - 3}::text,${n - 2}::text,${n - 1}::jsonb)")
        predicate = f"r.record_key IN (SELECT unnest(${n}::text[]))"
        query = queries[index] if queries else ""
        if query:
            args.append(query)
            predicate += (
                f" OR strpos(${len(args)}::text,substring(r.record_key FROM 10))>0"
            )
        seed_queries.append(
            f"""SELECT {index} AS i,r.kind,r.ordinal,r.dependencies
            FROM rag_attribution_record_index r
            WHERE r.user_id=$1 AND r.session_id=${n - 3} AND r.run_id=${n - 2}
              AND r.kind='evidence'
              AND r.ordinal<(${n - 1}::jsonb->>'evidence')::bigint
              AND ({predicate})"""
        )
    return (
        """WITH RECURSIVE frontier(i,session_id,run_id,counts) AS (
        VALUES """
        + ",".join(requests)
        + "), seed AS MATERIALIZED ("
        + " UNION ALL ".join(seed_queries)
        + """
    ), evidence_ordinals AS (
        SELECT i,ordinal FROM seed
        UNION
        SELECT s.i,split_part(address,':',2)::bigint
        FROM seed s JOIN frontier f ON f.i=s.i
        CROSS JOIN LATERAL unnest(s.dependencies) address
        WHERE split_part(address,':',1)='evidence'
          AND split_part(address,':',2)::bigint<(f.counts->>'evidence')::bigint
    ), coverage AS MATERIALIZED (
        SELECT f.i,coalesce(e.n,0)=(f.counts->>'evidence')::bigint AS complete
        FROM frontier f LEFT JOIN (
            SELECT i,count(*) AS n FROM evidence_ordinals GROUP BY i
        ) e ON e.i=f.i
    ), needed(i,kind,ordinal) AS (
        -- Seed dependencies are already loaded; recurse from their children.
        SELECT s.i,split_part(child.address,':',1),
               split_part(child.address,':',2)::bigint
        FROM seed s JOIN coverage c ON c.i=s.i JOIN frontier f ON f.i=s.i
        CROSS JOIN LATERAL unnest(s.dependencies) child(address)
        WHERE NOT c.complete AND split_part(child.address,':',2)::bigint<
              (f.counts->>split_part(child.address,':',1))::bigint
        UNION
        SELECT p.i,split_part(child.address,':',1),
               split_part(child.address,':',2)::bigint
        FROM needed p JOIN frontier f ON f.i=p.i
        CROSS JOIN LATERAL unnest((
            SELECT r.dependencies FROM rag_attribution_record_index r
            WHERE r.user_id=$1 AND r.session_id=f.session_id AND r.run_id=f.run_id
              AND r.kind=p.kind AND r.ordinal=p.ordinal
        )) child(address)
        WHERE p.kind IN ('evidence','evidence_spans','formulas')
          AND split_part(child.address,':',2)::bigint<
              (f.counts->>split_part(child.address,':',1))::bigint
    )
    SELECT i AS snapshot_index,kind,lower(span) AS start,upper(span) AS finish
    FROM (
        SELECT i,kind,range_agg(int8range(ordinal,ordinal+1)) AS spans
        FROM (
            SELECT i,kind,ordinal FROM needed
            UNION ALL
            SELECT s.i,s.kind,s.ordinal FROM seed s JOIN coverage c ON c.i=s.i
            WHERE NOT c.complete
        ) included GROUP BY i,kind
    ) grouped
    CROSS JOIN LATERAL unnest(grouped.spans) span
    UNION ALL
    SELECT f.i,key,0,value::bigint FROM frontier f JOIN coverage c ON c.i=f.i
    CROSS JOIN LATERAL jsonb_each_text(f.counts) WHERE c.complete
    """,
        tuple(args),
    )


async def _load_reference_seeds(conn, frontiers, *, user_id, selection, decode):
    """Resolve handles/native coordinates once for replay and UI reads."""
    from vestry.attribution.contracts import EvidenceHandle
    from vestry.attribution.references import (
        AttributionReplayView,
        ModelEvidenceReferenceIndex,
        model_reference_ordinal,
    )

    initial = [{kind: {} for kind in RECORD_KINDS} for _ in frontiers]
    seeds = [set(selection.requests[f["run_id"]].evidence_ids) for f in frontiers]
    for index, frontier in enumerate(frontiers):
        wanted = selection.requests[frontier["run_id"]]
        refs = wanted.references | wanted.query_references
        aliases = wanted.aliases | {
            EvidenceHandle.alias_for_ordinal(ordinal)
            for ref in refs
            if (ordinal := model_reference_ordinal(ref)) is not None
        }
        initial[index]["handles"] = {"aliases": aliases}
        initial[index]["evidence"] = {
            "results": {
                ref.partition("#")[0].removeprefix("vql://results/")
                for ref in refs
                if ref.startswith("vql://results/")
            },
        }
    query, args = _replay_records_query(frontiers, user_id=user_id, lookups=initial)
    initial_rows = await conn.fetch(query, *args) if query else []
    records = [{kind: {} for kind in RECORD_KINDS} for _ in frontiers]
    cached = {}

    def remember(rows):
        for row in rows:
            key = row["snapshot_index"], row["kind"], row["ordinal"]
            cached[key] = row
            records[key[0]][key[1]][key[2]] = decode(row)

    def view(index):
        return AttributionReplayView(
            run_id=frontiers[index]["run_id"],
            session_id=frontiers[index]["session_id"],
            **{
                kind: tuple(record for _, record in sorted(values.items()))
                for kind, values in records[index].items()
            },
        )

    remember(initial_rows)
    locators = [{kind: {} for kind in RECORD_KINDS} for _ in frontiers]
    for index, frontier in enumerate(frontiers):
        wanted = selection.requests[frontier["run_id"]]
        snapshot = view(index)
        references = ModelEvidenceReferenceIndex.from_snapshot(snapshot)
        seeds[index].update(handle.evidence_id for handle in snapshot.handles)
        for ref in wanted.references | wanted.query_references:
            if item := references.evidence_for_reference(ref):
                seeds[index].add(item.evidence_id)
            elif target := references.target_for_reference(ref):
                identity, (run, call, path) = target
                if identity is not None:
                    seeds[index].add(identity)
                else:
                    locators[index]["evidence"].setdefault("locators", {}).setdefault(
                        run, {}
                    ).setdefault(call, {})[path] = True
    if any(fields for lookup in locators for fields in lookup.values()):
        query, args = _replay_records_query(
            frontiers, user_id=user_id, lookups=locators
        )
        rows = await conn.fetch(query, *args)
        remember(rows)
        for row in rows:
            seeds[row["snapshot_index"]].add(decode(row).evidence_id)
    return records, cached, seeds


async def _load_replay_rows(conn, frontiers, *, user_id, selection, decode):
    records, cached, seeds = await _load_reference_seeds(
        conn,
        frontiers,
        user_id=user_id,
        selection=selection,
        decode=decode,
    )
    query, args = _replay_closure_query(
        frontiers,
        seeds,
        user_id=user_id,
        queries=[selection.requests[f["run_id"]].current_query for f in frontiers],
    )
    requested = await conn.fetch(query, *args)
    requested.sort(key=lambda r: (r["snapshot_index"], r["kind"], r["start"]))
    ranges, rows = [], []
    counts = [dict.fromkeys(RECORD_KINDS, 0) for _ in frontiers]

    def append_range(index, kind, start, finish):
        if start == finish:
            return
        ranges.append((index, kind, start, finish))

    cached_ordinals = [
        {kind: sorted(items) for kind, items in values.items()} for values in records
    ]
    for item in requested:
        index, kind, start, finish = (
            item["snapshot_index"],
            item["kind"],
            item["start"],
            item["finish"],
        )
        counts[index][kind] += finish - start
        ordinals = cached_ordinals[index][kind]
        for ordinal in ordinals[
            bisect_left(ordinals, start) : bisect_left(ordinals, finish)
        ]:
            append_range(index, kind, start, ordinal)
            rows.append(cached[index, kind, ordinal])
            start = ordinal + 1
        append_range(index, kind, start, finish)
    if ranges:
        query, args = _record_ranges_query(frontiers, user_id=user_id, ranges=ranges)
        rows.extend(await conn.fetch(query, *args))
    return rows, counts, [tuple(values["evidence"].values()) for values in records]


async def load_snapshots(conn, frontiers, *, user_id, select_evidence=None):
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
            snapshot = read_persisted_run_snapshot(frontier)
            if select_evidence is not None:
                from vestry.attribution.dependencies import replay_record_ordinals

                selected = replay_record_ordinals(snapshot, select_evidence(snapshot))
                snapshot = AttributionRunSnapshot.from_records(
                    run_id=snapshot.run_id,
                    session_id=snapshot.session_id,
                    **{
                        kind: tuple(getattr(snapshot, kind)[i] for i in ordinals)
                        for kind, ordinals in selected.items()
                    },
                )
            snapshots[position] = snapshot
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
    decoded = {}

    def decode(row):
        key = (row["kind"], row["payload"])
        if key not in decoded:
            try:
                decoded[key] = models[row["kind"]].validate_json(row["payload"])
            except Exception as exc:
                frontier = indexed[row["snapshot_index"]]
                annotate_failure(
                    exc,
                    operation="attribution.record.decode",
                    identity={
                        "table": "rag_attribution_records",
                        "user_id": user_id,
                        "session_id": frontier["session_id"],
                        "run_id": frontier["run_id"],
                        "schema_version": frontier.get("schema_version"),
                        "record_kind": row["kind"],
                        "record_ordinal": row["ordinal"],
                    },
                    inputs={
                        "mode": "full",
                        "kind": row["kind"],
                        "payload_json": row["payload"],
                    },
                )
                raise
        return decoded[key]

    selections = None
    if select_evidence is not None:
        await _ensure_record_index(conn, indexed, user_id=user_id)
        rows, selections, reference_roots = await _load_replay_rows(
            conn, indexed, user_id=user_id, selection=select_evidence, decode=decode
        )
    else:
        query, args = _frontier_records_query(indexed, user_id=user_id)
        rows = await conn.fetch(query, *args)
    # Sort record references in memory rather than spilling full JSON payloads
    # to PostgreSQL temporary files. Each frontier keeps its persisted order.
    rows.sort(key=lambda row: (row["snapshot_index"], row["kind"], row["ordinal"]))
    for row in rows:
        records[row["snapshot_index"]][row["kind"]].append(decode(row))
    for index, (position, frontier, values) in enumerate(
        zip(positions, indexed, records, strict=True)
    ):
        expected = frontier["counts"] if selections is None else selections[index]
        try:
            if {kind: len(items) for kind, items in values.items()} != expected:
                raise ValueError("Attribution frontier has missing records")
            snapshots[position] = AttributionRunSnapshot.from_records(
                run_id=frontier["run_id"],
                session_id=frontier["session_id"],
                **{kind: tuple(items) for kind, items in values.items()},
            )
            if select_evidence is not None:
                from vestry.attribution.references import AttributionReplayView

                snapshot = snapshots[position]
                ids = {item.evidence_id for item in snapshot.evidence}
                select_evidence(
                    AttributionReplayView(
                        run_id=snapshot.run_id,
                        session_id=snapshot.session_id,
                        **{
                            kind: getattr(snapshot, kind)
                            for kind in RECORD_KINDS
                            if kind != "evidence"
                        },
                        evidence=snapshot.evidence
                        + tuple(
                            root
                            for root in reference_roots[index]
                            if root.evidence_id not in ids
                        ),
                    )
                )
        except Exception as exc:
            annotate_failure(
                exc,
                operation="attribution.frontier.load",
                identity={
                    "user_id": user_id,
                    "session_id": frontier["session_id"],
                    "run_id": frontier["run_id"],
                    "schema_version": frontier.get("schema_version"),
                },
                inputs={
                    "frontier": {**frontier, "counts": expected},
                    "stored_frontier": frontier,
                    "rows": [
                        {**row, "snapshot_index": 0}
                        for row in rows
                        if row["snapshot_index"] == index
                    ],
                },
            )
            raise
    return tuple(snapshots)


async def read_presentation_evidence(conn, frontier, *, user_id, references):
    """Read selected values, not their potentially unbounded verification closure."""
    from vestry.attribution.contracts import EvidenceHandle, EvidenceItem
    from vestry.attribution.references import (
        ModelEvidenceReferenceIndex,
        ReplayEvidenceRequest,
        ReplayEvidenceSelection,
    )
    from vestry.attribution.tool_evidence import MaterializedToolEvidence

    selection = ReplayEvidenceSelection(
        requests={
            frontier["run_id"]: ReplayEvidenceRequest(
                references=frozenset(references),
                aliases=frozenset(),
                evidence_ids=frozenset(),
            )
        },
        select=lambda _snapshot: (),
    )
    models = {"evidence": EvidenceItem, "handles": EvidenceHandle}

    def decode(row):
        return models[row["kind"]].model_validate_json(row["payload"])

    await _ensure_record_index(conn, (frontier,), user_id=user_id)
    records, _, seeds = await _load_reference_seeds(
        conn,
        (frontier,),
        user_id=user_id,
        selection=selection,
        decode=decode,
    )
    rows = await conn.fetch(
        "SELECT r.kind,r.ordinal,r.payload FROM rag_attribution_record_index i "
        "JOIN rag_attribution_records r USING(user_id,session_id,run_id,kind,ordinal) "
        "WHERE i.user_id=$1 AND i.session_id=$2 AND i.run_id=$3 "
        "AND i.record_key=ANY($4::text[]) "
        "AND i.ordinal<($5::jsonb->>i.kind)::bigint",
        user_id,
        frontier["session_id"],
        frontier["run_id"],
        [
            kind + ":" + identity
            for identity in seeds[0]
            for kind in ("evidence", "handles")
        ],
        json.dumps(frontier["counts"]),
    )
    for row in rows:
        records[0][row["kind"]][row["ordinal"]] = decode(row)
    index = ModelEvidenceReferenceIndex.from_records(
        records[0]["evidence"].values(),
        records[0]["handles"].values(),
    )
    selected = {}
    for reference in references:
        item = index.evidence_for_reference(reference)
        handle = index.handle_for_reference(reference)
        if item is not None and handle is not None:
            # Source manifests, input operands and field schemas remain private
            # proof data. The UI receives only the selected value's presentation.
            item = item.model_copy(
                update={
                    "metadata": {
                        key: value
                        for key, value in item.metadata.items()
                        if key
                        not in {
                            "scope_payload",
                            "field_origins",
                            "vql_result",
                            "member_keys",
                            "state_input_locators",
                        }
                    }
                }
            )
            selected[reference] = MaterializedToolEvidence(
                model_ref=handle.model_reference,
                locator=item.locator,
                handle=handle,
                item=item,
            )
    return selected
