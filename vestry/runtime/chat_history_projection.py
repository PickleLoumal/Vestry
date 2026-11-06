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

    Only canonical records participate: even a repeatable-read snapshot of raw
    active_turn_id can be ahead of the asynchronously published terminal.
    """
    from vestry.runtime.chat_turn_control import ChatReplaySnapshot

    async with memory._connection() as conn:
        row = await conn.fetchrow(
            """WITH boundary AS (
                 SELECT COALESCE(MAX(sequence), 0) AS through_sequence
                 FROM chat_protocol_records WHERE user_id=$1 AND thread_id=$2
               ), visible AS MATERIALIZED (
                 SELECT turn.turn_id, first_record.sequence AS first_sequence
                 FROM chat_turns AS turn CROSS JOIN boundary
                 CROSS JOIN LATERAL (
                   SELECT sequence FROM chat_protocol_records AS record
                   WHERE record.user_id=$1 AND record.thread_id=$2
                     AND record.turn_id=turn.turn_id
                     AND record.sequence <= boundary.through_sequence
                   ORDER BY sequence LIMIT 1
                 ) AS first_record
                 WHERE turn.user_id=$1 AND turn.session_id=$2
                   AND ($4::bigint IS NULL OR turn.ordinal < (
                     SELECT cursor.ordinal FROM chat_turns AS cursor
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
               SELECT boundary.through_sequence,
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
                 ), '') != 'turn_completed') AS active_turn_id
               FROM boundary""",
            user_id,
            thread_id,
            limit,
            before_sequence,
        )
    return ChatReplaySnapshot(
        through_sequence=row["through_sequence"],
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
    from vestry.runtime.chat_turn_control import _protocol_record_from_row

    if turn_ids is not None and not turn_ids:
        return
    async with memory._connection() as conn:
        through = through_sequence
        if through is None:
            through = await conn.fetchval(
                """SELECT COALESCE(MAX(sequence),0) FROM chat_protocol_records
                   WHERE user_id=$1 AND thread_id=$2""",
                user_id,
                thread_id,
            )
        if not after_sequence:
            missing = await conn.fetch(
                """SELECT turn.turn_id FROM chat_turns AS turn
                   LEFT JOIN chat_turn_history AS history
                     ON history.user_id=turn.user_id
                     AND history.thread_id=turn.session_id
                     AND history.turn_id=turn.turn_id
                   WHERE turn.user_id=$1 AND turn.session_id=$2
                     AND ($5::text[] IS NULL OR turn.turn_id=ANY($5))
                     AND (history.turn_id IS NULL OR history.projector_version != $3)
                     AND EXISTS (SELECT 1 FROM chat_protocol_records AS record
                       WHERE record.user_id=turn.user_id
                         AND record.thread_id=turn.session_id
                         AND record.turn_id=turn.turn_id
                         AND record.record_kind='turn_completed'
                         AND record.sequence <= $4)
                   ORDER BY turn.ordinal""",
                user_id,
                thread_id,
                HISTORY_PROJECTOR_VERSION,
                through,
                list(turn_ids) if turn_ids is not None else None,
            )
            for row in missing:
                await materialize_turn_history(
                    conn, user_id, thread_id, row["turn_id"], through
                )
    # Read compact sequence metadata once. Payload paging must not rescan the
    # raw token archive for every page (which would become quadratic).
    async with memory._connection() as conn:
        sequences = await conn.fetch(
            """WITH retained AS (
                 SELECT unnest(history.replay_sequences) AS sequence
                 FROM chat_turn_history AS history
                 WHERE history.user_id=$1 AND history.thread_id=$2
                   AND ($7::text[] IS NULL OR history.turn_id=ANY($7))
                   AND history.projector_version=$5 AND history.through_sequence <= $4
                   AND $6::boolean = FALSE
               )
               SELECT sequence FROM retained WHERE sequence > $3 AND sequence <= $4
               UNION ALL
               SELECT record.sequence FROM chat_protocol_records AS record
               LEFT JOIN chat_turn_history AS history
                 ON history.user_id=record.user_id
                 AND history.thread_id=record.thread_id
                 AND history.turn_id=record.turn_id AND history.projector_version=$5
                 AND history.through_sequence <= $4 AND $6::boolean = FALSE
               WHERE record.user_id=$1 AND record.thread_id=$2
                 AND ($7::text[] IS NULL OR record.turn_id=ANY($7))
                 AND record.sequence > $3 AND record.sequence <= $4
                 AND NOT record.context_only
                 AND (history.turn_id IS NULL
                    OR record.sequence > history.through_sequence)
               ORDER BY sequence""",
            user_id,
            thread_id,
            after_sequence,
            through,
            HISTORY_PROJECTOR_VERSION,
            bool(after_sequence),
            list(turn_ids) if turn_ids is not None else None,
        )
    for offset in range(0, len(sequences), page_size):
        selected = [row["sequence"] for row in sequences[offset : offset + page_size]]
        async with memory._connection() as conn:
            rows = await conn.fetch(
                """SELECT * FROM chat_protocol_records
                   WHERE user_id=$1 AND thread_id=$2 AND sequence=ANY($3::bigint[])
                   ORDER BY sequence""",
                user_id,
                thread_id,
                selected,
            )
        if rows:
            yield await asyncio.to_thread(
                lambda rows=rows: tuple(_protocol_record_from_row(row) for row in rows)
            )
