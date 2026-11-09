#!/usr/bin/env python3
"""Replay a vestry-reproduction.json using the real decoder, without DB/network."""

from __future__ import annotations

import argparse
import asyncio
import json
from datetime import datetime
from pathlib import Path


async def replay(failure: dict):
    operation = failure["operation"]
    data = failure["inputs"]
    if operation == "attribution.graph.read":
        from vestry.attribution.contracts import AnswerDocument
        from vestry.attribution.history import read_persisted_attribution

        document = (
            AnswerDocument.model_validate_json(json.dumps(data["document"]))
            if data.get("document")
            else None
        )
        return read_persisted_attribution(data["payload"], document=document)
    if operation == "attribution.snapshot.read":
        from vestry.attribution.history import read_persisted_run_snapshot

        return read_persisted_run_snapshot(data["payload"])
    if operation == "history.answer.read":
        from vestry.infrastructure.runtime_store.store import RuntimeStore

        return RuntimeStore._attributed_answer_from_jsonb(**data)
    if operation == "attribution.record.decode":
        from pydantic import TypeAdapter

        from vestry.attribution import contracts

        models = {
            "sources": contracts.SourceRecord,
            "evidence": contracts.EvidenceItem,
            "evidence_spans": contracts.EvidenceSpan,
            "handles": contracts.EvidenceHandle,
            "formulas": contracts.FormulaRecord,
        }
        return TypeAdapter(models[data["kind"]]).validate_json(data["payload_json"])
    if operation == "attribution.frontier.load":
        from vestry.infrastructure.runtime_store.attribution_records import (
            load_snapshots,
        )

        class RecordedRows:
            async def fetch(self, *_args):
                return data["rows"]

        return await load_snapshots(
            RecordedRows(),
            [data["frontier"]],
            user_id=failure["identity"].get("user_id"),
        )
    if operation == "chat.protocol.project":
        from vestry.runtime.chat_protocol import protocol_record_notification
        from vestry.runtime.chat_turn_control import ChatProtocolRecord

        record = {
            **data["record"],
            "created_at": datetime.fromisoformat(data["record"]["created_at"]),
        }
        return protocol_record_notification(ChatProtocolRecord(**record))
    raise NotImplementedError(f"No offline replay for {operation}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path)
    args = parser.parse_args()
    failure = json.loads(args.file.read_text())
    try:
        asyncio.run(replay(failure))
    except NotImplementedError as exc:
        parser.exit(2, str(exc) + "\n")
    except Exception as exc:
        expected = failure["expected_exception"]
        matches = (
            type(exc).__name__ == expected["type"] and str(exc) == expected["message"]
        )
        print(
            json.dumps(
                {
                    "operation": failure["operation"],
                    "identity": failure["identity"],
                    "matched": matches,
                    "exception_type": type(exc).__name__,
                    "message": str(exc),
                    "release": failure.get("release"),
                    "build_sha": failure.get("build_sha"),
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        raise SystemExit(0 if matches else 1) from None
    parser.exit(
        1, "The recorded operation now succeeds; the failure was not reproduced.\n"
    )


if __name__ == "__main__":
    main()
