"""Versioned cold-history index over immutable canonical protocol records.

A checkpoint ends at the first terminal record. Later events stay verbatim:
compaction is not associative, so a compact prefix must never be compacted
again together with a raw tail. Payloads remain owned by chat_protocol_records.
"""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from vestry.runtime.chat_turn_control import ChatProtocolRecord

HISTORY_PROJECTOR_VERSION = 2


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
             AND projector_version=$4)""",
        user_id,
        thread_id,
        turn_id,
        HISTORY_PROJECTOR_VERSION,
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
                         AND history.projector_version=$3)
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
                HISTORY_PROJECTOR_VERSION,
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
                         AND turn_id=turn.turn_id AND projector_version=$5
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
                HISTORY_PROJECTOR_VERSION,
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
            yield await decode_protocol_records(rows)
