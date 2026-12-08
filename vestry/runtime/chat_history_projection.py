"""Versioned cold-history index over immutable canonical protocol records.

A checkpoint ends at the first terminal record. Later events stay verbatim:
compaction is not associative, so a compact prefix must never be compacted
again together with a raw tail. Payloads remain owned by chat_protocol_records.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Sequence
from dataclasses import replace
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from vestry.runtime.chat_turn_control import ChatProtocolRecord

HISTORY_PROJECTOR_VERSION = 3
# Version 2 predates durable public-summary deltas. Its retained terminal
# records can be hydrated from native receipts without rebuilding the index.
READABLE_HISTORY_VERSIONS = (2, HISTORY_PROJECTOR_VERSION)


async def resolve_archived_answer_drafts(memory, user_id, thread_id, records):
    """Resolve legacy provisional prose against the recorded submission or revision."""
    candidates = {}
    for record in records:
        item = record.payload.get("item") or {}
        if item.get("phase") != "commentary":
            continue
        if record.record_kind == "item_completed" and item.get("type") == "agentMessage":
            candidates[record.sequence] = item.get("id")
        elif record.record_kind == "context_marker" and item.get("role") == "assistant":
            candidates[record.sequence] = item.get("item_id")
    if not candidates:
        return records

    # The original unphased start distinguishes inferred commentary from genuine
    # explicitly phased progress. Follow the terminal submission or its rejected
    # preview into the verified revision, using thread-owned receipts even in forks.
    async with memory._connection() as conn:
        pairs = await conn.fetch(
            """WITH wanted AS (
                   SELECT r.turn_id, w.seq, w.id FROM unnest($3::bigint[], $4::text[]) w(seq,id)
                   JOIN chat_visible_records r ON r.user_id=$1 AND r.thread_id=$2 AND r.sequence=w.seq
               ), receipts AS MATERIALIZED (
                   SELECT r.turn_id,r.sequence,r.source_sequence,r.record_kind,r.payload,
                          r.payload->'item' AS item
                   FROM chat_visible_records r WHERE r.user_id=$1 AND r.thread_id=$2
                     AND r.turn_id IN (SELECT turn_id FROM wanted)
                     AND ((r.record_kind='context_marker' AND r.payload->>'markerKind'='response_item')
                       OR (r.record_kind IN ('item_started','item_completed') AND r.payload#>>'{item,type}' IN ('reasoning','agentMessage'))
                       OR (r.record_kind='sidecar' AND r.payload->>'method'='vestry/answer/document'))
               ), messages AS (
                   SELECT * FROM receipts WHERE record_kind='context_marker'
                     AND payload->>'markerKind'='response_item'
                     AND item->>'type'='message' AND item->>'role'='assistant'
               )
               SELECT w.seq, draft.item->>'content' AS draft,
                      final.item#>>'{provider_item,content,0,text}' AS submission,
                      final.item->>'response_id' <> draft.item->>'response_id' AS revised
               FROM wanted w JOIN messages draft ON draft.turn_id=w.turn_id AND draft.item->>'item_id'=w.id
               JOIN messages final ON final.turn_id=w.turn_id AND final.item->>'phase'='final_answer'
               JOIN receipts start ON start.turn_id=w.turn_id AND start.record_kind='item_started'
                   AND start.item->>'id'=w.id AND start.item#>'{phase}'='null'::jsonb
               WHERE draft.item->>'phase'='commentary'
                 AND EXISTS (SELECT 1 FROM receipts answer WHERE answer.turn_id=w.turn_id
                      AND answer.payload->>'method'='vestry/answer/document'
                      AND answer.payload#>>'{params,final_response_identity,item_id}'=final.item->>'item_id'
                      AND answer.payload#>>'{params,final_response_identity,response_id}'=final.item->>'response_id')
                 AND (draft.item->>'response_id'=final.item->>'response_id' OR (
                    (final.item->>'provider_turn')::int > (draft.item->>'provider_turn')::int
                    AND NOT EXISTS (SELECT 1 FROM receipts work WHERE work.turn_id=w.turn_id
                        AND work.record_kind='context_marker' AND work.item->>'type' IN
                            ('function_call','custom_tool_call','web_search_call')
                        AND (work.item->>'provider_turn')::int BETWEEN (draft.item->>'provider_turn')::int
                            AND (final.item->>'provider_turn')::int)
                    AND EXISTS (
                       SELECT 1 FROM receipts window_end
                       JOIN chat_run_events ev ON ev.global_seq=window_end.source_sequence
                           AND ev.user_id=$1 AND ev.run_id=w.turn_id
                       JOIN receipts sibling ON sibling.turn_id=w.turn_id AND sibling.record_kind='item_started'
                           AND sibling.item->>'type'='agentMessage'
                           AND sibling.sequence BETWEEN start.sequence+1 AND window_end.sequence
                       JOIN receipts rejected ON rejected.turn_id=w.turn_id AND rejected.record_kind='item_completed'
                           AND rejected.item->>'id'=sibling.item->>'id' AND rejected.item->>'phase'='final_answer'
                           AND rejected.item->>'status'='retracted'
                       WHERE window_end.turn_id=w.turn_id AND window_end.item->>'type'='reasoning'
                           AND ev.event->>'event'='reasoning_window_completed'
                           AND ev.event->>'provider_response_id'=draft.item->>'response_id'
                    )))""",
            user_id, thread_id, list(candidates), list(candidates.values()),
        )
    superseded = set()
    for row in pairs:
        if row["revised"]:
            superseded.add(row["seq"])
            continue
        submission = row["submission"]
        if not submission or not submission.lstrip().startswith("{"):
            continue
        try:
            envelope = json.loads(submission)
        except ValueError:
            continue
        if isinstance(envelope, dict) and envelope.get("markdown") == row["draft"] and row["draft"]:
            superseded.add(row["seq"])
    if not superseded:
        return records

    result = []
    for record in records:
        if record.sequence not in superseded:
            result.append(record)
        elif record.record_kind == "item_completed":
            item = {**record.payload["item"], "phase": None, "status": "retracted", "text": ""}
            result.append(replace(record, payload={**record.payload, "item": item}))
        # An archived draft never participates in the next model input.
    return tuple(result)


async def _restore_call_descriptions(memory, user_id, thread_id, records):
    from vestry.runtime.contracts import ToolActivityTitle

    candidates = {}
    for record in records:
        item = record.payload.get("item") or {}
        display = item.get("display") or {}
        if (
            record.record_kind in ("item_started", "item_completed")
            and item.get("type") == "dynamicToolCall"
            and item.get("tool") in ("analysis_exec", "vql_query", "vql_write")
            and item.get("callId")
            and not display.get("action_label")
            and not (
                display.get("state") == "running"
                and display.get("label_source") == "model"
                and display.get("label")
            )
        ):
            candidates[record.sequence] = (record.turn_id, item["callId"])
    if not candidates:
        return records
    async with memory._connection() as conn:
        rows = await conn.fetch(
            """SELECT r.turn_id, r.payload#>>'{item,call_id}' AS call_id,
                      r.payload#>>'{item,arguments}' AS arguments
                 FROM chat_visible_records r
                WHERE r.user_id=$1 AND r.thread_id=$2 AND r.turn_id=ANY($3::text[])
                  AND r.record_kind='context_marker' AND r.payload->>'markerKind'='response_item'
                  AND r.payload#>>'{item,type}'='function_call'
                  AND r.payload#>>'{item,call_id}'=ANY($4::text[])
                ORDER BY r.sequence""",
            user_id, thread_id, list({turn for turn, _ in candidates.values()}),
            list({call for _, call in candidates.values()}),
        )
    titles = {
        (row["turn_id"], row["call_id"]): title
        for row in rows
        if row["call_id"] and (title := ToolActivityTitle.from_wire(row["arguments"]))
    }
    restored = []
    for record in records:
        key = candidates.get(record.sequence)
        if key:
            item = record.payload["item"]
            title = titles.get(key)
            if title:
                display = {**(item.get("display") or {}), "action_label": title}
                record = replace(record, payload={**record.payload, "item": {**item, "display": display}})
        restored.append(record)
    return tuple(restored)


async def hydrate_visible_history(memory, user_id, thread_id, records):
    records = await resolve_archived_answer_drafts(memory, user_id, thread_id, records)
    records = await _restore_call_descriptions(memory, user_id, thread_id, records)
    return await hydrate_legacy_reasoning_summaries(memory, user_id, thread_id, records)


async def hydrate_legacy_reasoning_summaries(
    memory: Any, user_id: str, thread_id: str, records: tuple[ChatProtocolRecord, ...]
) -> tuple[ChatProtocolRecord, ...]:
    """Restore only explicitly displayable native parts bound to an archived window."""
    sequences = [
        record.sequence
        for record in records
        if record.record_kind == "item_completed"
        and (item := record.payload.get("item", {})).get("type") == "reasoning"
        and not item.get("summaryRetracted")
        and not any(item.get("summary") or ())
    ]
    if not sequences:
        return records
    # The original terminal event owns the provider response ID and model turn.
    # The thread owns its native context markers, including frozen fork copies.
    # Never infer visibility from the legacy window's untyped text or content.
    async with memory._connection() as conn:
        rows = await conn.fetch(
            """WITH windows AS (
                 SELECT seal.sequence,seal.turn_id,
                        receipt.event->>'provider_response_id' AS response_id,
                        receipt.event->'provider_turn' AS provider_turn
                 FROM unnest($3::bigint[]) AS wanted(sequence)
                 JOIN chat_visible_records seal ON seal.user_id=$1 AND seal.thread_id=$2
                   AND seal.sequence=wanted.sequence
                   AND seal.record_kind='item_completed'
                 JOIN chat_run_events receipt ON receipt.global_seq=seal.source_sequence
                   AND receipt.user_id=seal.user_id AND receipt.run_id=seal.turn_id
                   AND receipt.item_kind='emitted_event'
                 WHERE seal.payload#>>'{item,type}'='reasoning'
                   AND receipt.event->>'event'='reasoning_window_completed'
                   AND receipt.event->>'window_id'=seal.payload#>>'{item,id}'
                   AND receipt.event->>'status'='completed'
                   AND receipt.event->>'finish_reason' IS DISTINCT FROM 'content_filter'
                   AND NOT receipt.event ? 'summary_parts'
                   AND jsonb_typeof(receipt.event->'provider_turn')='number'
                   AND NULLIF(receipt.event->>'provider_response_id','') IS NOT NULL
               ), native_items AS (
                 SELECT windows.sequence,marker.payload->'item' AS item
                 FROM windows
                 JOIN chat_visible_records marker
                   ON marker.user_id=$1 AND marker.thread_id=$2
                   AND marker.turn_id=windows.turn_id
                   AND marker.record_kind='context_marker'
                   AND marker.payload->>'markerKind'='response_item'
                   AND marker.payload#>>'{item,run_id}'=windows.turn_id
                   AND marker.payload#>>'{item,response_id}'=windows.response_id
                   AND marker.payload#>'{item,provider_turn}'=windows.provider_turn
                 WHERE marker.payload#>>'{item,type}'='reasoning'
                   AND marker.payload#>>'{item,provider_item,type}'='reasoning'
                   AND NULLIF(marker.payload#>>'{item,item_id}','')
                         =marker.payload#>>'{item,provider_item,id}'
                   AND jsonb_typeof(marker.payload#>'{item,output_index}')='number'
               ), allowed AS (
                 SELECT sequence,item->'output_index' AS position,
                   item->>'native_provider' AS provider,
                   CASE WHEN item->>'native_provider' IN ('openai','chatgpt')
                         AND COALESCE(item#>>'{provider_item,status}','completed')
                               ='completed'
                        THEN item#>'{provider_item,summary}'
                        WHEN item->>'native_provider'='deepseek'
                         AND item#>>'{provider_item,status}'='completed'
                        THEN item#>'{provider_item,content}' END AS parts
                 FROM native_items
               )
               SELECT sequence,
                      array_agg(part->>'text' ORDER BY position,ordinal) AS summary
               FROM allowed CROSS JOIN LATERAL jsonb_array_elements(
                 CASE WHEN jsonb_typeof(parts)='array' THEN parts ELSE '[]'::jsonb END
               ) WITH ORDINALITY AS entry(part,ordinal)
               WHERE part->>'type'=CASE WHEN provider='deepseek'
                                        THEN 'reasoning_text' ELSE 'summary_text' END
                 AND jsonb_typeof(part->'text')='string'
               GROUP BY sequence
               HAVING count(DISTINCT provider)=1
                 AND count(*)=count(DISTINCT (position,ordinal))""",
            user_id,
            thread_id,
            sequences,
        )
    summaries = {row["sequence"]: row["summary"] for row in rows}
    return tuple(
        replace(
            record,
            payload={
                **record.payload,
                "item": {
                    **record.payload["item"],
                    "summary": summaries[record.sequence],
                },
            },
        )
        if record.sequence in summaries
        else record
        for record in records
    )


def compact_terminal_prefix(
    records: Sequence[ChatProtocolRecord],
) -> tuple[ChatProtocolRecord, ...]:
    from vestry.runtime.chat_protocol import compact_protocol_records

    terminal = next(
        (
            i
            for i, record in enumerate(records)
            if record.record_kind == "turn_completed"
        ),
        None,
    )
    if terminal is None:
        return tuple(records)
    return compact_protocol_records(records[: terminal + 1]) + tuple(
        records[terminal + 1 :]
    )


async def materialize_turn_history(
    conn: Any, user_id: str, thread_id: str, turn_id: str, through: int | None = None
) -> None:
    """Index one immutable terminal prefix; concurrent builders converge.

    The source boundary is the first terminal sequence, not MAX(sequence).
    Appends cannot change it, including appends racing a legacy backfill.
    The caller owns the transaction (append or a short lazy-backfill write).
    """
    from vestry.runtime.chat_turn_control import _protocol_record_from_row

    if await conn.fetchval(
        """SELECT EXISTS (SELECT 1 FROM chat_turn_history
           WHERE user_id=$1 AND thread_id=$2 AND turn_id=$3
             AND projector_version=ANY($4::integer[]))""",
        user_id,
        thread_id,
        turn_id,
        READABLE_HISTORY_VERSIONS,
    ):
        return
    terminal = await conn.fetchval(
        """SELECT MIN(sequence) FROM chat_protocol_records
           WHERE user_id=$1 AND thread_id=$2 AND turn_id=$3
             AND record_kind='turn_completed'
             AND ($4::bigint IS NULL OR sequence <= $4)""",
        user_id,
        thread_id,
        turn_id,
        through,
    )
    if terminal is None:
        return
    rows = await conn.fetch(
        """SELECT * FROM chat_protocol_records
           WHERE user_id=$1 AND thread_id=$2 AND turn_id=$3 AND sequence <= $4
             AND NOT context_only ORDER BY sequence""",
        user_id,
        thread_id,
        turn_id,
        terminal,
    )

    # JSON decoding and replay compaction do not occupy the async event loop.
    def retained_sequences() -> list[int]:
        from vestry.runtime.chat_protocol import compact_protocol_records

        return [
            record.sequence
            for record in compact_protocol_records(
                tuple(_protocol_record_from_row(row) for row in rows)
            )
        ]

    sequences = await asyncio.to_thread(retained_sequences)
    await conn.execute(
        """INSERT INTO chat_turn_history
           (user_id,thread_id,turn_id,projector_version,through_sequence,replay_sequences)
           VALUES ($1,$2,$3,$4,$5,$6)
           ON CONFLICT (user_id,thread_id,turn_id) DO UPDATE SET
             projector_version=EXCLUDED.projector_version,
             through_sequence=EXCLUDED.through_sequence,
             replay_sequences=EXCLUDED.replay_sequences
           WHERE chat_turn_history.projector_version < EXCLUDED.projector_version""",
        user_id,
        thread_id,
        turn_id,
        HISTORY_PROJECTOR_VERSION,
        terminal,
        sequences,
    )


async def replay_snapshot(
    memory: Any,
    user_id: str,
    thread_id: str,
    *,
    limit: int | None = None,
    before_sequence: int | None = None,
):
    """Read the publication boundary and its lifecycle in one SQL snapshot.

    Canonical records determine lifecycle. A fork copies those records but
    owns only the runs with a local event journal. An inherited start can
    never receive a terminal publication from its parent after the fork.
    """
    from vestry.runtime.chat_turn_control import ChatReplaySnapshot

    async with memory._connection() as conn:
        row = await conn.fetchrow(
            """WITH revision AS (
                 SELECT COALESCE(MAX(reverted_at_sequence),0) AS last_revert_sequence
                 FROM chat_turns WHERE user_id=$1 AND session_id=$2
                   AND reverted_at_sequence IS NOT NULL
               ), boundary AS (
                 SELECT GREATEST(last_revert_sequence, (SELECT COALESCE(MAX(sequence),0)
                   FROM chat_protocol_records WHERE user_id=$1 AND thread_id=$2))
                   AS through_sequence,
                   last_revert_sequence FROM revision
               ), visible AS MATERIALIZED (
                 SELECT turn.turn_id, first_record.sequence AS first_sequence
                 FROM chat_visible_turns AS turn CROSS JOIN boundary
                 CROSS JOIN LATERAL (
                   SELECT sequence FROM chat_protocol_records AS record
                   WHERE record.user_id=$1 AND record.thread_id=$2
                     AND record.turn_id=turn.turn_id
                     AND record.sequence <= boundary.through_sequence
                   ORDER BY sequence LIMIT 1
                 ) AS first_record
                 WHERE turn.user_id=$1 AND turn.session_id=$2
                   AND ($4::bigint IS NULL OR turn.ordinal < (
                     SELECT cursor.ordinal FROM chat_visible_turns AS cursor
                     JOIN chat_protocol_records AS record
                       ON record.user_id=cursor.user_id
                      AND record.thread_id=cursor.session_id
                      AND record.turn_id=cursor.turn_id
                     WHERE record.user_id=$1 AND record.thread_id=$2
                       AND record.sequence=$4
                   ))
                 ORDER BY turn.ordinal DESC
                 LIMIT ($3::integer + 1)
               ), selected AS (
                 SELECT * FROM visible ORDER BY first_sequence DESC LIMIT $3
               ), tip AS (
                 SELECT turn_id FROM selected ORDER BY first_sequence DESC LIMIT 1
               )
               SELECT boundary.through_sequence, boundary.last_revert_sequence,
                 ARRAY(SELECT turn_id FROM selected ORDER BY first_sequence)
                   AS visible_turn_ids,
                 ($3::integer IS NOT NULL AND (SELECT count(*) FROM visible) > $3)
                   AS has_more,
                 (SELECT MIN(first_sequence) FROM selected) AS before_sequence,
                 (SELECT tip.turn_id FROM tip WHERE COALESCE((
                   SELECT record_kind FROM chat_protocol_records AS record
                   WHERE record.user_id=$1 AND record.thread_id=$2
                     AND record.turn_id=tip.turn_id
                     AND record.sequence <= boundary.through_sequence
                     AND record.record_kind IN ('turn_started', 'turn_completed')
                   ORDER BY sequence DESC LIMIT 1
                 ), '') != 'turn_completed'
                   AND (NOT EXISTS (
                     SELECT 1 FROM chat_thread_forks WHERE user_id=$1 AND thread_id=$2
                   ) OR EXISTS (
                     SELECT 1 FROM chat_run_events
                     WHERE user_id=$1 AND session_id=$2 AND run_id=tip.turn_id
                   ))) AS active_turn_id
               FROM boundary""",
            user_id,
            thread_id,
            limit,
            before_sequence,
        )
    return ChatReplaySnapshot(
        through_sequence=row["through_sequence"],
        last_revert_sequence=row["last_revert_sequence"],
        visible_turn_ids=tuple(row["visible_turn_ids"]),
        active_turn_id=row["active_turn_id"],
        before_sequence=row["before_sequence"] if row["has_more"] else None,
        has_more=row["has_more"],
    )


async def history_record_pages(
    memory: Any,
    user_id: str,
    thread_id: str,
    *,
    after_sequence: int = 0,
    page_size: int = 256,
    through_sequence: int | None = None,
    turn_ids: Sequence[str] | None = None,
):
    """Bound payload reads to a stable high-water mark and compact sequence index."""
    from vestry.runtime.chat_turn_control import decode_protocol_records

    if turn_ids is not None and not turn_ids:
        return
    async with memory._connection() as conn:
        through = through_sequence
        if through is None:
            through = await conn.fetchval(
                """SELECT COALESCE(MAX(sequence),0) FROM chat_visible_records
                   WHERE user_id=$1 AND thread_id=$2""",
                user_id,
                thread_id,
            )
        if not after_sequence:
            missing = await conn.fetch(
                """WITH missing_indexes AS MATERIALIZED (
                   SELECT turn.turn_id,turn.ordinal FROM chat_visible_turns AS turn
                   WHERE turn.user_id=$1 AND turn.session_id=$2"""
                + (" AND turn.turn_id=ANY($5::text[])" if turn_ids is not None else "")
                + """
                     AND NOT EXISTS (SELECT 1 FROM chat_turn_history AS history
                       WHERE history.user_id=turn.user_id
                         AND history.thread_id=turn.session_id
                         AND history.turn_id=turn.turn_id
                         AND history.projector_version=ANY($3::integer[]))
                   ) SELECT turn.turn_id FROM missing_indexes AS turn
                   WHERE EXISTS (SELECT 1 FROM chat_protocol_records AS record
                       WHERE record.user_id=$1
                         AND record.thread_id=$2
                         AND record.turn_id=turn.turn_id
                         AND record.record_kind='turn_completed'
                         AND record.sequence <= $4)
                   ORDER BY turn.ordinal""",
                user_id,
                thread_id,
                READABLE_HISTORY_VERSIONS,
                through,
                *([list(turn_ids)] if turn_ids is not None else []),
            )
            for row in missing:
                await materialize_turn_history(
                    conn, user_id, thread_id, row["turn_id"], through
                )
    # Cold replay reads retained IDs plus per-turn range seeks after each compact
    # prefix. Joining raw records and filtering afterwards scans the token archive.
    # Reconnect has different semantics: every record after the cursor is needed.
    async with memory._connection() as conn:
        if after_sequence:
            sequences = await conn.fetch(
                """SELECT sequence FROM chat_visible_records
                   WHERE user_id=$1 AND thread_id=$2
                     AND sequence > $3 AND sequence <= $4 AND NOT context_only"""
                + (" AND turn_id=ANY($5::text[])" if turn_ids is not None else "")
                + " ORDER BY sequence",
                user_id,
                thread_id,
                after_sequence,
                through,
                *([list(turn_ids)] if turn_ids is not None else []),
            )
        else:
            sequences = await conn.fetch(
                """WITH selected_turns AS MATERIALIZED (
                     SELECT turn.turn_id, history.through_sequence,
                            history.replay_sequences
                     FROM chat_visible_turns AS turn
                     LEFT JOIN LATERAL (
                       SELECT through_sequence,replay_sequences FROM chat_turn_history
                       WHERE user_id=turn.user_id AND thread_id=turn.session_id
                         AND turn_id=turn.turn_id
                         AND projector_version=ANY($5::integer[])
                         AND through_sequence <= $4
                       LIMIT 1
                     ) AS history ON TRUE
                     WHERE turn.user_id=$1 AND turn.session_id=$2"""
                + (" AND turn.turn_id=ANY($6::text[])" if turn_ids is not None else "")
                + """
                   ), retained AS (
                     SELECT unnest(replay_sequences) AS sequence FROM selected_turns
                   )
                   SELECT sequence FROM retained WHERE sequence > $3 AND sequence <= $4
                   UNION ALL
                   SELECT tail.sequence FROM selected_turns AS turn
                   CROSS JOIN LATERAL (
                     SELECT record.sequence FROM chat_protocol_records AS record
                     WHERE record.user_id=$1 AND record.thread_id=$2
                       AND record.turn_id=turn.turn_id
                       AND record.sequence >
                           GREATEST($3,COALESCE(turn.through_sequence,0))
                       AND record.sequence <= $4 AND NOT record.context_only
                     ORDER BY record.sequence
                   ) AS tail
                   ORDER BY sequence""",
                user_id,
                thread_id,
                after_sequence,
                through,
                READABLE_HISTORY_VERSIONS,
                *([list(turn_ids)] if turn_ids is not None else []),
            )
    for offset in range(0, len(sequences), page_size):
        selected = [row["sequence"] for row in sequences[offset : offset + page_size]]
        async with memory._connection() as conn:
            # Each wanted sequence identifies at most one row by primary key.
            # Keep these as bounded probes, including under a generic plan.
            rows = await conn.fetch(
                """SELECT record.* FROM unnest($3::bigint[]) AS wanted(sequence)
                   CROSS JOIN LATERAL (
                     SELECT * FROM chat_visible_records
                     WHERE user_id=$1 AND thread_id=$2 AND sequence=wanted.sequence
                     LIMIT 1
                   ) AS record
                   ORDER BY record.sequence""",
                user_id,
                thread_id,
                selected,
            )
        if rows:
            yield await hydrate_visible_history(
                memory, user_id, thread_id, await decode_protocol_records(rows)
            )
