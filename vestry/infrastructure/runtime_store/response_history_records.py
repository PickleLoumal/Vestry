"""Append-only response histories shared by intent and permission checkpoints.

The runtime owns immutable prefixes within a compaction window. A checkpoint
references exact ordered frontiers; canonical and provider-native items keep
separate contracts. The enclosing checkpoint transaction owns the append.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from typing import Any

from pydantic import BaseModel

from vestry.runtime.json_types import thaw_json_value

KINDS = ("canonical", "native", "initial")
EMPTY_HASH = "sha256:" + hashlib.sha256(b"").hexdigest()


async def create_response_history_records(conn: Any) -> None:
    await conn.execute("""
        CREATE TABLE IF NOT EXISTS rag_response_history_records (
            user_id TEXT NOT NULL,
            session_id TEXT NOT NULL,
            run_id TEXT NOT NULL,
            window_id TEXT NOT NULL,
            kind TEXT NOT NULL CHECK (kind IN ('canonical', 'native', 'initial')),
            ordinal BIGINT NOT NULL CHECK (ordinal >= 0),
            payload JSONB NOT NULL,
            chain_hash TEXT NOT NULL,
            PRIMARY KEY (user_id, session_id, run_id, window_id, kind, ordinal)
        )
    """)


def history_window(loop_state: object) -> str:
    if isinstance(loop_state, Mapping):
        window = loop_state.get("current_compaction_window_id")
    else:
        window = getattr(loop_state, "current_compaction_window_id", None)
    return window or "initial"


def payload_histories(payload: Mapping[str, Any]) -> dict[str, Sequence[Any]]:
    loop = payload.get("loop_state") or {}
    continuation = payload.get("continuation_state") or {}
    return {
        "canonical": loop.get("response_items", ()),
        "native": continuation.get("input", ()),
        "initial": loop.get("compaction_initial_input", ()),
    }


def without_histories(payload: Mapping[str, Any]) -> dict[str, Any]:
    result = dict(payload)
    if isinstance(loop := result.get("loop_state"), Mapping):
        result["loop_state"] = {
            key: value
            for key, value in loop.items()
            if key not in {"response_items", "compaction_initial_input"}
        }
    if isinstance(continuation := result.get("continuation_state"), Mapping):
        result["continuation_state"] = {
            key: value for key, value in continuation.items() if key != "input"
        }
    return result


def _item_payload(item: object) -> object:
    if isinstance(item, BaseModel):
        return item.model_dump(mode="json", exclude_none=True)
    return thaw_json_value(item)


def _encode(item: object) -> str:
    return json.dumps(item, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _chain(previous: str, serialized: str) -> str:
    return (
        "sha256:"
        + hashlib.sha256(
            bytes.fromhex(previous.removeprefix("sha256:")) + serialized.encode("utf-8")
        ).hexdigest()
    )


async def stage_response_history(
    conn: Any,
    *,
    user_id: str,
    session_id: str,
    run_id: str,
    window_id: str,
    histories: Mapping[str, Sequence[Any]],
) -> tuple[dict[str, Any], list[tuple[Any, ...]]]:
    """Compute stable references and only serialize an unpersisted suffix.

    A smaller requested frontier references the existing prefix. Neither the
    canonical nor native stream may rewrite an existing window; compaction
    installs a new window ID rather than overwriting prior checkpoint records.
    """
    counts = [len(histories[kind]) for kind in KINDS]
    tails = await conn.fetch(
        "SELECT k.kind, r.ordinal, r.chain_hash FROM "
        "unnest($5::text[], $6::bigint[]) k(kind, count) "
        "LEFT JOIN LATERAL (SELECT ordinal, chain_hash "
        "FROM rag_response_history_records WHERE user_id=$1 AND session_id=$2 "
        "AND run_id=$3 AND window_id=$4 AND kind=k.kind AND ordinal < k.count "
        "ORDER BY ordinal DESC LIMIT 1) r ON TRUE",
        user_id,
        session_id,
        run_id,
        window_id,
        list(KINDS),
        counts,
    )
    prefixes = {row["kind"]: row for row in tails}
    streams = {}
    records = []
    for kind in KINDS:
        tail = prefixes.get(kind)
        start = tail["ordinal"] + 1 if tail and tail["ordinal"] is not None else 0
        digest = tail["chain_hash"] if start else EMPTY_HASH
        items = histories[kind]
        for ordinal in range(start, len(items)):
            serialized = _encode(_item_payload(items[ordinal]))
            digest = _chain(digest, serialized)
            records.append(
                (
                    user_id,
                    session_id,
                    run_id,
                    window_id,
                    kind,
                    ordinal,
                    serialized,
                    digest,
                )
            )
        streams[kind] = {"count": len(items), "head_hash": digest}
    return {"storage_version": 1, "window_id": window_id, "streams": streams}, records


async def append_response_history(
    conn: Any, records: Sequence[tuple[Any, ...]]
) -> None:
    if records:
        # INSERT supports the cloud runtime's existing owner RLS; PostgreSQL
        # COPY FROM does not. Arrays contain only the newly appended suffix.
        await conn.execute(
            "INSERT INTO rag_response_history_records "
            "(user_id,session_id,run_id,window_id,kind,ordinal,payload,chain_hash) "
            "SELECT user_id,session_id,run_id,window_id,kind,ordinal,"
            "payload::jsonb,chain_hash "
            "FROM unnest($1::text[], $2::text[], $3::text[], $4::text[], "
            "$5::text[], $6::bigint[], $7::text[], $8::text[]) "
            "AS r(user_id,session_id,run_id,window_id,kind,ordinal,payload,chain_hash)",
            *[list(column) for column in zip(*records, strict=True)],
        )


async def load_response_history_streams(
    conn: Any,
    reference: Mapping[str, Any],
    *,
    user_id: str,
    session_id: str,
    run_id: str,
    kinds: Sequence[str] = KINDS,
) -> dict[str, list[Any]]:
    """Read and validate the requested streams through one history reader."""
    if reference.get("storage_version") != 1 or set(
        reference.get("streams", {})
    ) != set(KINDS):
        raise ValueError("Unsupported response history frontier")
    streams = reference["streams"]
    counts = [streams[kind]["count"] for kind in kinds]
    if any(type(count) is not int or count < 0 for count in counts):
        raise ValueError("Invalid response history count")
    rows = await conn.fetch(
        "SELECT r.kind, r.ordinal, r.payload, r.chain_hash FROM "
        "unnest($5::text[], $6::bigint[]) k(kind, count) "
        "JOIN rag_response_history_records r ON r.user_id=$1 AND r.session_id=$2 "
        "AND r.run_id=$3 AND r.window_id=$4 AND r.kind=k.kind AND r.ordinal < k.count "
        "ORDER BY r.kind, r.ordinal",
        user_id,
        session_id,
        run_id,
        reference["window_id"],
        list(kinds),
        counts,
    )
    items: dict[str, list[Any]] = {kind: [] for kind in kinds}
    digests = dict.fromkeys(kinds, EMPTY_HASH)
    for row in rows:
        kind = row["kind"]
        if row["ordinal"] != len(items[kind]):
            raise ValueError("Response history has missing records")
        item = (
            json.loads(row["payload"])
            if isinstance(row["payload"], str)
            else row["payload"]
        )
        digest = _chain(digests[kind], _encode(item))
        if digest != row["chain_hash"]:
            raise ValueError("Response history record hash is invalid")
        items[kind].append(item)
        digests[kind] = digest
    for kind in kinds:
        if (
            len(items[kind]) != streams[kind]["count"]
            or digests[kind] != streams[kind]["head_hash"]
        ):
            raise ValueError("Response history frontier hash or count is invalid")
    return items


async def hydrate_response_history(
    conn: Any,
    payload: Mapping[str, Any],
    *,
    user_id: str,
    session_id: str,
    run_id: str,
) -> dict[str, Any]:
    """Validate persisted frontiers before restoring the runtime wire contract."""
    reference = payload.get("response_history")
    # Admissions carry no response history. Inline live history is migrated at
    # initialization; it is not a second read/write representation.
    if reference is None:
        if payload.get("loop_state") is not None:
            raise ValueError("Response history frontier is missing")
        return dict(payload)
    items = await load_response_history_streams(
        conn, reference, user_id=user_id, session_id=session_id, run_id=run_id
    )
    result = dict(payload)
    del result["response_history"]
    if result.get("loop_state") is not None:
        result["loop_state"] = {
            **result["loop_state"],
            "response_items": items["canonical"],
            "compaction_initial_input": items["initial"],
        }
    if result.get("continuation_state") is not None:
        result["continuation_state"] = {
            **result["continuation_state"],
            "input": items["native"],
        }
    return result


async def migrate_response_histories(conn: Any) -> None:
    """Convert existing resumable inline payloads once, preserving leases/versions."""
    from vestry.runtime.durable_intent import stable_payload_sha256

    for table, column, statuses in (
        ("rag_intent_checkpoints", "checkpoint", "'active', 'claimed'"),
        ("rag_tool_continuations", "snapshot", "'pending', 'resolved', 'claimed'"),
    ):
        rows = await conn.fetch(
            f"SELECT user_id, session_id, run_id, {column} AS payload"
            + (
                ", call_id"
                if table == "rag_tool_continuations"
                else ", checkpoint_hash"
            )
            + f" FROM {table} WHERE status IN ({statuses}) "
            + f"AND jsonb_typeof({column}->'loop_state') = 'object' "
            + f"AND NOT ({column} ? 'response_history') FOR UPDATE"
        )
        for row in rows:
            payload = (
                json.loads(row["payload"])
                if isinstance(row["payload"], str)
                else row["payload"]
            )
            if (
                table == "rag_intent_checkpoints"
                and stable_payload_sha256(payload) != row["checkpoint_hash"]
            ):
                raise ValueError("Cannot migrate a corrupt intent checkpoint")
            reference, records = await stage_response_history(
                conn,
                user_id=row["user_id"],
                session_id=row["session_id"],
                run_id=row["run_id"],
                window_id=history_window(payload["loop_state"]),
                histories=payload_histories(payload),
            )
            await append_response_history(conn, records)
            stored = {**without_histories(payload), "response_history": reference}
            if table == "rag_intent_checkpoints":
                await conn.execute(
                    "UPDATE rag_intent_checkpoints "
                    "SET checkpoint=$4::jsonb, checkpoint_hash=$5 "
                    "WHERE user_id=$1 AND session_id=$2 AND run_id=$3",
                    row["user_id"],
                    row["session_id"],
                    row["run_id"],
                    _encode(stored),
                    stable_payload_sha256(stored),
                )
            else:
                await conn.execute(
                    "UPDATE rag_tool_continuations SET snapshot=$4::jsonb "
                    "WHERE user_id=$1 AND session_id=$2 AND call_id=$3",
                    row["user_id"],
                    row["session_id"],
                    row["call_id"],
                    _encode(stored),
                )
